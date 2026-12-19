//! The desktop app as a remote of a main (DIST-07).
//!
//! In version 1 the desktop app never hosts a main: it runs no server. It either runs `vth` on
//! this computer, or, once paired, sends every allow-listed command to one main over the
//! gateway (`POST /api/v1/cli`), as a laptop does, with the `desktop` platform and the `operator`
//! scope. The pairing is a one-time code made at the main's own console (`vth remote pair --scope
//! operator`); the main's certificate is pinned by the fingerprint the person reads there.
//!
//! The token the main gives back is kept in `remote.json` in the app's config folder (mode 0600 on
//! Unix). It is never sent to the page, never logged, and only ever sent to that main.
//!
//! Every answer of the main updates the link the page reads with the pairing (`link.rs`):
//! whether the main answers, when it last did, a version skew and a revocation (UX11-26).

pub mod commands;
pub mod http;
pub mod link;
pub mod pin;
#[cfg(test)]
mod tests;

use std::collections::HashMap;
use std::fs;
use std::net::{Shutdown, TcpStream};
use std::path::Path;
use std::sync::Mutex;

use serde::{Deserialize, Serialize};
use serde_json::{json, Value};

use http::{Address, Dial};
use link::{Answer, Link};

/// The file of the paired main in the app's config folder.
pub const FILE: &str = "remote.json";
/// The platform this app pairs as; the main gives it the operator scope.
pub const PLATFORM: &str = "desktop";
const OPERATOR: &str = "operator";

/// The main this app is paired with, as kept on disk.
#[derive(Clone, Serialize, Deserialize)]
pub struct Paired {
    pub url: String,
    /// 64 hex digits; absent only for a main on this computer over plain http.
    pub fingerprint: Option<String>,
    pub device_id: String,
    pub scope: String,
    pub main_name: String,
    pub main_version: String,
    /// Unix seconds.
    pub paired_at: u64,
    token: String,
}

/// What the page may know of the pairing and its link: everything but the token.
#[derive(Debug, Clone, Serialize, PartialEq, Eq)]
pub struct RemoteView {
    pub paired: bool,
    pub url: Option<String>,
    pub fingerprint: Option<String>,
    pub device_id: Option<String>,
    pub scope: Option<String>,
    pub main_name: Option<String>,
    pub main_version: Option<String>,
    pub paired_at: Option<u64>,
    /// `linked`, `last_contact`, `last_error`, `skew` and `revoked_at`.
    #[serde(flatten)]
    pub link: Link,
}

impl RemoteView {
    /// The view of `paired` with `link`; a view of no pairing has an empty link.
    pub fn of(paired: Option<&Paired>, link: &Link) -> RemoteView {
        RemoteView {
            link: paired.map(|_| link.clone()).unwrap_or_default(),
            paired: paired.is_some(),
            url: paired.map(|p| p.url.clone()),
            fingerprint: paired.and_then(|p| p.fingerprint.clone()),
            device_id: paired.map(|p| p.device_id.clone()),
            scope: paired.map(|p| p.scope.clone()),
            main_name: paired.map(|p| p.main_name.clone()),
            main_version: paired.map(|p| p.main_version.clone()),
            paired_at: paired.map(|p| p.paired_at),
        }
    }
}

impl Paired {
    fn dial(&self) -> Result<Box<dyn Dial>, String> {
        let address = Address::parse(&self.url)?;
        let pin = match &self.fingerprint {
            Some(text) => Some(pin::parse_fingerprint(text)?),
            None => None,
        };
        http::dialer(&address, pin)
    }
}

/// A call to the main that runs now: its socket, and the main's own id of the call once the
/// stream's `start` event named it.
struct Live {
    socket: Option<TcpStream>,
    server_call: Option<String>,
}

#[derive(Default)]
pub struct RemoteState {
    paired: Mutex<Option<Paired>>,
    calls: Mutex<HashMap<String, Live>>,
    link: Mutex<Link>,
}

impl RemoteState {
    pub fn current(&self) -> Option<Paired> {
        self.paired.lock().ok().and_then(|p| p.clone())
    }

    pub fn view(&self) -> RemoteView {
        let link = self.link.lock().map(|l| l.clone()).unwrap_or_default();
        RemoteView::of(self.current().as_ref(), &link)
    }

    /// Keeps `paired` with a new, empty link: nothing is known of it until the main answers.
    pub fn set(&self, paired: Option<Paired>) {
        if let Ok(mut slot) = self.paired.lock() {
            *slot = paired;
        }
        if let Ok(mut link) = self.link.lock() {
            *link = Link::default();
        }
    }

    /// Takes an answer of the main of `paired`; an answer for an earlier pairing is dropped.
    pub fn note(&self, paired: &Paired, answer: &Answer<'_>) {
        let same = self
            .current()
            .is_some_and(|now| now.device_id == paired.device_id && now.url == paired.url);
        if !same {
            return;
        }
        if let Ok(mut link) = self.link.lock() {
            link.note(
                answer,
                now_seconds(),
                &link::app_version(),
                &paired.main_version,
            );
        }
    }

    /// Asks the main to stop call `id`; false when `id` is no call to the main.
    pub fn cancel(&self, id: &str) -> bool {
        let Some(paired) = self.current() else {
            return false;
        };
        let Ok(mut calls) = self.calls.lock() else {
            return false;
        };
        let Some(live) = calls.get_mut(id) else {
            return false;
        };
        match live.server_call.clone() {
            Some(server_call) => {
                std::thread::spawn(move || {
                    let path = format!("/api/v1/cli/{server_call}/cancel");
                    if let Ok(dial) = paired.dial() {
                        let _ = http::post_json(&*dial, &path, Some(&paired.token), &json!({}));
                    }
                });
            }
            None => {
                // Not started on the main yet: closing the socket is the cancel.
                if let Some(socket) = live.socket.take() {
                    let _ = socket.shutdown(Shutdown::Both);
                }
            }
        }
        true
    }
}

/// The paired main kept in `dir`, if any.
pub fn load(dir: &Path) -> Option<Paired> {
    let text = fs::read_to_string(dir.join(FILE)).ok()?;
    serde_json::from_str(&text).ok()
}

fn save(dir: &Path, paired: &Paired) -> Result<(), String> {
    use std::io::Write;
    fs::create_dir_all(dir).map_err(|e| format!("cannot create {}: {e}", dir.display()))?;
    let text = serde_json::to_vec_pretty(paired).map_err(|e| e.to_string())?;
    let path = dir.join(FILE);
    let mut options = fs::OpenOptions::new();
    options.write(true).create(true).truncate(true);
    #[cfg(unix)]
    {
        use std::os::unix::fs::OpenOptionsExt;
        options.mode(0o600);
    }
    let mut file = options.open(&path).map_err(|e| e.to_string())?;
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        let _ = fs::set_permissions(&path, fs::Permissions::from_mode(0o600));
    }
    file.write_all(&text).map_err(|e| e.to_string())
}

fn forget(dir: &Path) {
    let _ = fs::remove_file(dir.join(FILE));
}

/// A code as the main shows it (ABCD-EFGH), sent as its 8 characters in upper case.
pub fn normalize_code(code: &str) -> Result<String, String> {
    let code: String = code
        .chars()
        .filter(|c| !matches!(c, '-' | ' '))
        .map(|c| c.to_ascii_uppercase())
        .collect();
    if code.len() != 8 || !code.chars().all(|c| c.is_ascii_alphanumeric()) {
        return Err("the code is the 8 letters and digits the main shows".to_owned());
    }
    Ok(code)
}

/// The main's words in an error answer.
fn refusal(status: u16, body: &Value) -> String {
    let message = body
        .pointer("/error/message")
        .or_else(|| body.get("message"))
        .or_else(|| body.get("detail"))
        .and_then(Value::as_str);
    match (status, message) {
        (401, _) => "the code is wrong, used or expired: make a new one at the main".to_owned(),
        (_, Some(message)) => format!("the main refused ({status}): {message}"),
        _ => format!("the main refused ({status})"),
    }
}

fn now_seconds() -> u64 {
    std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|d| d.as_secs())
        .unwrap_or(0)
}

/// Pairs with the main at `address`: the pin is checked during the handshake, before the code
/// is sent. Kept in `dir` on success.
pub fn pair(
    dir: &Path,
    address: &str,
    fingerprint: Option<&str>,
    code: &str,
    device_name: &str,
) -> Result<Paired, String> {
    let address = Address::parse(address)?;
    let pin = match fingerprint.map(str::trim).filter(|f| !f.is_empty()) {
        Some(text) => Some(pin::parse_fingerprint(text)?),
        None if address.https => {
            return Err("type the fingerprint the main's console shows".to_owned())
        }
        None => None,
    };
    let name = device_name.trim();
    if name.is_empty() || name.chars().count() > 64 || name.chars().any(char::is_control) {
        return Err("the name of this computer is 1 to 64 characters".to_owned());
    }
    let dial = http::dialer(&address, pin)?;
    let body = json!({"code": normalize_code(code)?, "device_name": name, "platform": PLATFORM});
    let (status, answer) = http::post_json(&*dial, "/api/v1/remote/pair", None, &body)?;
    if status != 200 {
        return Err(refusal(status, &answer));
    }
    let text = |key: &str| answer.get(key).and_then(Value::as_str).map(str::to_owned);
    let (Some(device_id), Some(token), Some(scope)) =
        (text("device_id"), text("token"), text("scope"))
    else {
        return Err("the main's answer to the pairing is incomplete".to_owned());
    };
    if scope != OPERATOR {
        return Err(format!(
            "the main gave the scope '{scope}', not operator: not kept"
        ));
    }
    let server = |key: &str| {
        answer
            .pointer(&format!("/server/{key}"))
            .and_then(Value::as_str)
            .unwrap_or("")
            .to_owned()
    };
    let paired = Paired {
        url: address.url(),
        fingerprint: pin.as_ref().map(pin::fingerprint_text),
        device_id,
        scope,
        main_name: server("name"),
        main_version: server("version"),
        paired_at: now_seconds(),
        token,
    };
    save(dir, &paired)?;
    Ok(paired)
}

/// Ends the pairing: the main is told when it answers, and the token is forgotten either way.
/// Returns whether the main confirmed.
pub fn unpair(dir: &Path, paired: &Paired) -> bool {
    let confirmed = paired
        .dial()
        .and_then(|dial| {
            http::post_json(
                &*dial,
                "/api/v1/remote/unpair",
                Some(&paired.token),
                &json!({}),
            )
        })
        .map(|(status, _)| status == 200)
        .unwrap_or(false);
    forget(dir);
    confirmed
}

const UNPAIRED: &str = "the main no longer knows this app: pair it again with a new code \
                        (Devices)";

/// Notes the answer of a call in the link and hands it on.
fn noted(
    state: &RemoteState,
    paired: &Paired,
    answer: Result<(u16, Value), String>,
) -> Result<(u16, Value), String> {
    match &answer {
        Ok((status, body)) => state.note(paired, &Answer::Reached(*status, body)),
        Err(words) => state.note(paired, &Answer::Unreachable(words)),
    }
    answer
}

/// Asks the main who this app is (`GET /api/v1/remote/me`), once, and returns the view with the
/// link it read. The answer itself, which names the device, stays here.
pub fn check(state: &RemoteState, paired: &Paired) -> RemoteView {
    check_within(state, paired, http::CHECK_TIMEOUT)
}

fn check_within(state: &RemoteState, paired: &Paired, limit: std::time::Duration) -> RemoteView {
    let answer = paired
        .dial()
        .and_then(|dial| http::get_json(&*dial, "/api/v1/remote/me", Some(&paired.token), limit));
    let _ = noted(state, paired, answer);
    state.view()
}

/// Runs `argv` on the main. A streaming call gives each event to `on_event`; the envelope of the
/// command is returned, as `vth` on this computer would return it.
pub fn call(
    state: &RemoteState,
    paired: &Paired,
    id: &str,
    argv: &[String],
    stdin: Option<String>,
    stream: bool,
    on_event: &mut dyn FnMut(Value),
) -> Result<Value, String> {
    let dial = paired.dial()?;
    let body = json!({"argv": argv, "stdin": stdin});
    if !stream {
        let answer = http::post_json(&*dial, "/api/v1/cli", Some(&paired.token), &body);
        let (status, envelope) = noted(state, paired, answer)?;
        return match status {
            200 => Ok(envelope),
            401 => Err(UNPAIRED.to_owned()),
            _ => Err(refusal(status, &envelope)),
        };
    }
    if let Ok(mut calls) = state.calls.lock() {
        calls.insert(
            id.to_owned(),
            Live {
                socket: None,
                server_call: None,
            },
        );
    }
    let mut last: Option<Value> = None;
    let mut opened = false;
    let mut heard = false;
    let result = http::post_lines(
        &*dial,
        "/api/v1/cli/stream",
        Some(&paired.token),
        &body,
        &mut |socket| {
            opened = true;
            if let Ok(mut calls) = state.calls.lock() {
                if let Some(live) = calls.get_mut(id) {
                    live.socket = Some(socket);
                }
            }
        },
        &mut |line| {
            heard = true;
            let Ok(event) = serde_json::from_str::<Value>(line) else {
                return;
            };
            match event.get("event").and_then(Value::as_str) {
                Some("start") => {
                    let server_call = event.get("call_id").and_then(Value::as_str);
                    if let (Some(server_call), Ok(mut calls)) = (server_call, state.calls.lock()) {
                        if let Some(live) = calls.get_mut(id) {
                            live.server_call = Some(server_call.to_owned());
                        }
                    }
                }
                Some("result") | Some("error") => last = Some(event.clone()),
                _ => {}
            }
            on_event(event);
        },
    );
    if let Ok(mut calls) = state.calls.lock() {
        calls.remove(id);
    }
    // A stream that broke off after it opened was cancelled or cut: only a socket that never
    // opened says the main is not reached.
    let (status, body) = match result {
        Err(words) if !opened => noted(state, paired, Err(words))?,
        Err(words) => {
            if heard {
                state.note(paired, &Answer::Reached(200, &Value::Null));
            }
            return Err(words);
        }
        ok => noted(state, paired, ok)?,
    };
    match status {
        200 => {}
        401 => return Err(UNPAIRED.to_owned()),
        _ => return Err(refusal(status, &body)),
    }
    let mut envelope = last.ok_or_else(|| "the main's stream ended without a result".to_owned())?;
    if let Some(object) = envelope.as_object_mut() {
        object.remove("event");
    }
    Ok(envelope)
}
