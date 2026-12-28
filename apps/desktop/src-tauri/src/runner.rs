//! Runs `vth` as a child process and reads its JSON (`--json`) or events (`--ndjson`).
//! The arguments are passed one by one: there is no shell.

use std::collections::HashMap;
use std::ffi::OsString;
use std::io::{BufRead, BufReader, Read, Write};
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::{Arc, Mutex};
use std::thread;
use std::time::Duration;

use serde_json::{json, Value};

/// A running command: its process and the file that asks it to stop.
#[derive(Debug, Clone)]
pub struct Running {
    pub pid: u32,
    pub cancel_file: PathBuf,
}

/// Running commands by call id, so a call can be cancelled.
pub type Calls = Arc<Mutex<HashMap<String, Running>>>;

/// How long a command gets to stop after the cancel file was created, before it is ended.
const CANCEL_GRACE: Duration = Duration::from_secs(8);

/// An error envelope in the CLI's shape, for failures that happen before `vth` answers.
pub fn failure(code: &str, message: &str) -> Value {
    json!({
        "ok": false,
        "schema": "vt.error.v1",
        "error": { "code": code, "message": message, "details": {} }
    })
}

/// The arguments of one call: `argv` with `--home <home>` and the output `mode` added.
///
/// The CLI reads every word after a `--` as a positional, so the two flags go before the first
/// `--`; an argv without one keeps them last.
fn arguments(argv: &[String], home: &Path, mode: &str) -> Vec<OsString> {
    let split = argv
        .iter()
        .position(|word| word == "--")
        .unwrap_or(argv.len());
    let (options, rest) = argv.split_at(split);
    let mut args: Vec<OsString> = options.iter().map(OsString::from).collect();
    args.push("--home".into());
    args.push(home.as_os_str().to_owned());
    args.push(mode.into());
    args.extend(rest.iter().map(OsString::from));
    args
}

fn command(cli: &Path, home: &Path, argv: &[String], mode: &str, cancel_file: &Path) -> Command {
    let mut cmd = Command::new(cli);
    cmd.args(arguments(argv, home, mode))
        .env("VT_CANCEL_FILE", cancel_file)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        cmd.creation_flags(0x0800_0000); // CREATE_NO_WINDOW
    }
    cmd
}

/// Feeds `text` to the child's standard input on its own thread, so a large input cannot
/// deadlock against the child's output.
fn feed(child: &mut std::process::Child, text: Option<String>) {
    let pipe = child.stdin.take();
    if let (Some(mut pipe), Some(text)) = (pipe, text) {
        thread::spawn(move || {
            let _ = pipe.write_all(text.as_bytes());
        });
    }
}

/// Reads standard error on its own thread (the text of a crash, when there is no JSON).
fn read_stderr(child: &mut std::process::Child) -> thread::JoinHandle<String> {
    let pipe = child.stderr.take();
    thread::spawn(move || {
        let mut text = String::new();
        if let Some(mut pipe) = pipe {
            let _ = pipe.read_to_string(&mut text);
        }
        text
    })
}

fn last_json(text: &str) -> Option<Value> {
    text.lines()
        .rev()
        .map(str::trim)
        .filter(|line| !line.is_empty())
        .find_map(|line| serde_json::from_str::<Value>(line).ok())
}

/// Runs a command with `--json` and returns its envelope.
pub fn run_json(
    cli: &Path,
    home: &Path,
    argv: &[String],
    stdin: Option<String>,
    cancel_file: &Path,
    on_spawn: &dyn Fn(u32),
) -> Result<Value, String> {
    let mut child = command(cli, home, argv, "--json", cancel_file)
        .spawn()
        .map_err(|e| format!("cannot start {}: {e}", cli.display()))?;
    on_spawn(child.id());
    feed(&mut child, stdin);
    let errors = read_stderr(&mut child);
    let mut out = String::new();
    if let Some(mut pipe) = child.stdout.take() {
        let _ = pipe.read_to_string(&mut out);
    }
    let _ = child.wait();
    let stderr = errors.join().unwrap_or_default();
    Ok(last_json(&out).unwrap_or_else(|| failure("INTERNAL", stderr.trim())))
}

/// Runs a streaming command with `--ndjson`. Every event goes to `on_event`; the final
/// `result` or `error` event comes back as the envelope.
pub fn run_stream(
    cli: &Path,
    home: &Path,
    argv: &[String],
    stdin: Option<String>,
    cancel_file: &Path,
    on_spawn: &dyn Fn(u32),
    on_event: &mut dyn FnMut(Value),
) -> Result<Value, String> {
    let mut child = command(cli, home, argv, "--ndjson", cancel_file)
        .spawn()
        .map_err(|e| format!("cannot start {}: {e}", cli.display()))?;
    on_spawn(child.id());
    feed(&mut child, stdin);
    let errors = read_stderr(&mut child);
    let mut final_event: Option<Value> = None;
    if let Some(pipe) = child.stdout.take() {
        for line in BufReader::new(pipe).lines().map_while(Result::ok) {
            let Ok(event) = serde_json::from_str::<Value>(line.trim()) else {
                continue;
            };
            if is_final(&event) {
                final_event = Some(event.clone());
            }
            on_event(event);
        }
    }
    let _ = child.wait();
    let stderr = errors.join().unwrap_or_default();
    Ok(match final_event {
        Some(event) => envelope_of(event),
        None => failure("INTERNAL", stderr.trim()),
    })
}

/// Whether an event ends a streaming call: its `result` or its `error`.
pub fn is_final(event: &Value) -> bool {
    matches!(
        event.get("event").and_then(Value::as_str),
        Some("result" | "error")
    )
}

/// The envelope a final event carries: the event without its `event` name.
pub fn envelope_of(event: Value) -> Value {
    match event {
        Value::Object(mut map) => {
            map.remove("event");
            Value::Object(map)
        }
        other => other,
    }
}

/// Ends a process at once (`SIGTERM` on Unix, `taskkill` on Windows). Only a last resort.
pub fn terminate(pid: u32) {
    #[cfg(unix)]
    {
        if let Ok(pid) = i32::try_from(pid) {
            // SAFETY: `kill` only sends a signal to a process id we started.
            unsafe {
                libc::kill(pid, libc::SIGTERM);
            }
        }
    }
    #[cfg(windows)]
    {
        let _ = Command::new("taskkill")
            .args(["/PID", &pid.to_string(), "/T", "/F"])
            .status();
    }
}

/// Asks a running command to stop the same way on every system: creating its cancel file makes
/// the CLI cancel and exit with code 4 (`VT_CANCEL_FILE`). If it is still running after the
/// grace period it is ended.
pub fn request_cancel(calls: &Calls, call_id: &str) {
    let running = calls.lock().ok().and_then(|map| map.get(call_id).cloned());
    let Some(running) = running else {
        return;
    };
    let _ = std::fs::write(&running.cancel_file, b"cancel\n");
    let calls = Arc::clone(calls);
    let call_id = call_id.to_owned();
    thread::spawn(move || {
        thread::sleep(CANCEL_GRACE);
        let still = calls.lock().ok().and_then(|map| map.get(&call_id).cloned());
        if let Some(still) = still {
            terminate(still.pid);
        }
    });
}

/// Stops every running command (the app is closing).
pub fn terminate_all(calls: &Calls) {
    if let Ok(map) = calls.lock() {
        for running in map.values() {
            terminate(running.pid);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_last_json_line_is_the_answer() {
        let text = "noise\n{\"a\":1}\n\n{\"ok\":true}\n";
        assert_eq!(last_json(text), Some(json!({"ok": true})));
        assert_eq!(last_json("no json here"), None);
    }

    #[test]
    fn a_failure_has_the_cli_error_shape() {
        let value = failure("INTERNAL", "boom");
        assert_eq!(value["ok"], false);
        assert_eq!(value["error"]["code"], "INTERNAL");
        assert_eq!(value["schema"], "vt.error.v1");
    }

    /// The program of a fake `vth`: the shell reads the script, so nothing executes a file this
    /// process has just written. A child that another test starts holds such a file open for
    /// writing for a moment, and to execute it then fails with "Text file busy".
    #[cfg(unix)]
    const SHELL: &str = "/bin/sh";

    #[cfg(unix)]
    #[test]
    fn a_json_command_and_a_stream_are_read_from_a_fake_vth() {
        let dir = std::env::temp_dir().join(format!("vt-fake-vth-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap_or_default();
        let script = dir.join("vth");
        let body = "for a in \"$@\"; do last=$a; done\n\
            if [ \"$last\" = \"--ndjson\" ]; then\n\
              echo '{\"event\":\"start\",\"command\":\"x\"}'\n\
              echo '{\"event\":\"progress\",\"percent\":50.0}'\n\
              echo '{\"event\":\"result\",\"ok\":true,\"schema\":\"vt.x.v1\",\"data\":{\"n\":2}}'\n\
            else\n\
              echo '{\"ok\":true,\"schema\":\"vt.x.v1\",\"data\":{\"n\":1}}'\n\
            fi\n";
        std::fs::write(&script, body).unwrap_or_default();
        let shell = Path::new(SHELL);
        let args = vec![script.to_string_lossy().into_owned(), "x".to_owned()];
        let one =
            run_json(shell, &dir, &args, None, &dir.join("cancel"), &|_| {}).unwrap_or_default();
        assert_eq!(one["data"]["n"], 1);
        let mut seen = Vec::new();
        let two = run_stream(
            shell,
            &dir,
            &args,
            None,
            &dir.join("cancel"),
            &|_| {},
            &mut |e| seen.push(e),
        )
        .unwrap_or_default();
        assert_eq!(two["data"]["n"], 2);
        assert!(two.get("event").is_none());
        assert_eq!(seen.len(), 3);
        let _ = std::fs::remove_dir_all(dir);
    }

    fn words(items: &[&str]) -> Vec<String> {
        items.iter().map(|s| (*s).to_owned()).collect()
    }

    /// The arguments `command` gives the program: nothing is started, so these tests do not
    /// compete with the ones that run a fake `vth`.
    fn given(argv: &[&str], mode: &str) -> Vec<String> {
        let home = Path::new("/h");
        let cmd = command(Path::new("vth"), home, &words(argv), mode, Path::new("/c"));
        cmd.get_args()
            .map(|arg| arg.to_string_lossy().into_owned())
            .collect()
    }

    #[test]
    fn a_call_without_a_double_dash_keeps_the_flags_last() {
        assert_eq!(
            given(&["backtest", "-a", "mom"], "--json"),
            words(&["backtest", "-a", "mom", "--home", "/h", "--json"])
        );
    }

    #[test]
    fn a_json_call_puts_the_flags_before_the_double_dash() {
        let argv = ["chat", "send", "--harness", "claude", "--", "s_1", "--json"];
        assert_eq!(
            given(&argv, "--json"),
            words(&[
                "chat",
                "send",
                "--harness",
                "claude",
                "--home",
                "/h",
                "--json",
                "--",
                "s_1",
                "--json"
            ])
        );
    }

    #[test]
    fn a_stream_call_puts_the_flags_before_the_double_dash() {
        assert_eq!(
            given(&["chat", "send", "--", "-hello"], "--ndjson"),
            words(&["chat", "send", "--home", "/h", "--ndjson", "--", "-hello"])
        );
    }

    #[test]
    fn a_double_dash_with_nothing_after_it_is_kept() {
        assert_eq!(
            given(&["chat", "send", "--"], "--json"),
            words(&["chat", "send", "--home", "/h", "--json", "--"])
        );
    }

    #[test]
    fn only_the_first_double_dash_ends_the_options() {
        assert_eq!(
            given(&["a", "--", "b", "--", "--home"], "--json"),
            words(&["a", "--home", "/h", "--json", "--", "b", "--", "--home"])
        );
    }

    /// How long the cancel test waits for each step before it fails.
    #[cfg(unix)]
    const STEP_LIMIT: Duration = Duration::from_secs(20);

    #[cfg(unix)]
    #[test]
    fn creating_the_cancel_file_ends_a_running_command() {
        use std::sync::mpsc;
        use std::time::Instant;
        let dir = std::env::temp_dir().join(format!("vt-cancel-test-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap_or_default();
        let script = dir.join("vth");
        let body = "while [ ! -f \"$VT_CANCEL_FILE\" ]; do sleep 0.05; done\n\
            echo '{\"event\":\"error\",\"ok\":false,\"schema\":\"vt.error.v1\",\"error\":{\"code\":\"CANCELLED\",\"message\":\"c\"}}'\n";
        std::fs::write(&script, body).unwrap_or_default();
        let calls: Calls = Arc::new(Mutex::new(HashMap::new()));
        let cancel_file = dir.join("cancel");
        let (sender, receiver) = mpsc::channel();
        {
            let (calls, dir, script, cancel_file) = (
                Arc::clone(&calls),
                dir.clone(),
                script.clone(),
                cancel_file.clone(),
            );
            thread::spawn(move || {
                let register = |pid| {
                    if let Ok(mut map) = calls.lock() {
                        map.insert(
                            "c_1".to_owned(),
                            Running {
                                pid,
                                cancel_file: cancel_file.clone(),
                            },
                        );
                    }
                };
                let result = run_stream(
                    Path::new(SHELL),
                    &dir,
                    &[script.to_string_lossy().into_owned(), "x".to_owned()],
                    None,
                    &cancel_file,
                    &register,
                    &mut |_| {},
                );
                let _ = sender.send(result);
            });
        }
        // A failure must not leave the script looping: creating its cancel file ends it.
        let give_up = |message: String| -> ! {
            let _ = std::fs::write(&cancel_file, b"cancel\n");
            panic!("{message}");
        };
        let deadline = Instant::now() + STEP_LIMIT;
        while calls.lock().map(|m| m.is_empty()).unwrap_or(true) {
            if let Ok(early) = receiver.try_recv() {
                give_up(format!(
                    "the fake vth ended before it registered its process: {early:?}"
                ));
            }
            if Instant::now() > deadline {
                give_up(format!(
                    "the fake vth did not register its process within {STEP_LIMIT:?}"
                ));
            }
            thread::sleep(Duration::from_millis(20));
        }
        request_cancel(&calls, "c_1");
        let result = match receiver.recv_timeout(STEP_LIMIT) {
            Ok(result) => result.unwrap_or_default(),
            Err(_) => give_up(format!(
                "the command was still running {STEP_LIMIT:?} after its cancel file was created"
            )),
        };
        assert_eq!(result["error"]["code"], "CANCELLED");
        let _ = std::fs::remove_dir_all(dir);
    }
}
