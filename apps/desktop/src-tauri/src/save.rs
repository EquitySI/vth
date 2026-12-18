//! Saves a file the page made (an export) where the person chooses.
//!
//! The page sends the bytes and a suggested name, never a path. This command opens the system's
//! save dialog itself and writes the bytes to the path the person picked in it, so the only file
//! the page can write is one a person just chose. A command that took a path, or the `fs` plugin's
//! `write_file`, would let any script of the page write any file the app may write; and the page
//! does not need `dialog:allow-save` either, since the dialog does not run from it.

use std::path::{Path, PathBuf};

use tauri::ipc::{InvokeBody, Request};
use tauri::{AppHandle, Runtime};
use tauri_plugin_dialog::DialogExt;

/// The header that carries the suggested name, percent-encoded (`encodeURIComponent`).
pub const NAME_HEADER: &str = "x-vt-file-name";
/// The most characters of a suggested name that are kept.
const NAME_MAX: usize = 120;
/// The name the dialog suggests when the page gave none that can be used.
const FALLBACK: &str = "export";

/// Asks where to save; `None` when the person cancels.
pub trait Picker {
    fn pick(&self, suggested: &str) -> Option<PathBuf>;
}

impl<R: Runtime> Picker for AppHandle<R> {
    fn pick(&self, suggested: &str) -> Option<PathBuf> {
        self.dialog()
            .file()
            .set_file_name(suggested)
            .blocking_save_file()
            .and_then(|chosen| chosen.into_path().ok())
    }
}

/// `%XX` sequences of `text` decoded; `None` when they do not make UTF-8.
fn percent_decode(text: &str) -> Option<String> {
    let bytes = text.as_bytes();
    let mut out = Vec::with_capacity(bytes.len());
    let mut at = 0;
    while at < bytes.len() {
        if bytes[at] == b'%' {
            let hex = text.get(at + 1..at + 3)?;
            out.push(u8::from_str_radix(hex, 16).ok()?);
            at += 3;
        } else {
            out.push(bytes[at]);
            at += 1;
        }
    }
    String::from_utf8(out).ok()
}

/// The file name the dialog suggests: the last part of what the page sent, without control
/// characters or a leading dot, at most [`NAME_MAX`] characters. It only fills the dialog's field;
/// the person can change it, and the folder is always theirs to choose.
pub fn suggested_name(raw: &str) -> String {
    let last = raw.rsplit(['/', '\\']).next().unwrap_or_default();
    let clean: String = last
        .chars()
        .filter(|c| !c.is_control() && !matches!(c, ':' | '*' | '?' | '"' | '<' | '>' | '|'))
        .take(NAME_MAX)
        .collect();
    let clean = clean.trim().trim_start_matches('.').trim();
    if clean.is_empty() {
        FALLBACK.to_owned()
    } else {
        clean.to_owned()
    }
}

fn write(path: &Path, bytes: &[u8]) -> Result<(), String> {
    std::fs::write(path, bytes).map_err(|e| format!("cannot write {}: {e}", path.display()))
}

/// Asks where to save `bytes` and writes them there. Returns the path written, or `None` when the
/// person cancelled (nothing is written then).
pub fn save_with(picker: &impl Picker, name: &str, bytes: &[u8]) -> Result<Option<String>, String> {
    let Some(path) = picker.pick(&suggested_name(name)) else {
        return Ok(None);
    };
    write(&path, bytes)?;
    Ok(Some(path.display().to_string()))
}

/// The bytes of the file: the raw body of the call, or, when the window's calls fall back to
/// `postMessage`, the same bytes as a JSON array of numbers.
fn bytes_of(body: &InvokeBody) -> Result<Vec<u8>, String> {
    match body {
        InvokeBody::Raw(bytes) => Ok(bytes.clone()),
        InvokeBody::Json(value) if value.is_array() => serde_json::from_value(value.clone())
            .map_err(|_| "send the file as bytes (a Uint8Array body).".to_owned()),
        InvokeBody::Json(_) => Err("send the file as bytes (a Uint8Array body).".to_owned()),
    }
}

/// The bytes of the file, and its name from [`NAME_HEADER`].
fn parts(request: &Request<'_>) -> Result<(String, Vec<u8>), String> {
    let bytes = bytes_of(request.body())?;
    let name = request
        .headers()
        .get(NAME_HEADER)
        .and_then(|value| value.to_str().ok())
        .and_then(percent_decode)
        .unwrap_or_default();
    Ok((name, bytes))
}

/// Saves the bytes of the call where the person chooses in the system's save dialog. The dialog
/// blocks, so it runs off the main thread.
#[tauri::command]
pub async fn app_save_file(app: AppHandle, request: Request<'_>) -> Result<Option<String>, String> {
    let (name, bytes) = parts(&request)?;
    tauri::async_runtime::spawn_blocking(move || save_with(&app, &name, &bytes))
        .await
        .map_err(|e| e.to_string())?
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::cell::RefCell;

    /// A dialog that answers `choice` and records the name it was offered.
    struct Dialog {
        choice: Option<PathBuf>,
        offered: RefCell<Vec<String>>,
    }

    impl Picker for Dialog {
        fn pick(&self, suggested: &str) -> Option<PathBuf> {
            self.offered.borrow_mut().push(suggested.to_owned());
            self.choice.clone()
        }
    }

    fn scratch(name: &str) -> PathBuf {
        let dir = std::env::temp_dir().join(format!("vt-save-{name}-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        let _ = std::fs::create_dir_all(&dir);
        dir
    }

    #[test]
    fn save_the_bytes_go_to_the_path_the_person_picked() {
        let dir = scratch("picked");
        let target = dir.join("runs.csv");
        let dialog = Dialog {
            choice: Some(target.clone()),
            offered: RefCell::default(),
        };
        let bytes = b"date,close\n2026-12-18,1.5\n\x00\xff";
        let saved = save_with(&dialog, "runs.csv", bytes);
        assert_eq!(saved, Ok(Some(target.display().to_string())));
        assert_eq!(std::fs::read(&target).ok(), Some(bytes.to_vec()));
        assert_eq!(*dialog.offered.borrow(), vec!["runs.csv".to_owned()]);
        let _ = std::fs::remove_dir_all(dir);
    }

    #[test]
    fn save_a_cancel_writes_nothing() {
        let dir = scratch("cancel");
        let dialog = Dialog {
            choice: None,
            offered: RefCell::default(),
        };
        assert_eq!(save_with(&dialog, "x.csv", b"1"), Ok(None));
        assert_eq!(std::fs::read_dir(&dir).map(Iterator::count).ok(), Some(0));
        let _ = std::fs::remove_dir_all(dir);
    }

    #[test]
    fn save_a_path_that_cannot_be_written_says_so() {
        let dir = scratch("refused");
        let dialog = Dialog {
            choice: Some(dir.join("missing-folder").join("x.csv")),
            offered: RefCell::default(),
        };
        let saved = save_with(&dialog, "x.csv", b"1");
        assert!(saved.is_err_and(|e| e.starts_with("cannot write")));
        let _ = std::fs::remove_dir_all(dir);
    }

    #[test]
    fn save_a_path_in_the_name_only_suggests_its_last_part() {
        assert_eq!(
            suggested_name("../../.ssh/authorized_keys"),
            "authorized_keys"
        );
        assert_eq!(suggested_name("C:\\Windows\\system.ini"), "system.ini");
        assert_eq!(suggested_name("/etc/passwd"), "passwd");
        assert_eq!(suggested_name(".bashrc"), "bashrc");
        assert_eq!(suggested_name("a\u{0}b\nc?.csv"), "abc.csv");
        assert_eq!(suggested_name(""), "export");
        assert_eq!(suggested_name("../"), "export");
        assert_eq!(suggested_name("Lợi nhuận 2026.csv"), "Lợi nhuận 2026.csv");
        assert_eq!(suggested_name(&"é".repeat(500)).chars().count(), NAME_MAX);
    }

    #[test]
    fn save_the_bytes_come_raw_or_as_a_json_array() {
        assert_eq!(bytes_of(&InvokeBody::Raw(vec![0, 255])), Ok(vec![0, 255]));
        let array = InvokeBody::Json(serde_json::json!([0, 7, 255]));
        assert_eq!(bytes_of(&array), Ok(vec![0, 7, 255]));
        assert!(bytes_of(&InvokeBody::Json(serde_json::json!([256]))).is_err());
        assert!(bytes_of(&InvokeBody::Json(
            serde_json::json!({ "path": "/etc/passwd" })
        ))
        .is_err());
        assert!(bytes_of(&InvokeBody::Json(serde_json::json!("text"))).is_err());
    }

    #[test]
    fn save_the_name_header_is_percent_decoded() {
        assert_eq!(
            percent_decode("L%E1%BB%A3i%20nhu%E1%BA%ADn.csv").as_deref(),
            Some("Lợi nhuận.csv")
        );
        assert_eq!(percent_decode("plain.csv").as_deref(), Some("plain.csv"));
        assert_eq!(percent_decode("bad%zz"), None);
        assert_eq!(percent_decode("cut%E"), None);
        assert_eq!(percent_decode("%FF"), None);
    }
}
