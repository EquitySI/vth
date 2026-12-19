//! How this app reaches the main it is paired with (UX11-26): whether the main answers and takes
//! this app, when it last answered, why the last call failed, a version skew and a revocation.
//!
//! Every answer of the main updates the link: a `/api/v1/remote/me` check (`remote_check`) and
//! every command the app sends there. A 401 `DEVICE_REVOKED` carries `revoked_at`; a 409
//! `VERSION_MISMATCH` names the side to update; the `accepts` range of `/remote/me` is checked
//! against this app's own version. Nothing here holds the token.

use serde::Serialize;
use serde_json::Value;

/// The longest text of the main's answer kept for the page.
const MAX_MESSAGE: usize = 300;
/// The kind of a failure that got no HTTP answer: not reached, or the pinned handshake failed.
pub const UNREACHABLE: &str = "UNREACHABLE";

/// A range of vth versions, as the main writes it (`0.1.0` to `0.1.x`).
#[derive(Debug, Clone, Serialize, PartialEq, Eq)]
pub struct Range {
    pub min: String,
    pub max: String,
}

/// Which side must update, the version of each side and the range the other side takes.
#[derive(Debug, Clone, Serialize, PartialEq, Eq)]
pub struct Skew {
    /// `remote` (this app) or `main`.
    pub side: &'static str,
    pub remote_version: String,
    pub main_version: String,
    pub needs: Range,
}

/// Why the last call to the main did not go through.
#[derive(Debug, Clone, Serialize, PartialEq, Eq)]
pub struct LinkError {
    /// The main's error kind (`DEVICE_REVOKED`, `UNAUTHORIZED`, `VERSION_MISMATCH`), or
    /// `UNREACHABLE` when no answer came.
    pub code: String,
    pub message: String,
}

/// The link as the page reads it, inside `RemoteView`.
#[derive(Debug, Clone, Default, Serialize, PartialEq, Eq)]
pub struct Link {
    /// The main answered the last call and took this app's token.
    pub linked: bool,
    /// Unix seconds of the main's last answer; null before the first one since the app started.
    pub last_contact: Option<u64>,
    pub last_error: Option<LinkError>,
    pub skew: Option<Skew>,
    /// When the main's console revoked this app, as the main wrote it.
    pub revoked_at: Option<String>,
}

/// What came back from one call to the main.
pub enum Answer<'a> {
    /// An HTTP answer: its status and its body read as JSON (`null` when it is not JSON).
    Reached(u16, &'a Value),
    /// No answer: the words of the failure.
    Unreachable(&'a str),
}

/// This app's version: the one its release carries (`tauri.conf.json`).
pub fn app_version() -> String {
    let conf: Value =
        serde_json::from_str(include_str!("../../tauri.conf.json")).unwrap_or_default();
    conf.get("version")
        .and_then(Value::as_str)
        .unwrap_or(env!("CARGO_PKG_VERSION"))
        .to_owned()
}

fn clip(text: &str) -> String {
    text.chars().take(MAX_MESSAGE).collect()
}

fn error_text<'a>(body: &'a Value, key: &str) -> Option<&'a str> {
    body.pointer(&format!("/error/{key}"))
        .and_then(Value::as_str)
}

fn detail<'a>(body: &'a Value, key: &str) -> Option<&'a Value> {
    body.pointer(&format!("/error/details/{key}"))
}

/// The numbers of a version; `x` (any) and a part that is no number read as `None`.
fn parts(version: &str) -> Vec<Option<u64>> {
    version
        .trim()
        .trim_start_matches('v')
        .split('.')
        .map(|part| {
            let digits: String = part.chars().take_while(char::is_ascii_digit).collect();
            digits.parse().ok()
        })
        .collect()
}

/// How `version` stands to a range bound: below, inside or above it. Parts beyond the bound's
/// own, and a bound's `x`, match anything.
fn compare(version: &[Option<u64>], bound: &[Option<u64>]) -> Option<std::cmp::Ordering> {
    for (index, limit) in bound.iter().enumerate() {
        let Some(limit) = limit else {
            return Some(std::cmp::Ordering::Equal);
        };
        let own = version.get(index).copied().flatten()?;
        match own.cmp(limit) {
            std::cmp::Ordering::Equal => continue,
            other => return Some(other),
        }
    }
    Some(std::cmp::Ordering::Equal)
}

/// The vth versions a side of version `version` works with: its own major and minor release, as
/// the main's `accepts` is made.
pub fn own_range(version: &str) -> Range {
    let mut numbers = version.trim().split('.').chain(["0", "0"]);
    let major = numbers.next().unwrap_or("0");
    let minor = numbers.next().unwrap_or("0");
    Range {
        min: format!("{major}.{minor}.0"),
        max: format!("{major}.{minor}.x"),
    }
}

/// The skew of this app against the range the main accepts; `None` inside it, or when a version
/// cannot be read (a version that cannot be read never blocks the app).
pub fn skew_of(app: &str, main_version: &str, accepts: &Range) -> Option<Skew> {
    let own = parts(app);
    own.first().copied().flatten()?;
    let below = compare(&own, &parts(&accepts.min))? == std::cmp::Ordering::Less;
    let above = compare(&own, &parts(&accepts.max))? == std::cmp::Ordering::Greater;
    let (side, needs) = match (below, above) {
        (true, _) => ("remote", accepts.clone()),
        (_, true) => ("main", own_range(app)),
        _ => return None,
    };
    Some(Skew {
        side,
        remote_version: app.to_owned(),
        main_version: main_version.to_owned(),
        needs,
    })
}

fn range_at(value: Option<&Value>) -> Option<Range> {
    let value = value?;
    let min = value.get("min").and_then(Value::as_str)?;
    let max = value.get("max").and_then(Value::as_str)?;
    Some(Range {
        min: clip(min),
        max: clip(max),
    })
}

/// A 409 `VERSION_MISMATCH` in this app's terms. The side is the main's `details.side` when it
/// names one, else the side its message says to update.
fn skew_of_refusal(body: &Value, app: &str, main_version: &str) -> Skew {
    let message = error_text(body, "message")
        .unwrap_or("")
        .to_ascii_lowercase();
    let named = detail(body, "side").and_then(Value::as_str);
    let side = match named {
        Some("main") => "main",
        Some(_) => "remote",
        None if message.contains("update the main") => "main",
        None => "remote",
    };
    let main_version = detail(body, "version")
        .or_else(|| detail(body, "main_version"))
        .and_then(Value::as_str)
        .map(clip)
        .unwrap_or_else(|| main_version.to_owned());
    let needs = range_at(detail(body, "needs"))
        .or_else(|| range_at(detail(body, "accepts")))
        .unwrap_or_else(|| match side {
            "main" => own_range(app),
            _ => own_range(&main_version),
        });
    Skew {
        side,
        remote_version: app.to_owned(),
        main_version,
        needs,
    }
}

fn is_version_refusal(body: &Value) -> bool {
    matches!(
        error_text(body, "kind").or_else(|| error_text(body, "code")),
        Some("VERSION_MISMATCH" | "VERSION_SKEW")
    )
}

impl Link {
    /// Takes one answer of the main, at `now` (Unix seconds). `main_version` is the version the
    /// pairing recorded, used when the answer names none.
    pub fn note(&mut self, answer: &Answer<'_>, now: u64, app: &str, main_version: &str) {
        let (status, body) = match answer {
            Answer::Unreachable(words) => {
                self.linked = false;
                self.last_error = Some(LinkError {
                    code: UNREACHABLE.to_owned(),
                    message: clip(words),
                });
                return;
            }
            Answer::Reached(status, body) => (*status, *body),
        };
        self.last_contact = Some(now);
        match status {
            401 => {
                let code = error_text(body, "kind").unwrap_or("UNAUTHORIZED");
                self.linked = false;
                self.revoked_at = match code {
                    "DEVICE_REVOKED" => {
                        detail(body, "revoked_at").and_then(Value::as_str).map(clip)
                    }
                    _ => None,
                };
                self.last_error = Some(LinkError {
                    code: code.to_owned(),
                    message: clip(error_text(body, "message").unwrap_or(super::UNPAIRED)),
                });
            }
            409 if is_version_refusal(body) => {
                let skew = skew_of_refusal(body, app, main_version);
                self.linked = true;
                self.revoked_at = None;
                self.last_error = Some(LinkError {
                    code: "VERSION_MISMATCH".to_owned(),
                    message: clip(error_text(body, "message").unwrap_or("the versions differ")),
                });
                self.skew = Some(skew);
            }
            _ => {
                self.linked = true;
                self.revoked_at = None;
                self.last_error = None;
                if let Some(accepts) = range_at(body.get("accepts")) {
                    let version = body
                        .pointer("/server/version")
                        .and_then(Value::as_str)
                        .unwrap_or(main_version);
                    self.skew = skew_of(app, &clip(version), &accepts);
                }
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn range(min: &str, max: &str) -> Range {
        Range {
            min: min.into(),
            max: max.into(),
        }
    }

    #[test]
    fn a_version_inside_the_accepted_range_has_no_skew() {
        let accepts = range("0.1.0", "0.1.x");
        assert_eq!(skew_of("0.1.0", "0.1.4", &accepts), None);
        assert_eq!(skew_of("0.1.9-rc1", "0.1.4", &accepts), None);
        assert_eq!(skew_of("not a version", "0.1.4", &accepts), None);
    }

    #[test]
    fn an_older_app_updates_itself_and_a_newer_one_asks_the_main_to_update() {
        let older = skew_of("0.1.3", "0.2.0", &range("0.2.0", "0.2.x"));
        assert_eq!(older.as_ref().map(|s| s.side), Some("remote"));
        assert_eq!(older.map(|s| s.needs), Some(range("0.2.0", "0.2.x")));
        let newer = skew_of("1.0.0", "0.9.2", &range("0.9.0", "0.9.x"));
        assert_eq!(newer.as_ref().map(|s| s.side), Some("main"));
        assert_eq!(newer.map(|s| s.needs), Some(range("1.0.0", "1.0.x")));
    }

    #[test]
    fn a_refusal_names_its_side_from_the_details_or_the_message() {
        let named = json!({"error": {"kind": "VERSION_MISMATCH", "message": "no",
            "details": {"side": "main", "version": "0.0.9"}}});
        let skew = skew_of_refusal(&named, "0.1.0", "0.1.0");
        assert_eq!((skew.side, skew.main_version.as_str()), ("main", "0.0.9"));
        let worded = json!({"error": {"kind": "VERSION_MISMATCH",
            "message": "the remote speaks 3 and this main speaks 1 to 2: update the remote"}});
        let skew = skew_of_refusal(&worded, "0.3.0", "0.2.1");
        assert_eq!(skew.side, "remote");
        assert_eq!(skew.needs, range("0.2.0", "0.2.x"));
    }

    #[test]
    fn an_answer_after_a_failure_clears_it_and_another_409_is_no_skew() {
        let mut link = Link::default();
        link.note(&Answer::Unreachable("cannot reach"), 5, "0.1.0", "0.1.0");
        assert_eq!((link.linked, link.last_contact), (false, None));
        let cancelled = json!({"error": {"kind": "CancelledError", "message": "cancelled"}});
        link.note(&Answer::Reached(409, &cancelled), 7, "0.1.0", "0.1.0");
        assert_eq!(link.skew, None);
        assert_eq!(link.last_error, None);
        assert_eq!((link.linked, link.last_contact), (true, Some(7)));
    }
}
