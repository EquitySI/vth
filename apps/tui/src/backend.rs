//! How the UI talks to the core: it runs `pbt` commands and reads their JSON. Nothing else.
//! A trait sits in between so the screens can be tested with a fake.

use std::io::{BufRead, BufReader, Read};
use std::path::PathBuf;
use std::process::{Command, Stdio};
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{Arc, Mutex};

use serde_json::Value;

/// A running command that can be stopped: its process id and the file whose creation asks it to
/// stop (`VT_CANCEL_FILE`, the same on every system).
#[derive(Clone, Debug)]
pub struct Handle {
    pub pid: u32,
    pub cancel_file: PathBuf,
}

pub type Pid = Arc<Mutex<Option<Handle>>>;

static COUNTER: AtomicU64 = AtomicU64::new(0);

pub trait Backend: Send + Sync {
    /// Runs `pbt <argv> --json` and returns the `data` of the envelope, or the error message.
    fn run(&self, argv: &[String]) -> Result<Value, String>;

    /// Runs `pbt <argv> --ndjson`, sends every event to `on_event` and returns the final data.
    /// `pid` receives the process id so a caller can cancel.
    fn stream(
        &self,
        argv: &[String],
        pid: &Pid,
        on_event: &mut dyn FnMut(Value),
    ) -> Result<Value, String>;
}

/// The real backend: a `pbt` executable.
pub struct PbtBackend {
    pub pbt: PathBuf,
    pub home: Option<PathBuf>,
}

impl PbtBackend {
    fn command(&self, argv: &[String], mode: &str, cancel_file: Option<&PathBuf>) -> Command {
        let mut cmd = Command::new(&self.pbt);
        cmd.args(argv);
        if let Some(home) = &self.home {
            cmd.arg("--home").arg(home);
        }
        if let Some(file) = cancel_file {
            cmd.env("VT_CANCEL_FILE", file);
        }
        cmd.arg(mode)
            .stdin(Stdio::null())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped());
        cmd
    }
}

fn data_of(envelope: &Value) -> Result<Value, String> {
    if envelope.get("ok").and_then(Value::as_bool) == Some(true) {
        return Ok(envelope.get("data").cloned().unwrap_or(Value::Null));
    }
    let message = envelope
        .pointer("/error/message")
        .and_then(Value::as_str)
        .unwrap_or("the command failed");
    let code = envelope
        .pointer("/error/code")
        .and_then(Value::as_str)
        .unwrap_or("ERROR");
    Err(format!("{code}: {message}"))
}

impl Backend for PbtBackend {
    fn run(&self, argv: &[String]) -> Result<Value, String> {
        let output = self
            .command(argv, "--json", None)
            .output()
            .map_err(|e| format!("cannot start {}: {e}", self.pbt.display()))?;
        let text = String::from_utf8_lossy(&output.stdout);
        let last = text.lines().rev().find(|l| !l.trim().is_empty());
        match last.and_then(|l| serde_json::from_str::<Value>(l).ok()) {
            Some(envelope) => data_of(&envelope),
            None => Err(String::from_utf8_lossy(&output.stderr).trim().to_owned()),
        }
    }

    fn stream(
        &self,
        argv: &[String],
        pid: &Pid,
        on_event: &mut dyn FnMut(Value),
    ) -> Result<Value, String> {
        let cancel_file = std::env::temp_dir().join(format!(
            "vt-tui-cancel-{}-{}",
            std::process::id(),
            COUNTER.fetch_add(1, Ordering::Relaxed)
        ));
        let mut child = self
            .command(argv, "--ndjson", Some(&cancel_file))
            .spawn()
            .map_err(|e| format!("cannot start {}: {e}", self.pbt.display()))?;
        if let Ok(mut slot) = pid.lock() {
            *slot = Some(Handle {
                pid: child.id(),
                cancel_file: cancel_file.clone(),
            });
        }
        let mut result: Option<Value> = None;
        if let Some(pipe) = child.stdout.take() {
            for line in BufReader::new(pipe).lines().map_while(Result::ok) {
                let Ok(event) = serde_json::from_str::<Value>(line.trim()) else {
                    continue;
                };
                let name = event.get("event").and_then(Value::as_str).unwrap_or("");
                if name == "result" || name == "error" {
                    result = Some(event.clone());
                }
                on_event(event);
            }
        }
        let mut stderr = String::new();
        if let Some(mut pipe) = child.stderr.take() {
            let _ = pipe.read_to_string(&mut stderr);
        }
        let _ = child.wait();
        let _ = std::fs::remove_file(&cancel_file);
        match result {
            Some(envelope) => data_of(&envelope),
            None => Err(stderr.trim().to_owned()),
        }
    }
}

/// Asks a running command to stop the same way on every system: creating its cancel file makes
/// the CLI cancel and exit with code 4. A command that has not stopped after a few seconds is
/// ended.
pub fn cancel(handle: &Handle) {
    let _ = std::fs::write(&handle.cancel_file, b"cancel\n");
    let handle = handle.clone();
    std::thread::spawn(move || {
        std::thread::sleep(std::time::Duration::from_secs(8));
        if handle.cancel_file.exists() {
            terminate(handle.pid);
        }
    });
}

/// Ends a process at once. Only a last resort.
fn terminate(pid: u32) {
    #[cfg(unix)]
    {
        if let Ok(pid) = i32::try_from(pid) {
            // SAFETY: `kill` only sends a signal to a process we started.
            unsafe {
                libc::kill(pid, libc::SIGTERM);
            }
        }
    }
    #[cfg(not(unix))]
    {
        let _ = Command::new("taskkill")
            .args(["/PID", &pid.to_string(), "/T", "/F"])
            .status();
    }
}
