//! The app's one long-lived `vth worker --stdio` (Spec 28 APP-08, D-120).
//!
//! The app starts the worker on its first call and sends it every allow-listed command, so the
//! worker's data cache serves every backtest while the app is open. A request is one line of
//! JSON on the worker's standard input, an answer or an event one line on its standard output,
//! each carrying the request's `id`:
//!
//! ```text
//! {"id": "c_17", "argv": ["backtest", "-a", "mom"], "stdin": null, "stream": false}
//! {"id": "c_17", "envelope": {...}}              the answer of a call with `stream` false
//! {"id": "c_17", "event": {"event": "progress"}}  `stream` true: each event, the result last
//! {"cancel": "c_17"}                              ends that call and no other
//! ```
//!
//! Only the app's pipes reach the worker: no port, no socket and no file. Its standard error
//! goes to the app's own, line by line, with the worker's pid.
//!
//! A reader thread routes every line to the call that owns its `id`. When the worker exits, the
//! calls in flight end with an `INTERNAL` envelope ("the vth worker stopped") and the next call
//! starts a new worker. A worker that cannot start (no `worker` command, no answer to the first
//! call) is not retried for [`COOLDOWN`], and the calls go to [`Outcome::Unavailable`]: the
//! caller spawns one `vth` for each, as it did before the worker.

use std::collections::{HashMap, VecDeque};
use std::io::{BufRead, BufReader, Read, Write};
use std::path::{Path, PathBuf};
use std::process::{ChildStdin, Command, Stdio};
use std::sync::mpsc::{self, Receiver, Sender};
use std::sync::{Arc, Mutex, MutexGuard, PoisonError};
use std::thread;
use std::time::{Duration, Instant};

use serde_json::{json, Value};

use crate::allowlist;
use crate::runner::{self, Calls, Running};
use crate::updater::{self, Closing};

/// The message of the `INTERNAL` envelope of a call the worker did not finish.
pub const STOPPED: &str = "the vth worker stopped";

/// How long a new worker gets to answer its first call before it counts as not started.
const START_TIMEOUT: Duration = Duration::from_secs(60);

/// How long a worker that could not start is left alone before the next call tries again.
const COOLDOWN: Duration = Duration::from_secs(30);

/// Whether `id` is the key of a worker process in the app's table of running commands (which is
/// not a call, and no call id): a cancel of it is ignored.
pub fn is_worker_key(id: &str) -> bool {
    id.starts_with(KEY_PREFIX)
}

const KEY_PREFIX: &str = "worker:";

/// The id of the first call of a worker, which only proves that it runs.
const PROBE_ID: &str = "start";

/// The lines of a worker's standard error kept to explain a start that failed.
const STDERR_TAIL: usize = 20;

/// What the reader hands to the thread that waits for a call.
enum Message {
    /// An event of a streaming call (the last one is the `result` or `error`).
    Event(Value),
    /// The envelope that answers a call (also the refusal of a streaming call).
    Answer(Value),
    /// The worker is gone.
    Stopped,
}

/// One call to make.
pub struct Request<'a> {
    pub id: &'a str,
    pub argv: &'a [String],
    pub stdin: Option<String>,
    pub stream: bool,
}

/// What [`Worker::call`] makes of a call.
#[derive(Debug)]
pub enum Outcome {
    /// The envelope of the call, also an `INTERNAL` one when the worker stopped.
    Answer(Value),
    /// There is no worker and none can start: the call has not been sent.
    Unavailable,
}

fn locked<T>(mutex: &Mutex<T>) -> MutexGuard<'_, T> {
    mutex.lock().unwrap_or_else(PoisonError::into_inner)
}

/// The calls of one worker process by id, and whether the process is gone.
struct Table {
    stopped: bool,
    calls: HashMap<String, Sender<Message>>,
}

/// One worker process: its input pipe, and the calls that wait for its output.
struct Process {
    pid: u32,
    input: Mutex<Option<ChildStdin>>,
    table: Mutex<Table>,
    stderr: Mutex<VecDeque<String>>,
}

impl Process {
    fn alive(&self) -> bool {
        !locked(&self.table).stopped
    }

    /// Records a call that is about to be sent; `None` when the worker is gone.
    fn register(&self, id: &str) -> Option<Receiver<Message>> {
        let mut table = locked(&self.table);
        if table.stopped {
            return None;
        }
        let (sender, receiver) = mpsc::channel();
        table.calls.insert(id.to_owned(), sender);
        Some(receiver)
    }

    fn forget(&self, id: &str) {
        locked(&self.table).calls.remove(id);
    }

    /// Writes one line, whole, to the worker. False when the pipe is closed or broken.
    fn send_line(&self, value: &Value) -> bool {
        let mut line = value.to_string();
        line.push('\n');
        let mut input = locked(&self.input);
        let Some(pipe) = input.as_mut() else {
            return false;
        };
        if pipe
            .write_all(line.as_bytes())
            .and_then(|()| pipe.flush())
            .is_ok()
        {
            return true;
        }
        *input = None;
        false
    }

    /// Ends the worker's input: it finishes its calls and exits.
    fn close_input(&self) {
        *locked(&self.input) = None;
    }

    /// Sends the cancel of a call this process runs; false when it does not run it.
    fn cancel(&self, id: &str) -> bool {
        if !locked(&self.table).calls.contains_key(id) {
            return false;
        }
        self.send_line(&json!({ "cancel": id }))
    }

    /// Sends the request and waits for what ends the call.
    fn call(&self, request: &Request, on_event: &mut dyn FnMut(Value)) -> Value {
        let Some(receiver) = self.register(request.id) else {
            return runner::failure("INTERNAL", STOPPED);
        };
        let line = json!({
            "id": request.id,
            "argv": request.argv,
            "stdin": request.stdin,
            "stream": request.stream,
        });
        if !self.send_line(&line) {
            self.forget(request.id);
            return runner::failure("INTERNAL", STOPPED);
        }
        loop {
            match receiver.recv() {
                Ok(Message::Answer(envelope)) => return envelope,
                Ok(Message::Event(event)) => {
                    if request.stream {
                        on_event(event.clone());
                    }
                    if runner::is_final(&event) {
                        return runner::envelope_of(event);
                    }
                }
                Ok(Message::Stopped) | Err(_) => return runner::failure("INTERNAL", STOPPED),
            }
        }
    }

    /// The first call of a worker: `version`, to see that it answers.
    fn answers_within(&self, timeout: Duration) -> bool {
        let Some(receiver) = self.register(PROBE_ID) else {
            return false;
        };
        let line = json!({ "id": PROBE_ID, "argv": ["version"], "stdin": null, "stream": false });
        if !self.send_line(&line) {
            self.forget(PROBE_ID);
            return false;
        }
        let answered = matches!(receiver.recv_timeout(timeout), Ok(Message::Answer(_)));
        if !answered {
            self.forget(PROBE_ID);
        }
        answered
    }

    /// Hands one line of the worker's output to the call it belongs to.
    fn route(&self, line: &[u8]) {
        let text = String::from_utf8_lossy(line);
        let Ok(value) = serde_json::from_str::<Value>(text.trim()) else {
            return;
        };
        let Some(id) = value.get("id").and_then(Value::as_str) else {
            // A line the worker could not attribute: it answers a line the app never sends.
            eprintln!(
                "vth worker {}: unattributed line: {}",
                self.pid,
                text.trim()
            );
            return;
        };
        let mut table = locked(&self.table);
        if let Some(envelope) = value.get("envelope") {
            if let Some(sender) = table.calls.remove(id) {
                let _ = sender.send(Message::Answer(envelope.clone()));
            }
        } else if let Some(event) = value.get("event") {
            let last = runner::is_final(event);
            let sender = if last {
                table.calls.remove(id)
            } else {
                table.calls.get(id).cloned()
            };
            if let Some(sender) = sender {
                let _ = sender.send(Message::Event(event.clone()));
            }
        }
    }

    /// The worker is gone: every call that waits ends, and no call is accepted.
    fn stop(&self) {
        let mut table = locked(&self.table);
        table.stopped = true;
        for (_, sender) in table.calls.drain() {
            let _ = sender.send(Message::Stopped);
        }
        drop(table);
        self.close_input();
    }

    fn stderr_tail(&self) -> String {
        locked(&self.stderr)
            .iter()
            .cloned()
            .collect::<Vec<_>>()
            .join(" | ")
    }
}

/// The worker for a `vth` and a data directory.
struct Live {
    process: Arc<Process>,
    cli: PathBuf,
    home: PathBuf,
}

/// A start that failed, and when.
struct Failed {
    cli: PathBuf,
    home: PathBuf,
    at: Instant,
}

#[derive(Default)]
struct State {
    current: Option<Live>,
    /// Workers left behind by a change of `vth` or data directory: they finish their calls.
    retired: Vec<Arc<Process>>,
    failed: Option<Failed>,
}

/// The app's worker: started on the first call, one at a time.
pub struct Worker {
    state: Mutex<State>,
    /// Held while a worker starts, so that calls that come together start one; `state` is not
    /// held then, and a cancel never waits for a start.
    starting: Mutex<()>,
    start_timeout: Duration,
    cooldown: Duration,
}

impl Default for Worker {
    fn default() -> Self {
        Self::new(START_TIMEOUT, COOLDOWN)
    }
}

impl Worker {
    pub fn new(start_timeout: Duration, cooldown: Duration) -> Self {
        Self {
            state: Mutex::new(State::default()),
            starting: Mutex::new(()),
            start_timeout,
            cooldown,
        }
    }

    /// Sends one call to the worker, starting it if it is not running, and waits for its
    /// answer; every event of a streaming call goes to `on_event` first.
    ///
    /// The argv is checked against the allow-list here too (APP-02): nothing else reaches the
    /// worker. `calls` and `closing` record the worker's process so that the app's exit and its
    /// updater end it with the other running commands.
    pub fn call(
        &self,
        cli: &Path,
        home: &Path,
        request: &Request,
        on_event: &mut dyn FnMut(Value),
        calls: &Calls,
        closing: &Closing,
    ) -> Result<Outcome, String> {
        allowlist::resolve(request.argv)?;
        allowlist::check_flags(request.argv)?;
        let Some(process) = self.process(cli, home, calls, closing) else {
            return Ok(Outcome::Unavailable);
        };
        Ok(Outcome::Answer(process.call(request, on_event)))
    }

    /// Asks the worker that runs `id` to cancel it; false when no worker runs it.
    pub fn cancel(&self, id: &str) -> bool {
        let state = locked(&self.state);
        let current = state.current.iter().map(|live| &live.process);
        let mut all = current.chain(state.retired.iter());
        all.any(|process| process.cancel(id))
    }

    /// Ends the worker's input: it finishes its calls and exits (the app is closing).
    pub fn shutdown(&self) {
        let mut state = locked(&self.state);
        if let Some(live) = state.current.take() {
            live.process.close_input();
        }
        for process in state.retired.drain(..) {
            process.close_input();
        }
    }

    /// The process of the worker to use for this `vth` and data directory.
    fn process(
        &self,
        cli: &Path,
        home: &Path,
        calls: &Calls,
        closing: &Closing,
    ) -> Option<Arc<Process>> {
        let _starting = locked(&self.starting);
        {
            let mut state = locked(&self.state);
            state.retired.retain(|process| process.alive());
            if let Some(live) = state.current.take() {
                if live.process.alive() {
                    if live.cli == cli && live.home == home {
                        let process = Arc::clone(&live.process);
                        state.current = Some(live);
                        return Some(process);
                    }
                    // Another `vth` or data directory was set: the old worker ends its calls.
                    live.process.close_input();
                    state.retired.push(live.process);
                }
            }
            if let Some(failed) = &state.failed {
                if failed.cli == cli && failed.home == home && failed.at.elapsed() < self.cooldown {
                    return None;
                }
            }
        }
        let started = self.start(cli, home, calls, closing);
        let mut state = locked(&self.state);
        match started {
            Ok(process) => {
                state.failed = None;
                state.current = Some(Live {
                    process: Arc::clone(&process),
                    cli: cli.to_path_buf(),
                    home: home.to_path_buf(),
                });
                Some(process)
            }
            Err(error) => {
                eprintln!("vth worker: {error}; spawning one vth for each command");
                state.failed = Some(Failed {
                    cli: cli.to_path_buf(),
                    home: home.to_path_buf(),
                    at: Instant::now(),
                });
                None
            }
        }
    }

    /// Starts `vth worker --stdio` and waits for its first answer.
    fn start(
        &self,
        cli: &Path,
        home: &Path,
        calls: &Calls,
        closing: &Closing,
    ) -> Result<Arc<Process>, String> {
        let mut child = command(cli, home)
            .spawn()
            .map_err(|e| format!("cannot start {} worker --stdio: {e}", cli.display()))?;
        let pid = child.id();
        let key = format!("{KEY_PREFIX}{pid}");
        let cancel_file =
            std::env::temp_dir().join(format!("vt-cancel-{}-{key}", std::process::id()));
        updater::track(
            calls,
            closing,
            key.clone(),
            Running {
                pid,
                cancel_file: cancel_file.clone(),
            },
        );
        let process = Arc::new(Process {
            pid,
            input: Mutex::new(child.stdin.take()),
            table: Mutex::new(Table {
                stopped: false,
                calls: HashMap::new(),
            }),
            stderr: Mutex::new(VecDeque::new()),
        });
        if let Some(pipe) = child.stderr.take() {
            let process = Arc::clone(&process);
            thread::spawn(move || log_stderr(&process, pipe));
        }
        let Some(output) = child.stdout.take() else {
            return Err("the worker has no output pipe".to_owned());
        };
        let reader = Arc::clone(&process);
        let calls = Arc::clone(calls);
        thread::spawn(move || {
            let mut output = BufReader::new(output);
            let mut line = Vec::new();
            loop {
                line.clear();
                match output.read_until(b'\n', &mut line) {
                    Ok(0) | Err(_) => break,
                    Ok(_) => reader.route(&line),
                }
            }
            if let Ok(mut map) = calls.lock() {
                map.remove(&key);
            }
            let _ = std::fs::remove_file(&cancel_file);
            reader.stop();
            let _ = child.wait();
        });
        if process.answers_within(self.start_timeout) {
            return Ok(process);
        }
        runner::terminate(pid);
        process.stop();
        let tail = process.stderr_tail();
        Err(format!("the worker did not answer ({tail})"))
    }
}

fn command(cli: &Path, home: &Path) -> Command {
    let mut cmd = Command::new(cli);
    cmd.arg("worker")
        .arg("--stdio")
        .arg("--home")
        .arg(home)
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

/// Copies the worker's standard error to the app's, one line at a time, and keeps the last lines.
fn log_stderr(process: &Process, pipe: impl Read) {
    for line in BufReader::new(pipe).lines().map_while(Result::ok) {
        eprintln!("vth worker {}: {line}", process.pid);
        let mut tail = locked(&process.stderr);
        if tail.len() == STDERR_TAIL {
            tail.pop_front();
        }
        tail.push_back(line);
    }
}

#[cfg(all(test, unix))]
mod tests {
    use super::*;
    use std::os::unix::fs::PermissionsExt;
    use std::sync::atomic::AtomicBool;
    use std::sync::mpsc;

    /// A `vth` that is the fake worker, on its own data directory.
    struct Fake {
        dir: PathBuf,
        cli: PathBuf,
        home: PathBuf,
        calls: Calls,
        closing: Closing,
    }

    impl Fake {
        fn new(name: &str) -> Fake {
            let dir = std::env::temp_dir().join(format!("vt-worker-{name}-{}", std::process::id()));
            let _ = std::fs::remove_dir_all(&dir);
            let home = dir.join("home");
            std::fs::create_dir_all(&home).unwrap_or_default();
            let script = Path::new(env!("CARGO_MANIFEST_DIR")).join("tests/fake_worker.py");
            let cli = dir.join("vth");
            let body = format!("#!/bin/sh\nexec python3 '{}' \"$@\"\n", script.display());
            std::fs::write(&cli, body).unwrap_or_default();
            let _ = std::fs::set_permissions(&cli, std::fs::Permissions::from_mode(0o755));
            Fake {
                dir,
                cli,
                home,
                calls: Arc::default(),
                closing: Arc::new(AtomicBool::new(false)),
            }
        }

        /// A call with `--alpha` set, as a plain (not streaming) call.
        fn run(&self, worker: &Worker, id: &str, alpha: &str) -> Value {
            self.run_in(
                worker,
                &self.home,
                id,
                &["backtest", "--alpha", alpha],
                false,
            )
            .0
        }

        fn run_in(
            &self,
            worker: &Worker,
            home: &Path,
            id: &str,
            argv: &[&str],
            stream: bool,
        ) -> (Value, Vec<Value>) {
            let argv: Vec<String> = argv.iter().map(|word| (*word).to_owned()).collect();
            let request = Request {
                id,
                argv: &argv,
                stdin: None,
                stream,
            };
            let mut events = Vec::new();
            let outcome = worker
                .call(
                    &self.cli,
                    home,
                    &request,
                    &mut |event| events.push(event),
                    &self.calls,
                    &self.closing,
                )
                .unwrap_or(Outcome::Unavailable);
            match outcome {
                Outcome::Answer(envelope) => (envelope, events),
                Outcome::Unavailable => (Value::Null, events),
            }
        }

        fn requests(&self) -> Vec<Value> {
            let text = std::fs::read_to_string(self.home.join("requests.log")).unwrap_or_default();
            text.lines()
                .filter_map(|line| serde_json::from_str(line).ok())
                .collect()
        }

        fn starts(&self) -> usize {
            std::fs::read_to_string(self.home.join("starts.log"))
                .map(|text| text.lines().count())
                .unwrap_or(0)
        }
    }

    impl Drop for Fake {
        fn drop(&mut self) {
            let _ = std::fs::remove_dir_all(&self.dir);
        }
    }

    fn pid_of(envelope: &Value) -> u64 {
        envelope["data"]["pid"].as_u64().unwrap_or_default()
    }

    #[test]
    fn worker_two_calls_answered_out_of_order_reach_their_callers() {
        let fake = Fake::new("order");
        let worker = Worker::default();
        let (done, finished) = mpsc::channel();
        thread::scope(|scope| {
            for (id, alpha) in [("c_slow", "slow"), ("c_fast", "fast")] {
                let (fake, worker, done) = (&fake, &worker, done.clone());
                scope.spawn(move || {
                    let envelope = fake.run(worker, id, alpha);
                    let _ = done.send((id, envelope));
                });
                // The slow call is on the wire before the fast one.
                thread::sleep(Duration::from_millis(100));
            }
        });
        let order: Vec<(&str, Value)> = finished.try_iter().collect();
        assert_eq!(order.len(), 2);
        assert_eq!(order[0].0, "c_fast", "the fast call answers first");
        assert_eq!(order[1].0, "c_slow");
        assert_eq!(order[0].1["data"]["alpha"], "fast");
        assert_eq!(order[1].1["data"]["alpha"], "slow");
        assert_eq!(
            pid_of(&order[0].1),
            pid_of(&order[1].1),
            "one worker serves both"
        );
        assert_eq!(fake.starts(), 1);
    }

    #[test]
    fn worker_a_streamed_calls_events_come_in_order_and_its_result_last() {
        let fake = Fake::new("stream");
        let worker = Worker::default();
        let (envelope, events) = fake.run_in(
            &worker,
            &fake.home,
            "c_s",
            &["backtest", "--alpha", "fast"],
            true,
        );
        let names: Vec<&str> = events
            .iter()
            .filter_map(|event| event["event"].as_str())
            .collect();
        assert_eq!(
            names,
            ["start", "progress", "progress", "progress", "result"]
        );
        let steps: Vec<u64> = events
            .iter()
            .filter_map(|event| event["step"].as_u64())
            .collect();
        assert_eq!(steps, [1, 2, 3]);
        assert_eq!(envelope["ok"], true);
        assert!(
            envelope.get("event").is_none(),
            "the envelope is the result without `event`"
        );
        assert_eq!(envelope["data"]["alpha"], "fast");
    }

    #[test]
    fn worker_a_cancel_sends_its_line_and_ends_that_call_only() {
        let fake = Fake::new("cancel");
        let worker = Worker::default();
        // The worker is up before the calls start.
        assert_eq!(fake.run(&worker, "c_up", "fast")["ok"], true);
        thread::scope(|scope| {
            let hung = scope.spawn(|| fake.run(&worker, "c_hang", "hang"));
            let slow = scope.spawn(|| fake.run(&worker, "c_slow", "slow"));
            let mut waited = 0;
            while !worker.cancel("c_hang") {
                thread::sleep(Duration::from_millis(20));
                waited += 1;
                assert!(waited < 500, "the hung call was never registered");
            }
            let hung = hung.join().unwrap_or_default();
            assert_eq!(hung["error"]["code"], "CANCELLED");
            let slow = slow.join().unwrap_or_default();
            assert_eq!(slow["ok"], true, "the other call is not cancelled");
        });
        let cancels: Vec<Value> = fake
            .requests()
            .into_iter()
            .filter(|line| line.get("cancel").is_some())
            .collect();
        assert_eq!(cancels, [json!({ "cancel": "c_hang" })]);
        assert!(
            !worker.cancel("c_gone"),
            "a call that is gone is not the worker's"
        );
    }

    #[test]
    fn worker_exit_ends_the_calls_in_flight_and_the_next_call_starts_a_new_worker() {
        let fake = Fake::new("restart");
        let worker = Worker::default();
        let first = fake.run(&worker, "c_1", "fast");
        assert_eq!(first["ok"], true);
        thread::scope(|scope| {
            let hung = scope.spawn(|| fake.run(&worker, "c_hang", "hang"));
            while !worker.cancel_is_known("c_hang") {
                thread::sleep(Duration::from_millis(20));
            }
            let died = fake.run(&worker, "c_die", "die");
            assert_eq!(died["error"]["code"], "INTERNAL");
            assert_eq!(died["error"]["message"], STOPPED);
            let hung = hung.join().unwrap_or_default();
            assert_eq!(hung["ok"], false);
            assert_eq!(hung["error"]["code"], "INTERNAL");
            assert_eq!(hung["error"]["message"], STOPPED);
        });
        let again = fake.run(&worker, "c_2", "fast");
        assert_eq!(again["ok"], true);
        assert_ne!(
            pid_of(&first),
            pid_of(&again),
            "the next call runs on a new worker"
        );
        assert_eq!(fake.starts(), 2);
        // Its record in the app's table is gone with the old worker, and there is one new.
        let keys: Vec<String> = locked(&fake.calls).keys().cloned().collect();
        assert_eq!(keys, [format!("worker:{}", pid_of(&again))]);
    }

    #[test]
    fn worker_that_cannot_start_leaves_the_call_to_one_spawn_per_command() {
        let fake = Fake::new("refused");
        std::fs::write(fake.home.join("refuse-worker"), "").unwrap_or_default();
        let worker = Worker::new(START_TIMEOUT, Duration::from_secs(300));
        let (envelope, _) = fake.run_in(
            &worker,
            &fake.home,
            "c_1",
            &["backtest", "--alpha", "fast"],
            false,
        );
        assert!(envelope.is_null(), "no worker answered: the caller spawns");
        assert_eq!(fake.starts(), 1);
        // Not tried again while the cool-down lasts.
        fake.run_in(
            &worker,
            &fake.home,
            "c_2",
            &["backtest", "--alpha", "fast"],
            false,
        );
        assert_eq!(fake.starts(), 1);
        assert!(
            locked(&fake.calls).is_empty(),
            "a worker that is gone leaves no record"
        );
    }

    #[test]
    fn worker_that_cannot_start_is_tried_again_after_the_cooldown() {
        let fake = Fake::new("retry");
        std::fs::write(fake.home.join("refuse-worker"), "").unwrap_or_default();
        let worker = Worker::new(START_TIMEOUT, Duration::ZERO);
        fake.run(&worker, "c_1", "fast");
        std::fs::remove_file(fake.home.join("refuse-worker")).unwrap_or_default();
        let envelope = fake.run(&worker, "c_2", "fast");
        assert_eq!(envelope["data"]["via"], "worker");
        assert_eq!(fake.starts(), 2);
    }

    #[test]
    fn worker_that_never_answers_counts_as_not_started() {
        let fake = Fake::new("silent");
        std::fs::write(fake.home.join("silent-worker"), "").unwrap_or_default();
        let worker = Worker::new(Duration::from_millis(400), Duration::from_secs(300));
        let (envelope, _) = fake.run_in(
            &worker,
            &fake.home,
            "c_1",
            &["backtest", "--alpha", "fast"],
            false,
        );
        assert!(envelope.is_null());
        assert_eq!(fake.starts(), 1);
    }

    #[test]
    fn worker_never_gets_an_argv_the_allow_list_refuses() {
        let fake = Fake::new("allow");
        let worker = Worker::default();
        assert_eq!(fake.run(&worker, "c_ok", "fast")["ok"], true);
        let before = fake.requests().len();
        for argv in [
            vec!["serve"],
            vec!["rm", "-rf", "/"],
            vec!["backtest", "--home", "/etc"],
            vec!["backtest", "--json"],
            vec![],
        ] {
            let request_argv: Vec<String> = argv.iter().map(|word| (*word).to_owned()).collect();
            let request = Request {
                id: "c_bad",
                argv: &request_argv,
                stdin: None,
                stream: false,
            };
            let result = worker.call(
                &fake.cli,
                &fake.home,
                &request,
                &mut |_| {},
                &fake.calls,
                &fake.closing,
            );
            assert!(result.is_err(), "{argv:?} must be refused");
        }
        assert_eq!(fake.requests().len(), before, "no refused argv was sent");
        assert!(fake
            .requests()
            .iter()
            .all(|line| line["argv"] != json!(["serve"])));
    }

    #[test]
    fn worker_a_new_vth_or_data_directory_starts_a_new_worker() {
        let fake = Fake::new("config");
        let worker = Worker::default();
        let first = fake.run(&worker, "c_1", "fast");
        let other = fake.dir.join("home2");
        std::fs::create_dir_all(&other).unwrap_or_default();
        let (second, _) = fake.run_in(
            &worker,
            &other,
            "c_2",
            &["backtest", "--alpha", "fast"],
            false,
        );
        assert_eq!(second["ok"], true);
        assert_ne!(pid_of(&first), pid_of(&second));
        let (third, _) = fake.run_in(
            &worker,
            &other,
            "c_3",
            &["backtest", "--alpha", "fast"],
            false,
        );
        assert_eq!(
            pid_of(&second),
            pid_of(&third),
            "the same settings keep the worker"
        );
    }

    #[test]
    fn worker_shutdown_ends_its_input_and_the_worker_exits() {
        let fake = Fake::new("shutdown");
        let worker = Worker::default();
        let envelope = fake.run(&worker, "c_1", "fast");
        let pid = pid_of(&envelope);
        worker.shutdown();
        let mut waited = 0;
        while locked(&fake.calls)
            .values()
            .any(|running| u64::from(running.pid) == pid)
        {
            thread::sleep(Duration::from_millis(20));
            waited += 1;
            assert!(
                waited < 500,
                "the worker did not exit at the end of its input"
            );
        }
    }

    #[test]
    fn worker_the_apps_exit_cleanup_ends_the_worker() {
        let fake = Fake::new("table");
        let worker = Worker::default();
        let envelope = fake.run(&worker, "c_1", "fast");
        let pid = pid_of(&envelope);
        // The updater and the exit end what is in the table: the worker is there.
        let entry = locked(&fake.calls).get(&format!("worker:{pid}")).cloned();
        assert_eq!(entry.map(|running| u64::from(running.pid)), Some(pid));
        crate::updater::cleanup_active_calls(&fake.calls, &fake.closing);
        let mut waited = 0;
        while worker.process_alive() {
            thread::sleep(Duration::from_millis(20));
            waited += 1;
            assert!(waited < 500, "the worker survived the cleanup");
        }
    }

    impl Worker {
        fn cancel_is_known(&self, id: &str) -> bool {
            let state = locked(&self.state);
            state
                .current
                .iter()
                .any(|live| locked(&live.process.table).calls.contains_key(id))
        }

        fn process_alive(&self) -> bool {
            let state = locked(&self.state);
            state.current.iter().any(|live| live.process.alive())
        }
    }

    /// The real `vth worker --stdio` of the repository's environment (set `VT_REAL_WORKER=1`).
    #[test]
    fn worker_real_version_then_two_backtests_served_by_the_data_cache() {
        if std::env::var_os("VT_REAL_WORKER").is_none() {
            eprintln!(
                "skipped: set VT_REAL_WORKER=1 to run it against a real `vth worker --stdio`"
            );
            return;
        }
        let config = crate::config::AppConfig::default();
        let cli = crate::config::find_cli(&config).unwrap_or_default();
        assert!(
            cli.is_file(),
            "no vth found: activate the repository's environment"
        );
        let dir = std::env::temp_dir().join(format!("vt-worker-real-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(&dir).unwrap_or_default();
        let (calls, closing): (Calls, Closing) = (Arc::default(), Arc::new(AtomicBool::new(false)));
        let worker = Worker::default();
        let call = |id: &str, argv: &[&str]| -> Value {
            let argv: Vec<String> = argv.iter().map(|word| (*word).to_owned()).collect();
            let request = Request {
                id,
                argv: &argv,
                stdin: None,
                stream: false,
            };
            match worker.call(&cli, &dir, &request, &mut |_| {}, &calls, &closing) {
                Ok(Outcome::Answer(envelope)) => envelope,
                other => panic!("no answer for {id}: {other:?}"),
            }
        };
        let version = call("c_1", &["version"]);
        assert_eq!(version["ok"], true, "{version}");
        let sample = call("c_2", &["data", "sample", "--bars", "1200"]);
        assert_eq!(sample["ok"], true, "{sample}");
        let alphas = dir.join("alphas");
        std::fs::create_dir_all(&alphas).unwrap_or_default();
        let source =
            Path::new(env!("CARGO_MANIFEST_DIR")).join("../../../alphas/sample_momentum.py");
        std::fs::copy(source, alphas.join("sample_momentum.py")).unwrap_or_default();
        let backtest = ["backtest", "-a", "sample_momentum", "-d", "sample_panel"];
        let first = call("c_3", &backtest);
        assert_eq!(first["ok"], true, "{first}");
        let mine = |status: &Value| -> Value {
            let processes = status["data"]["processes"]
                .as_array()
                .cloned()
                .unwrap_or_default();
            processes
                .into_iter()
                .find(|process| process["answering"] == true)
                .unwrap_or_default()
        };
        let before = mine(&call("c_4", &["data", "cache", "status"]));
        assert_eq!(before["kind"], "worker", "{before}");
        assert_eq!(before["hits"], 0, "{before}");
        let second = call("c_5", &backtest);
        assert_eq!(second["ok"], true, "{second}");
        let after = mine(&call("c_6", &["data", "cache", "status"]));
        assert!(
            after["hits"].as_u64().unwrap_or(0) >= 1,
            "the second backtest hit the cache: {after}"
        );
        assert_eq!(after["misses"], before["misses"], "{after}");
        assert_eq!(first["data"]["metrics"], second["data"]["metrics"]);
        assert_eq!(after["pid"], before["pid"], "one worker served every call");
        worker.shutdown();
        let _ = std::fs::remove_dir_all(dir);
    }
}
