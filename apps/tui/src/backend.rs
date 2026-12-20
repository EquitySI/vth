//! How the UI talks to the core: it runs `vth` commands and reads their JSON. Nothing else.
//! A trait sits in between so the screens can be tested with a fake.

use std::ffi::OsStr;
use std::io::{BufRead, BufReader, Read, Write};
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{Arc, Mutex};

use serde_json::{Map, Value};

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
    /// Runs `vth <argv> --json` and returns the `data` of the envelope, or the error message.
    fn run(&self, argv: &[String]) -> Result<Value, String> {
        self.run_with_input(argv, None)
    }

    /// Runs `vth <argv> --json` with `input` written to the child's stdin, then closed. The
    /// input never appears in the argv: this is the only path for a secret step.
    fn run_with_input(&self, argv: &[String], input: Option<&str>) -> Result<Value, String>;

    /// Runs `vth <argv> --ndjson`, sends every event to `on_event` and returns the final data.
    /// `pid` receives the process id so a caller can cancel.
    fn stream(
        &self,
        argv: &[String],
        pid: &Pid,
        on_event: &mut dyn FnMut(Value),
    ) -> Result<Value, String>;
}

/// The real backend: the command line program `vth`.
pub struct CliBackend {
    pub cli: PathBuf,
    pub home: Option<PathBuf>,
}

/// The names searched on `PATH`, in order (with `.exe` on Windows): `vth`, then its old name.
const CLI_NAMES: [&str; 2] = ["vth", "pbt"]; // legacy name until 0.3.0

/// The command line when no flag or variable names one: the first name of `CLI_NAMES` found in a
/// directory of `path`, the value of `PATH`, else `vth`. A name earlier in the list wins wherever it
/// is on `PATH`. An empty entry is skipped, so the current directory is never searched.
pub fn default_cli(path: Option<&OsStr>) -> PathBuf {
    let dirs: Vec<PathBuf> = path
        .map(std::env::split_paths)
        .into_iter()
        .flatten()
        .filter(|dir| !dir.as_os_str().is_empty())
        .collect();
    CLI_NAMES
        .iter()
        .flat_map(|name| {
            let file = format!("{name}{}", std::env::consts::EXE_SUFFIX);
            dirs.iter().map(move |dir| dir.join(&file))
        })
        .find(|candidate| is_program(candidate))
        .unwrap_or_else(|| PathBuf::from("vth"))
}

#[cfg(unix)]
fn is_program(path: &Path) -> bool {
    use std::os::unix::fs::PermissionsExt;
    std::fs::metadata(path)
        .is_ok_and(|meta| meta.is_file() && meta.permissions().mode() & 0o111 != 0)
}

#[cfg(not(unix))]
fn is_program(path: &Path) -> bool {
    path.is_file()
}

impl CliBackend {
    fn command(
        &self,
        argv: &[String],
        mode: &str,
        cancel_file: Option<&PathBuf>,
        input: Option<&str>,
    ) -> Command {
        let mut cmd = Command::new(&self.cli);
        cmd.args(argv);
        if let Some(home) = &self.home {
            cmd.arg("--home").arg(home);
        }
        if let Some(file) = cancel_file {
            cmd.env("VT_CANCEL_FILE", file);
        }
        cmd.arg(mode).stdout(Stdio::piped()).stderr(Stdio::piped());
        if input.is_some() {
            cmd.stdin(Stdio::piped());
        } else {
            cmd.stdin(Stdio::null());
        }
        cmd
    }
}

fn data_of(envelope: &Value) -> Result<Value, String> {
    if envelope.get("ok").and_then(Value::as_bool) == Some(true) {
        return Ok(envelope.get("data").cloned().unwrap_or(Value::Null));
    }
    Err(error_text(envelope))
}

/// The one-line error a screen shows: `code: message`, then the `Fix:` line. The CLI keeps the
/// fix in `error.details.fix`; for a connector code without one, the documented default applies.
pub fn error_text(envelope: &Value) -> String {
    let message = envelope
        .pointer("/error/message")
        .and_then(Value::as_str)
        .unwrap_or("the command failed");
    let code = envelope
        .pointer("/error/code")
        .and_then(Value::as_str)
        .unwrap_or("ERROR");
    let fix = envelope
        .pointer("/error/details/fix")
        .and_then(Value::as_str)
        .or_else(|| envelope.pointer("/error/fix").and_then(Value::as_str))
        .filter(|fix| !fix.trim().is_empty())
        .map(str::to_owned)
        .or_else(|| default_fix(code).map(str::to_owned));
    match fix {
        Some(fix) => format!("{code}: {message}\nFix: {fix}"),
        None => format!("{code}: {message}"),
    }
}

/// `Fix:` text when the CLI sent no `details.fix`: the connector codes of Spec 33 and the
/// defaults of docs/cli/01_conventions.md section 5.
fn default_fix(code: &str) -> Option<&'static str> {
    Some(match code {
        "CONNECTOR_NOT_FOUND" => {
            "install a connector package or set VT_CONNECTORS=module:Class, then retry."
        }
        "CONNECTOR_CONFIG" => {
            "check the account and the fields named above; run 'vth connectors doctor <connector>:<account>'."
        }
        "CONNECTOR_AUTH_REQUIRED" => {
            "complete the auth step with 'a', or run 'vth connectors auth <connector>:<account> --fields-file -'."
        }
        "CONNECTOR_AUTH_FAILED" => "check the credentials, then complete the auth step again.",
        "CONNECTOR_CHALLENGE_EXPIRED" => "start the authentication step again with 'a'.",
        "CONNECTOR_HALTED" => "resume the account with 'h', or 'vth connectors resume <connector>:<account>'.",
        "ORDER_CONSTRAINT" => {
            "adjust the order to the instrument constraints; see 'vth connectors instruments'."
        }
        "ORDER_DUPLICATE" => "send the order with a new client_order_id.",
        "ORDER_REJECTED" => "read the venue's message, then check the account with 'd'.",
        "CONNECTOR_RATE_LIMITED" => "wait details.retry_after seconds, then retry.",
        "VENUE_UNAVAILABLE" => {
            "retry later; run 'vth connectors doctor <connector>:<account>' if it keeps failing."
        }
        "ORDER_UNKNOWN" => {
            "reconcile with 'vth connectors orders' and 'vth connectors fills' before sending again."
        }
        "INTERNAL" => "this is a bug; re-run with VT_DEBUG=1 and report the traceback.",
        _ => return None,
    })
}

impl Backend for CliBackend {
    fn run_with_input(&self, argv: &[String], input: Option<&str>) -> Result<Value, String> {
        let mut child = self
            .command(argv, "--json", None, input)
            .spawn()
            .map_err(|e| format!("cannot start {}: {e}", self.cli.display()))?;
        if let Some(input) = input {
            if let Some(mut pipe) = child.stdin.take() {
                if let Err(error) = pipe.write_all(input.as_bytes()) {
                    let _ = child.wait();
                    return Err(format!(
                        "cannot send input to {}: {error}",
                        self.cli.display()
                    ));
                }
            }
        }
        let output = child
            .wait_with_output()
            .map_err(|e| format!("cannot read {}: {e}", self.cli.display()))?;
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
            .command(argv, "--ndjson", Some(&cancel_file), None)
            .spawn()
            .map_err(|e| format!("cannot start {}: {e}", self.cli.display()))?;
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

// -- connector documents ---------------------------------------------------------------------------
//
// The commands return nested documents (`accounts`, `open_orders`, `fills`, `checks`) whose money
// is a decimal string and whose absent mark is null. The screen shows typed rows, so the mapping
// lives here, next to the command runner, and a test covers it.

fn text(value: &Value, key: &str) -> String {
    value
        .get(key)
        .and_then(Value::as_str)
        .unwrap_or_default()
        .to_owned()
}

fn shown(value: Option<&Value>) -> String {
    match value.and_then(Value::as_str) {
        Some(text) if !text.is_empty() => text.to_owned(),
        _ => "-".to_owned(),
    }
}

fn flag(value: &Value, key: &str) -> bool {
    value.get(key).and_then(Value::as_bool).unwrap_or(false)
}

fn records<'a>(value: &'a Value, key: &str) -> &'a [Value] {
    value
        .get(key)
        .and_then(Value::as_array)
        .map(Vec::as_slice)
        .unwrap_or(&[])
}

#[derive(Clone, Debug, Default)]
pub struct AccountRow {
    pub key: String,
    pub connector: String,
    pub environment: String,
    pub status: String,
    pub cap: String,
    pub live_enabled: bool,
    pub halted: bool,
    pub pending_step: Option<String>,
    pub pending_expires_at: Option<String>,
    pub session_present: bool,
    pub session_expires_at: Option<String>,
    pub stored_fields: Vec<String>,
}

impl AccountRow {
    fn from_view(view: &Value) -> AccountRow {
        let key = text(view, "key");
        let connector = match text(view, "connector") {
            id if id.is_empty() => key.split(':').next().unwrap_or_default().to_owned(),
            id => id,
        };
        let pending = view.get("pending").filter(|value| value.is_object());
        let pending_step = pending
            .and_then(|value| value.get("step_id"))
            .and_then(Value::as_str)
            .filter(|step| !step.is_empty())
            .map(str::to_owned);
        let authenticated = view
            .get("authenticated_at")
            .and_then(Value::as_str)
            .is_some();
        let status = match &pending_step {
            Some(step) => format!("pending {step}"),
            None if authenticated => "authenticated".to_owned(),
            None => "not authenticated".to_owned(),
        };
        let stored_fields = records(view, "fields")
            .iter()
            .filter(|field| flag(field, "present"))
            .map(|field| text(field, "name"))
            .collect();
        AccountRow {
            key,
            connector,
            environment: text(view, "environment"),
            status,
            cap: shown(view.get("max_order_value")),
            live_enabled: flag(view, "live_enabled"),
            halted: flag(view, "halted"),
            pending_step,
            pending_expires_at: pending
                .and_then(|value| value.get("expires_at"))
                .and_then(Value::as_str)
                .map(str::to_owned),
            session_present: view
                .pointer("/session/present")
                .and_then(Value::as_bool)
                .unwrap_or(false),
            session_expires_at: view
                .pointer("/session/expires_at")
                .and_then(Value::as_str)
                .map(str::to_owned),
            stored_fields,
        }
    }
}

#[derive(Clone, Debug, Default)]
pub struct PositionRow {
    pub symbol: String,
    pub qty: String,
    pub avg_price: String,
    pub market_price: String,
    pub market_value: String,
}

#[derive(Clone, Debug, Default)]
pub struct SnapshotRow {
    pub key: String,
    pub account_id: String,
    pub environment: String,
    pub currency: String,
    pub cash: String,
    pub equity: String,
    pub buying_power: String,
    pub at: String,
    pub positions: Vec<PositionRow>,
}

#[derive(Clone, Debug, Default)]
pub struct OrderRow {
    pub client_order_id: String,
    pub symbol: String,
    pub side: String,
    pub order_type: String,
    pub qty: String,
    pub filled_qty: String,
    pub status: String,
}

#[derive(Clone, Debug, Default)]
pub struct FillRow {
    pub at: String,
    pub client_order_id: String,
    pub symbol: String,
    pub side: String,
    pub qty: String,
    pub price: String,
    pub fee: String,
    pub fee_currency: String,
}

#[derive(Clone, Debug, Default)]
pub struct CheckRow {
    pub name: String,
    pub ok: bool,
    pub detail: String,
    pub fix: String,
}

#[derive(Clone, Debug, Default)]
pub struct AuthField {
    pub name: String,
    pub label: String,
    pub kind: String,
    pub help: String,
    pub placeholder: String,
    pub default: String,
    pub required: bool,
    pub secret: bool,
    pub options: Vec<String>,
    pub pattern: Option<String>,
}

/// The accounts of `vt.connectors.accounts.v1`, sorted by the CLI.
pub fn accounts_of(data: &Value) -> Vec<AccountRow> {
    records(data, "accounts")
        .iter()
        .map(AccountRow::from_view)
        .collect()
}

/// The descriptors of `vt.connectors.list.v1`.
pub fn descriptors_of(data: &Value) -> Vec<Value> {
    records(data, "connectors").to_vec()
}

/// `vt.connectors.account.v1`: the money strings stay strings, a null mark stays `-`.
pub fn snapshot_of(data: &Value) -> SnapshotRow {
    let key = text(data, "key");
    SnapshotRow {
        key: key.clone(),
        account_id: match text(data, "account_id") {
            id if id.is_empty() => key,
            id => id,
        },
        environment: text(data, "environment"),
        currency: text(data, "currency"),
        cash: shown(data.get("cash")),
        equity: shown(data.get("equity")),
        buying_power: shown(data.get("buying_power")),
        at: text(data, "at"),
        positions: records(data, "positions")
            .iter()
            .map(|row| PositionRow {
                symbol: text(row, "symbol"),
                qty: shown(row.get("qty")),
                avg_price: shown(row.get("avg_price")),
                market_price: shown(row.get("market_price")),
                market_value: shown(row.get("market_value")),
            })
            .collect(),
    }
}

/// `vt.connectors.orders.v1`: the open orders at the venue.
pub fn orders_of(data: &Value) -> Vec<OrderRow> {
    records(data, "open_orders")
        .iter()
        .map(|row| OrderRow {
            client_order_id: text(row, "client_order_id"),
            symbol: text(row, "symbol"),
            side: text(row, "side"),
            order_type: text(row, "type"),
            qty: shown(row.get("qty")),
            filled_qty: shown(row.get("filled_qty")),
            status: text(row, "status"),
        })
        .collect()
}

/// `vt.connectors.fills.v1`: one page of fills, newest first for the small screen.
pub fn fills_of(data: &Value) -> Vec<FillRow> {
    let mut rows: Vec<FillRow> = records(data, "fills")
        .iter()
        .map(|row| FillRow {
            at: text(row, "at"),
            client_order_id: text(row, "client_order_id"),
            symbol: text(row, "symbol"),
            side: text(row, "side"),
            qty: shown(row.get("qty")),
            price: shown(row.get("price")),
            fee: shown(row.get("fee")),
            fee_currency: text(row, "fee_currency"),
        })
        .collect();
    rows.sort_by(|left, right| right.at.cmp(&left.at));
    rows
}

/// The `cursor` of a fills page, when the venue returned one.
pub fn cursor_of(data: &Value) -> Option<String> {
    data.get("cursor")
        .and_then(Value::as_str)
        .filter(|cursor| !cursor.is_empty())
        .map(str::to_owned)
}

/// `vt.connectors.doctor.v1` checks.
pub fn checks_of(data: &Value) -> Vec<CheckRow> {
    records(data, "checks")
        .iter()
        .map(|row| CheckRow {
            name: text(row, "name"),
            ok: flag(row, "ok"),
            detail: text(row, "detail"),
            fix: text(row, "fix"),
        })
        .collect()
}

pub fn step_id(step: &Value) -> String {
    text(step, "id")
}

pub fn step_title(step: &Value) -> String {
    text(step, "title")
}

pub fn step_description(step: &Value) -> String {
    text(step, "description")
}

pub fn step_hint(step: &Value) -> String {
    text(step, "hint")
}

pub fn step_expires_at(step: &Value) -> Option<String> {
    step.get("expires_at")
        .and_then(Value::as_str)
        .map(str::to_owned)
}

/// The fields of an `AuthStep`, in declaration order.
pub fn step_fields(step: &Value) -> Vec<AuthField> {
    records(step, "fields")
        .iter()
        .map(|field| AuthField {
            name: text(field, "name"),
            label: match text(field, "label") {
                label if label.is_empty() => text(field, "name"),
                label => label,
            },
            kind: text(field, "kind"),
            help: text(field, "help"),
            placeholder: text(field, "placeholder"),
            default: text(field, "default"),
            required: field
                .get("required")
                .and_then(Value::as_bool)
                .unwrap_or(true),
            secret: flag(field, "secret"),
            options: records(field, "options")
                .iter()
                .filter_map(Value::as_str)
                .map(str::to_owned)
                .collect(),
            pattern: field
                .get("pattern")
                .and_then(Value::as_str)
                .filter(|pattern| !pattern.is_empty())
                .map(str::to_owned),
        })
        .collect()
}

/// The step descriptor of `connector` named by `pending`, else the first credentials step.
pub fn find_step<'a>(
    descriptors: &'a [Value],
    connector: &str,
    pending: Option<&str>,
) -> Option<&'a Value> {
    let descriptor = descriptors
        .iter()
        .find(|descriptor| text(descriptor, "id") == connector)?;
    let steps = records(descriptor, "auth_steps");
    match pending {
        Some(id) => steps.iter().find(|step| step_id(step) == id),
        None => steps.first(),
    }
}

pub fn auth_authenticated(data: &Value) -> bool {
    data.get("authenticated")
        .and_then(Value::as_bool)
        .unwrap_or(false)
}

pub fn next_step(data: &Value) -> Option<&Value> {
    data.get("step").filter(|step| step.is_object())
}

/// The JSON object `--fields-file -` expects: only the fields the caller filled in. An empty
/// object is valid when the stored fields or the environment already satisfy the step.
pub fn fields_json(fields: &[(String, String)]) -> String {
    let mut body = Map::new();
    for (name, value) in fields {
        body.insert(name.clone(), Value::String(value.clone()));
    }
    Value::Object(body).to_string()
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn internal_fix_names_the_debug_variable() {
        assert_eq!(
            default_fix("INTERNAL"),
            Some("this is a bug; re-run with VT_DEBUG=1 and report the traceback.")
        );
    }

    #[test]
    fn maps_connector_documents_to_rows() {
        let accounts = json!({
            "accounts": [{
                "key": "fake-otp:main",
                "connector": "fake-otp",
                "environment": "SANDBOX",
                "authenticated_at": null,
                "pending": {
                    "step_id": "verify",
                    "started_at": "2026-11-24T10:00:00Z",
                    "expires_at": "2026-11-24T10:05:00Z"
                },
                "live_enabled": true,
                "max_order_value": "250.00",
                "halted": false,
                "session": {"present": false, "expires_at": null},
                "fields": [
                    {"name": "api_key", "present": true, "secret": true},
                    {"name": "api_secret", "present": false, "secret": true}
                ]
            }]
        });
        let rows = accounts_of(&accounts);
        assert_eq!(rows.len(), 1);
        let row = &rows[0];
        assert_eq!(row.key, "fake-otp:main");
        assert_eq!(row.connector, "fake-otp");
        assert_eq!(row.environment, "SANDBOX");
        assert_eq!(row.status, "pending verify");
        assert_eq!(row.pending_step.as_deref(), Some("verify"));
        assert_eq!(
            row.pending_expires_at.as_deref(),
            Some("2026-11-24T10:05:00Z")
        );
        assert_eq!(row.cap, "250.00");
        assert!(row.live_enabled);
        assert!(!row.halted);
        assert_eq!(row.stored_fields, vec!["api_key"]);

        let snapshot = snapshot_of(&json!({
            "key": "fake:main",
            "account_id": "main",
            "environment": "LIVE",
            "currency": "USDT",
            "cash": "1000.50",
            "equity": "1100.00",
            "buying_power": "900.25",
            "at": "2026-11-24T10:00:00Z",
            "positions": [
                {
                    "symbol": "BTCUSDT",
                    "qty": "0.01",
                    "avg_price": "30000.00",
                    "market_price": null,
                    "market_value": null
                }
            ]
        }));
        assert_eq!(snapshot.key, "fake:main");
        assert_eq!(snapshot.cash, "1000.50");
        assert_eq!(snapshot.buying_power, "900.25");
        assert_eq!(snapshot.positions[0].qty, "0.01");
        assert_eq!(snapshot.positions[0].market_price, "-");
        assert_eq!(snapshot.positions[0].market_value, "-");

        let orders = orders_of(&json!({
            "key": "fake:main",
            "open_orders": [{
                "client_order_id": "c1",
                "venue_order_id": null,
                "symbol": "BTCUSDT",
                "side": "BUY",
                "type": "LIMIT",
                "qty": "0.01",
                "filled_qty": "0",
                "avg_fill_price": null,
                "limit_price": "30000.00",
                "status": "NEW",
                "updated_at": "2026-11-24T10:00:00Z",
                "reject_reason": null
            }]
        }));
        assert_eq!(orders[0].client_order_id, "c1");
        assert_eq!(orders[0].order_type, "LIMIT");
        assert_eq!(orders[0].status, "NEW");

        let fills = fills_of(&json!({
            "key": "fake:main",
            "fills": [{
                "fill_id": "f1",
                "client_order_id": "c1",
                "symbol": "BTCUSDT",
                "side": "BUY",
                "qty": "0.01",
                "price": "30000.00",
                "fee": "0.10",
                "fee_currency": "USDT",
                "at": "2026-11-24T10:00:01Z"
            }],
            "cursor": "next"
        }));
        assert_eq!(fills[0].symbol, "BTCUSDT");
        assert_eq!(fills[0].fee, "0.10");

        let doctor = json!({
            "key": "fake:main",
            "ok": false,
            "checks": [{
                "name": "live_guard",
                "ok": false,
                "detail": "max_order_value is missing",
                "fix": "vth connectors enable fake:main --max-order-value 1000"
            }]
        });
        assert_eq!(checks_of(&doctor)[0].name, "live_guard");
        assert!(checks_of(&doctor)[0].fix.contains("--max-order-value"));

        let descriptors = descriptors_of(&json!({
            "connectors": [{
                "id": "fake-otp",
                "auth_steps": [
                    {"id": "credentials", "kind": "credentials", "fields": []},
                    {"id": "verify", "kind": "challenge", "expires_at": "2026-11-24T10:05:00Z", "fields": [
                        {"name": "otp", "label": "One-time code", "kind": "otp", "secret": true, "required": true},
                        {"name": "method", "label": "Method", "kind": "select", "required": true,
                         "options": ["email", "sms"]}
                    ]}
                ]
            }]
        }));
        let step = find_step(&descriptors, "fake-otp", Some("verify")).expect("the pending step");
        assert_eq!(step_id(step), "verify");
        assert_eq!(
            step_expires_at(step).as_deref(),
            Some("2026-11-24T10:05:00Z")
        );
        let fields = step_fields(step);
        assert_eq!(fields[0].name, "otp");
        assert!(fields[0].secret);
        assert_eq!(fields[1].options, vec!["email", "sms"]);
    }

    #[test]
    fn an_error_envelope_keeps_code_message_and_fix() {
        let envelope = json!({
            "ok": false,
            "schema": "vt.error.v1",
            "error": {
                "code": "CONNECTOR_CONFIG",
                "message": "auth step 'verify' needs the field(s) otp.",
                "details": {"missing": ["otp"]}
            }
        });
        let shown = error_text(&envelope);
        assert!(shown.starts_with("CONNECTOR_CONFIG: "), "{shown}");
        assert!(shown.contains("needs the field(s) otp"), "{shown}");
        assert!(shown.contains("\nFix: "), "{shown}");
        assert!(shown.contains("vth connectors doctor"), "{shown}");

        let explicit = json!({
            "ok": false,
            "error": {
                "code": "CONNECTOR_HALTED",
                "message": "the account is halted.",
                "details": {"fix": "resume it first."}
            }
        });
        assert!(error_text(&explicit).ends_with("Fix: resume it first."));
    }

    fn temp_dir(tag: &str) -> PathBuf {
        let dir = std::env::temp_dir().join(format!(
            "vt-tui-{tag}-{}-{}",
            std::process::id(),
            COUNTER.fetch_add(1, Ordering::Relaxed)
        ));
        std::fs::create_dir_all(&dir).expect("temp dir");
        dir
    }

    /// Writes an executable program `name` (with `.exe` on Windows) into `dir`.
    fn program(dir: &Path, name: &str, body: &str) -> PathBuf {
        let path = dir.join(format!("{name}{}", std::env::consts::EXE_SUFFIX));
        std::fs::write(&path, body).expect("program");
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            std::fs::set_permissions(&path, std::fs::Permissions::from_mode(0o700))
                .expect("executable program");
        }
        path
    }

    #[test]
    fn the_path_search_prefers_vth_and_falls_back_to_the_old_name() {
        let first = temp_dir("path-first");
        let second = temp_dir("path-second");
        let legacy = program(&first, "pbt", ""); // legacy name until 0.3.0
        let vth = program(&second, "vth", "");
        let path = std::env::join_paths([&first, &second]).expect("a PATH value");

        assert_eq!(
            default_cli(Some(&path)),
            vth,
            "vth wins wherever it is on PATH"
        );

        std::fs::remove_file(&vth).expect("remove vth");
        assert_eq!(
            default_cli(Some(&path)),
            legacy,
            "the old name is the fallback"
        );

        std::fs::remove_file(&legacy).expect("remove the fallback");
        assert_eq!(default_cli(Some(&path)), PathBuf::from("vth"));
        assert_eq!(default_cli(None), PathBuf::from("vth"));
        let _ = std::fs::remove_dir_all(&first);
        let _ = std::fs::remove_dir_all(&second);
    }

    #[test]
    fn the_path_search_skips_directories_and_empty_entries() {
        let dir = temp_dir("path-skip");
        std::fs::create_dir_all(dir.join(format!("vth{}", std::env::consts::EXE_SUFFIX)))
            .expect("a directory named vth");
        let legacy = program(&dir, "pbt", ""); // legacy name until 0.3.0
        let path = std::env::join_paths([PathBuf::new(), dir.clone()]).expect("a PATH value");
        assert_eq!(default_cli(Some(&path)), legacy);
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[cfg(unix)]
    #[test]
    fn a_program_without_the_execute_bit_is_not_picked() {
        use std::os::unix::fs::PermissionsExt;

        let dir = temp_dir("path-mode");
        let vth = program(&dir, "vth", "");
        std::fs::set_permissions(&vth, std::fs::Permissions::from_mode(0o600)).expect("mode");
        let legacy = program(&dir, "pbt", ""); // legacy name until 0.3.0
        assert_eq!(default_cli(Some(dir.as_os_str())), legacy);
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[cfg(unix)]
    #[test]
    fn the_found_command_line_runs() {
        let dir = temp_dir("path-run");
        let reply = |name: &str| {
            format!(
                "#!/bin/sh\nprintf '{{\"ok\":true,\"schema\":\"vt.test.v1\",\"data\":{{\"program\":\"{name}\"}}}}\\n'\n"
            )
        };
        let legacy = "pbt"; // legacy name until 0.3.0
        program(&dir, "vth", &reply("vth"));
        program(&dir, legacy, &reply(legacy));
        let argv = vec!["version".to_owned()];
        let ran = || {
            let cli = default_cli(Some(dir.as_os_str()));
            let backend = CliBackend { cli, home: None };
            let data = backend.run(&argv).expect("the command runs");
            data.get("program")
                .and_then(Value::as_str)
                .map(str::to_owned)
        };

        assert_eq!(ran().as_deref(), Some("vth"));
        std::fs::remove_file(dir.join("vth")).expect("remove vth");
        assert_eq!(ran().as_deref(), Some(legacy));
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[cfg(unix)]
    #[test]
    fn auth_input_reaches_the_child_on_stdin_only() {
        let dir = temp_dir("stdin");
        let vth = program(
            &dir,
            "vth",
            "#!/bin/sh\nread -r value\nprintf '{\"ok\":true,\"schema\":\"vt.test.v1\",\"data\":{\"stdin\":\"%s\"}}\\n' \"$value\"\n",
        );

        let backend = CliBackend {
            cli: vth,
            home: None,
        };
        let argv = vec![
            "connectors".to_owned(),
            "auth".to_owned(),
            "fake:main".to_owned(),
        ];
        let body = "api_key=secret-value";
        let data = backend
            .run_with_input(&argv, Some(body))
            .expect("the command runs");
        assert_eq!(
            data.get("stdin").and_then(Value::as_str),
            Some(body),
            "the child read the secret from stdin"
        );
        assert!(
            !argv.iter().any(|arg| arg.contains("secret-value")),
            "the secret is not in the argv"
        );
        let _ = std::fs::remove_dir_all(&dir);
    }
}
