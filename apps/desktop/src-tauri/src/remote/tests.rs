//! The pinned connection against a TLS server on loopback with the certificates of
//! `tests/certs`, and the pairing's rules: the first live run of the pin rule.

use std::io::{BufRead, BufReader, Read, Write};
use std::net::TcpListener;
use std::path::{Path, PathBuf};
use std::sync::mpsc;
use std::sync::Arc;
use std::thread;

use rustls::pki_types::{CertificateDer, PrivateKeyDer, PrivatePkcs8KeyDer};
use rustls::{ServerConfig, ServerConnection, StreamOwned};
use serde_json::{json, Value};

use super::*;

fn fixture(name: &str) -> Vec<u8> {
    let path = Path::new(env!("CARGO_MANIFEST_DIR"))
        .join("tests/certs")
        .join(name);
    fs::read(path).unwrap_or_default()
}

fn scratch(name: &str) -> PathBuf {
    let dir = std::env::temp_dir().join(format!("vt-remote-{name}-{}", std::process::id()));
    let _ = fs::remove_dir_all(&dir);
    dir
}

/// Reads one HTTP request: its head and its body.
fn read_request(stream: &mut dyn Read) -> (String, String) {
    let mut reader = BufReader::new(stream);
    let mut head = String::new();
    let mut length = 0usize;
    loop {
        let mut line = String::new();
        if reader.read_line(&mut line).unwrap_or(0) == 0 || line == "\r\n" {
            break;
        }
        if let Some(value) = line.to_ascii_lowercase().strip_prefix("content-length:") {
            length = value.trim().parse().unwrap_or(0);
        }
        head.push_str(&line);
    }
    let mut body = vec![0u8; length];
    let _ = reader.read_exact(&mut body);
    (head, String::from_utf8_lossy(&body).into_owned())
}

fn reply(status: u16, body: &str) -> String {
    format!(
        "HTTP/1.1 {status} X\r\ncontent-type: application/json\r\ncontent-length: {}\r\n\r\n{body}",
        body.len()
    )
}

/// A TLS main on loopback that answers one request with `answer`. What it received comes back
/// on the channel; nothing comes when the client ended the handshake.
fn tls_main(cert: &str, answer: String) -> (String, mpsc::Receiver<(String, String)>) {
    let provider = Arc::new(rustls::crypto::ring::default_provider());
    let cert_der = CertificateDer::from(fixture(&format!("{cert}.der")));
    let key = PrivateKeyDer::Pkcs8(PrivatePkcs8KeyDer::from(fixture(&format!(
        "{cert}.key.der"
    ))));
    let config = ServerConfig::builder_with_provider(provider)
        .with_safe_default_protocol_versions()
        .and_then(|b| {
            b.with_no_client_auth()
                .with_single_cert(vec![cert_der], key)
        })
        .map(Arc::new);
    let listener = TcpListener::bind("127.0.0.1:0").ok();
    let port = listener
        .as_ref()
        .and_then(|l| l.local_addr().ok())
        .map(|a| a.port())
        .unwrap_or(0);
    let (tx, rx) = mpsc::channel();
    thread::spawn(move || {
        let (Some(listener), Ok(config)) = (listener, config) else {
            return;
        };
        let Ok((tcp, _)) = listener.accept() else {
            return;
        };
        let Ok(conn) = ServerConnection::new(config) else {
            return;
        };
        let mut tls = StreamOwned::new(conn, tcp);
        let (head, body) = read_request(&mut tls);
        if head.is_empty() {
            return;
        }
        let _ = tls.write_all(answer.as_bytes());
        let _ = tls.flush();
        tls.conn.send_close_notify();
        let _ = tls.flush();
        let _ = tx.send((head, body));
    });
    (format!("https://127.0.0.1:{port}"), rx)
}

fn pin_of(cert: &str) -> String {
    pin::fingerprint_text(&pin::sha256(&fixture(&format!("{cert}.der"))))
}

const PAIRED: &str = r#"{"device_id":"d_1","token":"secret-token-0123456789","scope":"operator","server":{"name":"lab-main","version":"0.9.1","home_label":"h"}}"#;

#[test]
fn pin_a_matching_fingerprint_pairs_as_a_desktop_and_keeps_the_token_out_of_the_view() {
    let (url, received) = tls_main("valid", reply(200, PAIRED));
    let dir = scratch("match");
    let paired = pair(&dir, &url, Some(&pin_of("valid")), "abcd-efgh", "studio-pc");
    assert!(
        paired.is_ok(),
        "pairing failed: {:?}",
        paired.as_ref().err()
    );
    let Ok(paired) = paired else {
        return;
    };
    let (head, body) = received.recv().unwrap_or_default();
    assert!(head.starts_with("POST /api/v1/remote/pair HTTP/1.1"));
    let sent: Value = serde_json::from_str(&body).unwrap_or_default();
    assert_eq!(
        sent,
        json!({"code": "ABCDEFGH", "device_name": "studio-pc", "platform": "desktop"})
    );
    assert_eq!(paired.main_name, "lab-main");
    let view = serde_json::to_string(&RemoteView::of(Some(&paired))).unwrap_or_default();
    assert!(
        !view.contains("secret-token"),
        "the page never sees the token: {view}"
    );
    assert!(view.contains("lab-main"));
    let kept = load(&dir).map(|p| p.token);
    assert_eq!(kept.as_deref(), Some("secret-token-0123456789"));
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        let mode = fs::metadata(dir.join(FILE)).map(|m| m.permissions().mode() & 0o777);
        assert_eq!(mode.ok(), Some(0o600));
    }
    let _ = fs::remove_dir_all(&dir);
}

#[test]
fn pin_a_mismatch_is_refused_before_the_code_is_sent() {
    let (url, received) = tls_main("valid", reply(200, PAIRED));
    let dir = scratch("mismatch");
    let wrong = pin_of("expired");
    let result = pair(&dir, &url, Some(&wrong), "ABCDEFGH", "studio-pc");
    assert_eq!(result.err().as_deref(), Some(pin::MISMATCH));
    assert!(received.recv().is_err(), "the main received no request");
    assert!(load(&dir).is_none(), "nothing was kept");
    let _ = fs::remove_dir_all(&dir);
}

#[test]
fn pin_an_expired_certificate_is_refused_even_with_its_fingerprint() {
    let (url, received) = tls_main("expired", reply(200, PAIRED));
    let dir = scratch("expired");
    let result = pair(
        &dir,
        &url,
        Some(&pin_of("expired")),
        "ABCDEFGH",
        "studio-pc",
    );
    let error = result.err().unwrap_or_default();
    assert!(error.contains("expired"), "{error}");
    assert!(received.recv().is_err(), "the main received no request");
    let _ = fs::remove_dir_all(&dir);
}

#[test]
fn pin_https_without_a_fingerprint_and_plain_http_to_another_computer_are_refused() {
    let dir = scratch("refused");
    let no_pin = pair(&dir, "https://127.0.0.1:1", None, "ABCDEFGH", "pc");
    assert!(no_pin.is_err());
    let http = pair(&dir, "http://10.1.2.3:8765", None, "ABCDEFGH", "pc");
    assert!(http.err().unwrap_or_default().contains("plain http"));
    assert!(normalize_code("abc").is_err());
}

#[test]
fn pin_the_certificate_dates_are_read() {
    let valid = pin::validity(&fixture("valid.der"));
    assert_eq!(valid.map(|(a, _)| a), Some(1_767_225_600));
    let expired = pin::validity(&fixture("expired.der"));
    assert_eq!(expired.map(|(_, b)| b), Some(1_609_459_200));
}

#[test]
fn pin_a_wrong_code_reads_as_the_main_words_it() {
    let body = r#"{"error":{"code":"PAIR_CODE_INVALID","message":"wrong"}}"#;
    let (url, _received) = tls_main("valid", reply(401, body));
    let dir = scratch("wrong-code");
    let result = pair(&dir, &url, Some(&pin_of("valid")), "ABCDEFGH", "pc");
    assert!(result
        .err()
        .unwrap_or_default()
        .contains("wrong, used or expired"));
    let _ = fs::remove_dir_all(&dir);
}

/// A plain main on loopback that answers each of `answers` in turn, chunked when it streams.
fn loopback_main(answers: Vec<String>) -> (String, mpsc::Receiver<(String, String)>) {
    let listener = TcpListener::bind("127.0.0.1:0").ok();
    let port = listener
        .as_ref()
        .and_then(|l| l.local_addr().ok())
        .map(|a| a.port())
        .unwrap_or(0);
    let (tx, rx) = mpsc::channel();
    thread::spawn(move || {
        let Some(listener) = listener else {
            return;
        };
        for answer in answers {
            let Ok((mut tcp, _)) = listener.accept() else {
                return;
            };
            let request = read_request(&mut tcp);
            let _ = tcp.write_all(answer.as_bytes());
            let _ = tcp.shutdown(std::net::Shutdown::Write);
            let _ = tx.send(request);
        }
    });
    (format!("http://127.0.0.1:{port}"), rx)
}

fn paired_at(url: &str) -> Paired {
    Paired {
        url: url.to_owned(),
        fingerprint: None,
        device_id: "d_1".into(),
        scope: "operator".into(),
        main_name: "lab-main".into(),
        main_version: "0.9.1".into(),
        paired_at: 0,
        token: "tok-1".into(),
    }
}

#[test]
fn remote_a_call_and_a_stream_go_to_the_main_with_the_token() {
    let envelope = r#"{"ok":true,"schema":"vt.version.v1","data":{"version":"0.9.1"}}"#;
    let lines = [
        r#"{"event":"start","call_id":"c_0123456789"}"#,
        r#"{"event":"progress","percent":50}"#,
        r#"{"event":"result","ok":true,"schema":"vt.backtest.v1","data":{"run_id":"r1"}}"#,
    ];
    let mut chunked = String::from("HTTP/1.1 200 OK\r\ntransfer-encoding: chunked\r\n\r\n");
    for line in lines {
        let text = format!("{line}\n");
        chunked.push_str(&format!("{:x}\r\n{text}\r\n", text.len()));
    }
    chunked.push_str("0\r\n\r\n");
    let (url, received) = loopback_main(vec![reply(200, envelope), chunked]);
    let state = RemoteState::default();
    let paired = paired_at(&url);
    let argv = vec!["version".to_owned()];
    let one = call(&state, &paired, "c_1", &argv, None, false, &mut |_| {});
    assert_eq!(
        one.map(|v| v["data"]["version"].clone()),
        Ok(json!("0.9.1"))
    );
    let (head, body) = received.recv().unwrap_or_default();
    assert!(head.starts_with("POST /api/v1/cli HTTP/1.1"));
    assert!(head.contains("Authorization: Bearer tok-1"));
    assert_eq!(
        serde_json::from_str::<Value>(&body).ok(),
        Some(json!({"argv": ["version"], "stdin": null}))
    );

    let mut events = Vec::new();
    let argv = vec!["backtest".to_owned()];
    let two = call(&state, &paired, "c_2", &argv, None, true, &mut |e| {
        events.push(e)
    });
    let two = two.unwrap_or_default();
    assert_eq!(two["data"]["run_id"], json!("r1"));
    assert!(
        two.get("event").is_none(),
        "the envelope carries no event name"
    );
    assert_eq!(events.len(), 3);
    let (head, _) = received.recv().unwrap_or_default();
    assert!(head.starts_with("POST /api/v1/cli/stream HTTP/1.1"));
}

#[test]
fn remote_a_revoked_pairing_says_so() {
    let (url, _received) = loopback_main(vec![reply(401, "{}")]);
    let state = RemoteState::default();
    let result = call(
        &state,
        &paired_at(&url),
        "c_1",
        &["version".to_owned()],
        None,
        false,
        &mut |_| {},
    );
    assert_eq!(result.err().as_deref(), Some(UNPAIRED));
}

#[test]
fn remote_unpair_forgets_the_token_when_the_main_is_gone() {
    let dir = scratch("unpair");
    let paired = paired_at("http://127.0.0.1:1");
    assert!(save(&dir, &paired).is_ok());
    assert!(load(&dir).is_some());
    assert!(!unpair(&dir, &paired), "nothing confirmed it");
    assert!(load(&dir).is_none());
    let _ = fs::remove_dir_all(&dir);
}

#[test]
fn remote_a_cancel_of_an_unknown_call_is_not_taken() {
    let state = RemoteState::default();
    assert!(!state.cancel("c_9"));
    state.set(Some(paired_at("http://127.0.0.1:1")));
    assert!(!state.cancel("c_9"));
}
