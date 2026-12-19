//! A small blocking HTTP/1.1 client for the one main the app is paired with (DIST-07).
//!
//! It POSTs JSON (the pairing, the unpairing and the gateway's `/api/v1/cli` calls) and GETs one
//! path, `/api/v1/remote/me`, the check of the link (UX11-26). How the
//! bytes travel is a `Dial`: TLS that trusts only the pinned leaf (`pin.rs`), or plain TCP, which
//! is refused for any host but this computer's loopback.

use std::io::{BufRead, BufReader, Read, Write};
use std::net::{IpAddr, TcpStream, ToSocketAddrs};
use std::sync::Arc;
use std::time::Duration;

use rustls::pki_types::ServerName;
use rustls::{ClientConnection, StreamOwned};
use serde_json::Value;

use super::pin;

/// The port of `vth serve --remote` when the address names none.
pub const DEFAULT_PORT: u16 = 8765;
const CONNECT_TIMEOUT: Duration = Duration::from_secs(10);
/// How long a check of the link waits for each read and write: a main that takes the connection
/// and then says nothing is not answering.
pub const CHECK_TIMEOUT: Duration = Duration::from_secs(10);
/// An answer read whole is at most this big; a stream is read line by line.
const MAX_BODY: usize = 64 << 20;
const MAX_LINE: usize = 16 << 20;
const MAX_HEAD: usize = 64 << 10;

/// Where the main listens, as the person typed it.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Address {
    pub https: bool,
    pub host: String,
    pub port: u16,
}

impl Address {
    /// `https://host:port`, `host:port` (https), `http://127.0.0.1:port`, or the pair link
    /// `https://host:port/pair`. Plain http is taken for this computer only.
    pub fn parse(text: &str) -> Result<Address, String> {
        let text = text.trim();
        let lower = text.to_ascii_lowercase();
        let (https, rest) = if lower.starts_with("https://") {
            (true, &text[8..])
        } else if lower.starts_with("http://") {
            (false, &text[7..])
        } else if lower.contains("://") {
            return Err("the address starts with https://".to_owned());
        } else {
            (true, text)
        };
        let rest = rest.trim_end_matches('/');
        let rest = rest.strip_suffix("/pair").unwrap_or(rest);
        if rest.is_empty() || rest.contains(['/', '@', '?', '#', ' ']) {
            return Err("write the main's address as https://HOST:PORT".to_owned());
        }
        let (host, port) = if let Some(inner) = rest.strip_prefix('[') {
            let (host, after) = inner
                .split_once(']')
                .ok_or_else(|| "an IPv6 address needs its closing ]".to_owned())?;
            (host.to_owned(), after.strip_prefix(':'))
        } else if rest.matches(':').count() > 1 {
            return Err("write an IPv6 address in brackets: https://[ADDRESS]:PORT".to_owned());
        } else {
            match rest.split_once(':') {
                Some((host, port)) => (host.to_owned(), Some(port)),
                None => (rest.to_owned(), None),
            }
        };
        let port = match port {
            None | Some("") => DEFAULT_PORT,
            Some(text) => text
                .parse::<u16>()
                .ok()
                .filter(|p| *p > 0)
                .ok_or_else(|| format!("'{text}' is not a port"))?,
        };
        let valid = |c: char| c.is_ascii_alphanumeric() || matches!(c, '.' | '-' | ':');
        if host.is_empty() || !host.chars().all(valid) {
            return Err(format!("'{host}' is not a host name or address"));
        }
        let address = Address { https, host, port };
        if !address.https && !address.is_loopback() {
            return Err(
                "plain http is refused for another computer: use https and the \
                        main's fingerprint (vth serve --remote --tls)"
                    .to_owned(),
            );
        }
        Ok(address)
    }

    pub fn is_loopback(&self) -> bool {
        self.host.eq_ignore_ascii_case("localhost")
            || self
                .host
                .parse::<IpAddr>()
                .map(|ip| ip.is_loopback())
                .unwrap_or(false)
    }

    fn host_port(&self) -> String {
        if self.host.contains(':') {
            format!("[{}]:{}", self.host, self.port)
        } else {
            format!("{}:{}", self.host, self.port)
        }
    }

    pub fn url(&self) -> String {
        let scheme = if self.https { "https" } else { "http" };
        format!("{scheme}://{}", self.host_port())
    }
}

/// A byte stream to the main.
pub trait Stream: Read + Write + Send {}
impl<T: Read + Write + Send> Stream for T {}

/// How the app reaches its main: pinned TLS, or plain TCP to this computer only.
pub trait Dial: Send + Sync {
    /// A new connection whose reads and writes, the handshake included, give up after `limit`
    /// (none: they wait), and a handle that closes its socket from another thread (a cancel).
    fn open_within(&self, limit: Option<Duration>) -> Result<(Box<dyn Stream>, TcpStream), String>;
    fn address(&self) -> &Address;

    /// A new connection that waits as long as the main takes.
    fn open(&self) -> Result<(Box<dyn Stream>, TcpStream), String> {
        self.open_within(None)
    }
}

fn connect(address: &Address, limit: Option<Duration>) -> Result<TcpStream, String> {
    let target = address.host_port();
    let addrs = target
        .to_socket_addrs()
        .map_err(|e| format!("cannot resolve {target}: {e}"))?;
    let mut last = format!("{target} has no address");
    for addr in addrs {
        match TcpStream::connect_timeout(&addr, CONNECT_TIMEOUT) {
            Ok(stream) => {
                let _ = stream.set_nodelay(true);
                stream
                    .set_read_timeout(limit)
                    .and_then(|_| stream.set_write_timeout(limit))
                    .map_err(|e| e.to_string())?;
                return Ok(stream);
            }
            Err(e) => last = format!("cannot reach the main at {target}: {e}"),
        }
    }
    Err(last)
}

struct Pinned {
    address: Address,
    config: Arc<rustls::ClientConfig>,
}

impl Dial for Pinned {
    fn open_within(&self, limit: Option<Duration>) -> Result<(Box<dyn Stream>, TcpStream), String> {
        let tcp = connect(&self.address, limit)?;
        let handle = tcp.try_clone().map_err(|e| e.to_string())?;
        let name = ServerName::try_from(self.address.host.clone()).map_err(|e| e.to_string())?;
        let mut conn =
            ClientConnection::new(Arc::clone(&self.config), name).map_err(|e| e.to_string())?;
        let mut tcp = tcp;
        // The handshake ends here, before any byte of the request: a wrong pin sends nothing.
        while conn.is_handshaking() {
            conn.complete_io(&mut tcp).map_err(|e| pin::explain(&e))?;
        }
        Ok((Box::new(StreamOwned::new(conn, tcp)), handle))
    }

    fn address(&self) -> &Address {
        &self.address
    }
}

struct Loopback {
    address: Address,
}

impl Dial for Loopback {
    fn open_within(&self, limit: Option<Duration>) -> Result<(Box<dyn Stream>, TcpStream), String> {
        let tcp = connect(&self.address, limit)?;
        let handle = tcp.try_clone().map_err(|e| e.to_string())?;
        Ok((Box::new(tcp), handle))
    }

    fn address(&self) -> &Address {
        &self.address
    }
}

/// The dial of a paired main: https needs the pin; http is this computer only.
pub fn dialer(address: &Address, pin: Option<[u8; 32]>) -> Result<Box<dyn Dial>, String> {
    match (address.https, pin) {
        (true, Some(pin)) => Ok(Box::new(Pinned {
            address: address.clone(),
            config: pin::client_config(pin)?,
        })),
        (true, None) => Err("type the main's certificate fingerprint".to_owned()),
        (false, _) if address.is_loopback() => Ok(Box::new(Loopback {
            address: address.clone(),
        })),
        (false, _) => Err("plain http is refused for another computer".to_owned()),
    }
}

/// A request: a POST of `body` as JSON, or a GET when `body` is `None`.
fn request(
    path: &str,
    host: &str,
    token: Option<&str>,
    body: Option<&[u8]>,
    accept: &str,
) -> Vec<u8> {
    let method = if body.is_some() { "POST" } else { "GET" };
    let mut head = format!(
        "{method} {path} HTTP/1.1\r\nHost: {host}\r\nUser-Agent: vth-desktop\r\nAccept: {accept}\r\n\
         Connection: close\r\n"
    );
    if let Some(body) = body {
        head.push_str(&format!(
            "Content-Type: application/json\r\nContent-Length: {}\r\n",
            body.len()
        ));
    }
    if let Some(token) = token {
        head.push_str(&format!("Authorization: Bearer {token}\r\n"));
    }
    head.push_str("\r\n");
    let mut bytes = head.into_bytes();
    bytes.extend_from_slice(body.unwrap_or_default());
    bytes
}

enum Framing {
    Length(usize),
    Chunked { left: usize, done: bool },
    Close,
}

/// The body of an answer, unframed.
struct Body<R> {
    inner: R,
    framing: Framing,
}

impl<R: BufRead> Body<R> {
    fn chunk_size(&mut self) -> std::io::Result<usize> {
        let mut line = String::new();
        self.inner.read_line(&mut line)?;
        let size = line.trim().split(';').next().unwrap_or("");
        usize::from_str_radix(size.trim(), 16)
            .map_err(|_| std::io::Error::new(std::io::ErrorKind::InvalidData, "bad chunk size"))
    }
}

impl<R: BufRead> Read for Body<R> {
    fn read(&mut self, buf: &mut [u8]) -> std::io::Result<usize> {
        match self.framing {
            Framing::Close => self.inner.read(buf),
            Framing::Length(ref mut left) => {
                if *left == 0 {
                    return Ok(0);
                }
                let take = buf.len().min(*left);
                let n = self.inner.read(&mut buf[..take])?;
                *left -= n;
                Ok(n)
            }
            Framing::Chunked { left, done } => {
                if done {
                    return Ok(0);
                }
                let mut left = left;
                if left == 0 {
                    left = self.chunk_size()?;
                    if left == 0 {
                        let mut trailer = String::new();
                        while self.inner.read_line(&mut trailer)? > 2 {
                            trailer.clear();
                        }
                        self.framing = Framing::Chunked {
                            left: 0,
                            done: true,
                        };
                        return Ok(0);
                    }
                }
                let take = buf.len().min(left);
                let n = self.inner.read(&mut buf[..take])?;
                left -= n;
                if left == 0 {
                    let mut crlf = [0u8; 2];
                    self.inner.read_exact(&mut crlf)?;
                }
                self.framing = Framing::Chunked { left, done: false };
                Ok(n)
            }
        }
    }
}

/// The status and the framed body of an answer.
/// The body of an answer read from a connection.
type Reply = Body<BufReader<Box<dyn Stream>>>;

fn answer(stream: Box<dyn Stream>) -> Result<(u16, Reply), String> {
    let mut reader = BufReader::new(stream);
    let mut status_line = String::new();
    reader
        .read_line(&mut status_line)
        .map_err(|e| format!("the main did not answer: {}", pin::explain(&e)))?;
    let status = status_line
        .split_whitespace()
        .nth(1)
        .and_then(|code| code.parse::<u16>().ok())
        .ok_or_else(|| "the main's answer is not HTTP".to_owned())?;
    let mut framing = Framing::Close;
    let mut size = status_line.len();
    loop {
        let mut line = String::new();
        let n = reader.read_line(&mut line).map_err(|e| e.to_string())?;
        size += n;
        if n == 0 || line == "\r\n" || line == "\n" || size > MAX_HEAD {
            break;
        }
        if let Some((name, value)) = line.split_once(':') {
            let (name, value) = (name.trim().to_ascii_lowercase(), value.trim());
            if name == "transfer-encoding" && value.eq_ignore_ascii_case("chunked") {
                framing = Framing::Chunked {
                    left: 0,
                    done: false,
                };
            } else if name == "content-length" && !matches!(framing, Framing::Chunked { .. }) {
                framing = Framing::Length(value.parse().unwrap_or(0));
            }
        }
    }
    Ok((
        status,
        Body {
            inner: reader,
            framing,
        },
    ))
}

/// POSTs `body` and reads the JSON answer whole. A body that is not JSON is `null`.
pub fn post_json(
    dial: &dyn Dial,
    path: &str,
    token: Option<&str>,
    body: &Value,
) -> Result<(u16, Value), String> {
    let bytes = serde_json::to_vec(body).map_err(|e| e.to_string())?;
    exchange(dial, path, token, Some(&bytes), None)
}

/// GETs `path` and reads the JSON answer whole, each read and write within `limit`. A body that
/// is not JSON is `null`.
pub fn get_json(
    dial: &dyn Dial,
    path: &str,
    token: Option<&str>,
    limit: Duration,
) -> Result<(u16, Value), String> {
    exchange(dial, path, token, None, Some(limit))
}

fn exchange(
    dial: &dyn Dial,
    path: &str,
    token: Option<&str>,
    body: Option<&[u8]>,
    limit: Option<Duration>,
) -> Result<(u16, Value), String> {
    let (mut stream, _) = dial.open_within(limit)?;
    let host = dial.address().host_port();
    stream
        .write_all(&request(path, &host, token, body, "application/json"))
        .map_err(|e| pin::explain(&e))?;
    stream.flush().map_err(|e| e.to_string())?;
    let (status, body) = answer(stream)?;
    let mut text = Vec::new();
    body.take(MAX_BODY as u64 + 1)
        .read_to_end(&mut text)
        .map_err(|e| format!("the main's answer broke off: {e}"))?;
    if text.len() > MAX_BODY {
        return Err("the main's answer is too large".to_owned());
    }
    Ok((status, serde_json::from_slice(&text).unwrap_or(Value::Null)))
}

/// POSTs `body` and gives each line of the answer to `on_line`. `opened` gets the socket's
/// handle first, so a cancel can close it. A status other than 200 is returned with the body
/// read as JSON.
pub fn post_lines(
    dial: &dyn Dial,
    path: &str,
    token: Option<&str>,
    body: &Value,
    opened: &mut dyn FnMut(TcpStream),
    on_line: &mut dyn FnMut(&str),
) -> Result<(u16, Value), String> {
    let (mut stream, handle) = dial.open()?;
    opened(handle);
    let bytes = serde_json::to_vec(body).map_err(|e| e.to_string())?;
    let host = dial.address().host_port();
    stream
        .write_all(&request(
            path,
            &host,
            token,
            Some(&bytes),
            "application/x-ndjson",
        ))
        .map_err(|e| pin::explain(&e))?;
    stream.flush().map_err(|e| e.to_string())?;
    let (status, body) = answer(stream)?;
    if status != 200 {
        let mut text = Vec::new();
        body.take(MAX_BODY as u64)
            .read_to_end(&mut text)
            .map_err(|e| e.to_string())?;
        return Ok((status, serde_json::from_slice(&text).unwrap_or(Value::Null)));
    }
    let mut lines = BufReader::new(body);
    loop {
        let mut line = Vec::new();
        let n = (&mut lines)
            .take(MAX_LINE as u64)
            .read_until(b'\n', &mut line)
            .map_err(|e| format!("the main's stream broke off: {e}"))?;
        if n == 0 {
            return Ok((status, Value::Null));
        }
        let text = String::from_utf8_lossy(&line);
        let text = text.trim();
        if !text.is_empty() {
            on_line(text);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn an_address_is_https_by_default_and_http_only_on_loopback() {
        let typed = Address::parse("192.168.1.20:9000");
        assert_eq!(
            typed,
            Ok(Address {
                https: true,
                host: "192.168.1.20".into(),
                port: 9000
            })
        );
        let link = Address::parse("https://main.tail.ts.net/pair");
        assert_eq!(
            link.map(|a| (a.port, a.url())),
            Ok((8765, "https://main.tail.ts.net:8765".into()))
        );
        assert!(Address::parse("http://192.168.1.20:8765").is_err());
        assert!(Address::parse("http://127.0.0.1:8765").is_ok());
        assert!(Address::parse("http://[::1]:8765").is_ok());
        assert_eq!(
            Address::parse("https://[fd7a::1]:8765").map(|a| a.url()),
            Ok("https://[fd7a::1]:8765".into())
        );
        for bad in [
            "",
            "ftp://x",
            "https://a/b",
            "user@host",
            "fd7a::1",
            "host:0",
            "host:x",
        ] {
            assert!(Address::parse(bad).is_err(), "{bad} is refused");
        }
    }

    #[test]
    fn plain_http_dials_only_this_computer() {
        let remote = Address {
            https: false,
            host: "10.0.0.2".into(),
            port: 8765,
        };
        assert!(dialer(&remote, None).is_err());
        let https = Address {
            https: true,
            ..remote
        };
        assert!(dialer(&https, None).is_err(), "https needs the pin");
    }

    #[test]
    fn a_chunked_body_is_unframed() {
        let raw = b"5\r\nhello\r\n7\r\n, world\r\n0\r\n\r\n".to_vec();
        let mut body = Body {
            inner: BufReader::new(std::io::Cursor::new(raw)),
            framing: Framing::Chunked {
                left: 0,
                done: false,
            },
        };
        let mut out = String::new();
        assert!(body.read_to_string(&mut out).is_ok());
        assert_eq!(out, "hello, world");
    }

    #[test]
    fn the_token_goes_in_the_header_only() {
        let bytes = request(
            "/api/v1/cli",
            "h:1",
            Some("tok"),
            Some(b"{}"),
            "application/json",
        );
        let text = String::from_utf8_lossy(&bytes);
        assert!(text.contains("Authorization: Bearer tok\r\n"));
        assert!(text.ends_with("\r\n\r\n{}"));
        let get = request(
            "/api/v1/remote/me",
            "h:1",
            Some("tok"),
            None,
            "application/json",
        );
        let text = String::from_utf8_lossy(&get);
        assert!(text.starts_with("GET /api/v1/remote/me HTTP/1.1\r\n"));
        assert!(!text.contains("Content-Length"));
        assert!(text.ends_with("Authorization: Bearer tok\r\n\r\n"));
    }
}
