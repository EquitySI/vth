//! The state of the terminal UI and what each key does. No drawing and no I/O here except
//! starting backend calls on threads; the result of every call comes back as a [`Msg`].

use std::sync::mpsc::Sender;
use std::sync::{Arc, Mutex};
use std::thread;

use ratatui::crossterm::event::{KeyCode, KeyEvent, KeyModifiers};
#[cfg(test)]
use serde_json::json;
use serde_json::Value;

use crate::backend::{
    self, cancel, AccountRow, AuthField, Backend, CheckRow, FillRow, OrderRow, Pid, SnapshotRow,
};

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum Screen {
    Overview,
    Alphas,
    Runs,
    Datasets,
    Paper,
    Connectors,
    Download,
    Jobs,
    Chat,
}

pub const SCREENS: [(Screen, &str); 9] = [
    (Screen::Overview, "Overview"),
    (Screen::Alphas, "Alphas"),
    (Screen::Runs, "Runs"),
    (Screen::Datasets, "Datasets"),
    (Screen::Paper, "Paper"),
    (Screen::Connectors, "Connectors"),
    (Screen::Download, "Download"),
    (Screen::Jobs, "Jobs"),
    (Screen::Chat, "Chat"),
];

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum JobState {
    Running,
    Done,
    Failed,
    Cancelled,
}

#[derive(Clone, Debug)]
pub struct Job {
    pub id: usize,
    pub label: String,
    pub state: JobState,
    pub percent: f64,
    pub note: String,
    pub pid: Pid,
}

/// What a background call brings back.
pub enum Loaded {
    Version(String),
    Library(Vec<Value>),
    Runs(Vec<Value>),
    Datasets(Vec<Value>),
    Paper(Option<Value>),
    Sources(Vec<Value>),
    Source {
        name: String,
        text: String,
    },
    RunDetail {
        run: Value,
        equity: Value,
    },
    Preview {
        id: String,
        data: Value,
    },
    /// The installed harnesses, the one that vth takes when nobody names one, and what to run when
    /// there is none.
    ChatHarnesses {
        rows: Vec<Value>,
        default: Option<String>,
        hint: Option<String>,
    },
    ChatSessions(Vec<Value>),
    ChatSessionDetail {
        session: Value,
        messages: Vec<Value>,
    },
    ChatModels {
        items: Vec<Value>,
        source: String,
    },
    ChatReasoning {
        items: Vec<Value>,
        source: String,
    },
    ChatSearchResults(Vec<Value>),
    ConnectorAccounts(Result<Vec<AccountRow>, String>),
    ConnectorList(Result<Vec<Value>, String>),
    ConnectorDescriptor {
        connector: String,
        result: Result<Value, String>,
    },
    ConnectorAccount {
        seq: u64,
        key: String,
        result: Result<Box<SnapshotRow>, String>,
    },
    ConnectorOrders {
        seq: u64,
        key: String,
        result: Result<Vec<OrderRow>, String>,
    },
    ConnectorFills {
        seq: u64,
        key: String,
        result: Result<Vec<FillRow>, String>,
        cursor: Option<String>,
    },
    ConnectorDoctor {
        key: String,
        result: Result<Vec<CheckRow>, String>,
        ok: bool,
    },
    ConnectorAuth {
        key: String,
        result: Result<Value, String>,
    },
    ConnectorChange {
        key: String,
        action: String,
        result: Result<Value, String>,
    },
    Failed(String),
}

pub enum Msg {
    Key(KeyEvent),
    Tick,
    /// The process was asked to end (`SIGTERM`, `SIGHUP`).
    Quit,
    Loaded(Loaded),
    JobEvent {
        id: usize,
        event: Value,
    },
    JobEnded {
        id: usize,
        result: Result<Value, String>,
    },
    ChatStreamDelta(String),
    ChatStreamDone(Result<Value, String>),
}

#[derive(Clone, Copy, PartialEq, Eq, Debug, Default)]
pub enum ChatPane {
    Harnesses,
    #[default]
    Sessions,
    Messages,
    Input,
}

#[derive(Default, Clone)]
pub struct ChatState {
    pub harnesses: Vec<Value>,
    pub selected_harness: usize,
    /// What vth says to run when no harness is installed.
    pub harness_hint: Option<String>,
    pub sessions: Vec<Value>,
    pub selected_session: usize,
    pub messages: Vec<Value>,
    pub message_scroll: usize,
    pub active_session_id: Option<String>,
    pub active_session_title: Option<String>,
    pub active_harness: Option<String>,
    pub active_model: Option<String>,
    pub active_model_source: Option<String>,
    pub active_reasoning: Option<String>,
    pub active_reasoning_source: Option<String>,
    pub input: String,
    pub typing: bool,
    pub streaming: bool,
    pub stream_buffer: String,
    pub pane: ChatPane,
    pub search_query: String,
    pub searching: bool,
}

impl ChatState {
    /// What the screen says while there is no harness to ask.
    pub fn no_harness(&self) -> &str {
        self.harness_hint
            .as_deref()
            .unwrap_or("no harness is chosen")
    }

    /// Takes the row `index` as the harness of the next chat, with the model it starts with.
    fn choose_harness(&mut self, index: usize) {
        if let Some(row) = self.harnesses.get(index) {
            let word = |key| row.get(key).and_then(Value::as_str).map(str::to_owned);
            self.active_harness = word("name");
            self.active_model = word("default_model");
        }
    }
}

/// The form of the Download screen. `field`: 0 source, 1 market, 2 symbols, 3 dataset id,
/// 4 interval.
#[derive(Default, Clone)]
pub struct DownloadForm {
    pub sources: Vec<Value>,
    pub field: usize,
    pub source: usize,
    pub market: usize,
    pub symbols: String,
    pub id: String,
    pub interval: String,
}

impl DownloadForm {
    pub fn source_id(&self) -> String {
        self.sources
            .get(self.source)
            .map(|s| text(s, "id").to_owned())
            .unwrap_or_default()
    }

    pub fn markets(&self) -> Vec<String> {
        self.sources
            .get(self.source)
            .and_then(|s| s.get("markets"))
            .and_then(Value::as_array)
            .map(|m| m.iter().map(|x| text(x, "id").to_owned()).collect())
            .unwrap_or_default()
    }

    pub fn market_id(&self) -> String {
        self.markets().get(self.market).cloned().unwrap_or_default()
    }

    /// The `vth data download` arguments, or what is missing.
    pub fn argv(&self) -> Result<Vec<String>, String> {
        let symbols: Vec<&str> = self
            .symbols
            .split([',', ' '])
            .filter(|s| !s.is_empty())
            .collect();
        if self.source_id().is_empty() || self.market_id().is_empty() {
            return Err("pick a source and a market".to_owned());
        }
        if symbols.is_empty() {
            return Err("enter at least one symbol".to_owned());
        }
        if self.id.is_empty() {
            return Err("enter a dataset id".to_owned());
        }
        let interval = if self.interval.is_empty() {
            "1d"
        } else {
            &self.interval
        };
        Ok(vec![
            "data".into(),
            "download".into(),
            "--source".into(),
            self.source_id(),
            "--market".into(),
            self.market_id(),
            "--symbols".into(),
            symbols.join(","),
            "--id".into(),
            self.id.clone(),
            "--interval".into(),
            interval.to_owned(),
        ])
    }
}

#[derive(Clone, Copy, PartialEq, Eq, Debug, Default)]
pub enum ConnectorPane {
    #[default]
    Accounts,
    Orders,
}

/// The three views of the selected account; each keeps its own error so one failing command does
/// not hide the others.
#[derive(Clone, Debug, Default)]
pub struct ConnectorView {
    pub snapshot: Option<SnapshotRow>,
    pub snapshot_error: Option<String>,
    pub orders: Vec<OrderRow>,
    pub orders_error: Option<String>,
    pub fills: Vec<FillRow>,
    pub fills_error: Option<String>,
    pub fills_cursor: Option<String>,
}

#[derive(Clone, Debug, Default)]
pub struct DoctorView {
    pub key: String,
    pub ok: bool,
    /// `Some` only when the command itself failed; exit 3 still returns a check list.
    pub error: Option<String>,
    pub checks: Vec<CheckRow>,
}

#[derive(Clone, Default)]
pub struct AuthEntry {
    pub spec: AuthField,
    pub value: String,
}

/// The form of one `AuthStep`. A secret value lives only here until it is written to the child's
/// stdin; it is never put in argv, `status` or a log line.
#[derive(Clone, Default)]
pub struct AuthForm {
    pub key: String,
    pub step_id: String,
    pub title: String,
    pub description: String,
    pub hint: String,
    pub expires_at: Option<String>,
    pub fields: Vec<AuthEntry>,
    pub focus: usize,
    pub error: Option<String>,
    pub stored: Vec<String>,
}

impl AuthForm {
    pub fn from_step(key: String, step: &Value, stored: Vec<String>) -> AuthForm {
        let fields = backend::step_fields(step)
            .into_iter()
            .map(|spec| {
                let value = if spec.secret {
                    String::new()
                } else if !spec.options.is_empty() {
                    if spec.options.contains(&spec.default) {
                        spec.default.clone()
                    } else {
                        spec.options.first().cloned().unwrap_or_default()
                    }
                } else {
                    spec.default.clone()
                };
                AuthEntry { spec, value }
            })
            .collect();
        AuthForm {
            key,
            step_id: backend::step_id(step),
            title: backend::step_title(step),
            description: backend::step_description(step),
            hint: backend::step_hint(step),
            expires_at: backend::step_expires_at(step),
            fields,
            focus: 0,
            error: None,
            stored,
        }
    }

    /// The `--fields-file -` object: only filled fields; an empty object is valid when the stored
    /// fields already satisfy the step.
    pub fn body(&self) -> Result<String, String> {
        let mut filled = Vec::new();
        for entry in &self.fields {
            if entry.value.is_empty() {
                if entry.spec.required && !self.stored.contains(&entry.spec.name) {
                    let name = if entry.spec.label.is_empty() {
                        &entry.spec.name
                    } else {
                        &entry.spec.label
                    };
                    return Err(format!("{name} is required."));
                }
                continue;
            }
            if !entry.spec.options.is_empty() && !entry.spec.options.contains(&entry.value) {
                return Err(format!(
                    "{} must be one of {}.",
                    entry.spec.name,
                    entry.spec.options.join(", ")
                ));
            }
            filled.push((entry.spec.name.clone(), entry.value.clone()));
        }
        Ok(backend::fields_json(&filled))
    }
}

#[derive(Default)]
pub struct ConnectorState {
    pub accounts: Vec<AccountRow>,
    pub descriptors: Vec<Value>,
    pub selected: usize,
    pub pane: ConnectorPane,
    pub order_selected: usize,
    pub view: ConnectorView,
    pub doctor: Option<DoctorView>,
    pub auth: Option<AuthForm>,
    pub list_error: Option<String>,
    pub command_error: Option<String>,
    pub note: String,
    /// Guards a slow detail load that arrives after the selection moved on.
    detail_seq: u64,
    detail_key: String,
}

impl ConnectorState {
    pub fn selected(&self) -> Option<&AccountRow> {
        self.accounts
            .get(self.selected.min(self.accounts.len().saturating_sub(1)))
    }

    pub fn selected_order(&self) -> Option<&OrderRow> {
        self.view.orders.get(
            self.order_selected
                .min(self.view.orders.len().saturating_sub(1)),
        )
    }

    pub fn clear_detail(&mut self) {
        self.detail_seq += 1;
        self.detail_key.clear();
        self.view = ConnectorView::default();
    }
}

#[derive(Default)]
pub struct App {
    pub screen: Option<Screen>,
    pub help: bool,
    pub filter: String,
    pub filtering: bool,
    pub version: String,
    pub library: Vec<Value>,
    pub runs: Vec<Value>,
    pub datasets: Vec<Value>,
    pub paper: Option<Value>,
    pub selected: [usize; 9],
    pub source_view: Option<(String, String)>,
    pub source_scroll: u16,
    pub dl: DownloadForm,
    pub editing: bool,
    pub run_detail: Option<(Value, Value)>,
    pub preview: Option<(String, Value)>,
    pub jobs: Vec<Job>,
    pub status: String,
    pub quit: bool,
    pub connector: ConnectorState,
    next_job: usize,
    pub chat: ChatState,
    pub chat_pid: Pid,
}

fn text<'a>(row: &'a Value, key: &str) -> &'a str {
    row.get(key).and_then(Value::as_str).unwrap_or("")
}

impl App {
    pub fn new() -> App {
        App {
            screen: Some(Screen::Overview),
            ..App::default()
        }
    }

    pub fn screen(&self) -> Screen {
        self.screen.unwrap_or(Screen::Overview)
    }

    fn index(&self) -> usize {
        SCREENS
            .iter()
            .position(|(s, _)| *s == self.screen())
            .unwrap_or(0)
    }

    /// Rows of the current list after the filter.
    pub fn visible(&self) -> Vec<&Value> {
        let rows: &[Value] = match self.screen() {
            Screen::Alphas => &self.library,
            Screen::Runs => &self.runs,
            Screen::Datasets => &self.datasets,
            _ => &[],
        };
        let needle = self.filter.to_lowercase();
        rows.iter()
            .filter(|row| {
                needle.is_empty()
                    || ["name", "id", "alpha", "dataset"]
                        .iter()
                        .any(|k| text(row, k).to_lowercase().contains(&needle))
            })
            .collect()
    }

    pub fn selected_row(&self) -> Option<&Value> {
        let rows = self.visible();
        rows.get(self.selected[self.index()].min(rows.len().saturating_sub(1)))
            .copied()
    }

    /// Starts the loads that the current screen needs.
    pub fn refresh(&self, backend: &Arc<dyn Backend>, tx: &Sender<Msg>) {
        let call = |argv: Vec<&'static str>, wrap: fn(Value) -> Loaded| {
            let backend = Arc::clone(backend);
            let tx = tx.clone();
            thread::spawn(move || {
                let argv: Vec<String> = argv.into_iter().map(str::to_owned).collect();
                let loaded = backend.run(&argv).map(wrap).unwrap_or_else(Loaded::Failed);
                let _ = tx.send(Msg::Loaded(loaded));
            });
        };
        match self.screen() {
            Screen::Overview => {
                call(vec!["version"], |v| {
                    Loaded::Version(text(&v, "version").to_owned())
                });
                call(vec!["alphas", "library"], |v| Loaded::Library(rows_of(&v)));
                call(vec!["runs", "list", "--page-size", "50"], |v| {
                    Loaded::Runs(rows_of(&v))
                });
                call(vec!["data", "list"], |v| Loaded::Datasets(rows_of(&v)));
            }
            Screen::Alphas => call(vec!["alphas", "library"], |v| Loaded::Library(rows_of(&v))),
            Screen::Runs => call(vec!["runs", "list", "--page-size", "50"], |v| {
                Loaded::Runs(rows_of(&v))
            }),
            Screen::Datasets => call(vec!["data", "list"], |v| Loaded::Datasets(rows_of(&v))),
            Screen::Paper => call(vec!["paper", "status"], |v| Loaded::Paper(Some(v))),
            Screen::Connectors => {
                let accounts = Arc::clone(backend);
                let accounts_tx = tx.clone();
                thread::spawn(move || {
                    let loaded = match accounts.run(&["connectors".into(), "accounts".into()]) {
                        Ok(data) => Loaded::ConnectorAccounts(Ok(backend::accounts_of(&data))),
                        Err(error) => Loaded::ConnectorAccounts(Err(error)),
                    };
                    let _ = accounts_tx.send(Msg::Loaded(loaded));
                });
                let descriptors = Arc::clone(backend);
                let descriptors_tx = tx.clone();
                thread::spawn(move || {
                    let loaded = match descriptors.run(&["connectors".into(), "list".into()]) {
                        Ok(data) => Loaded::ConnectorList(Ok(backend::descriptors_of(&data))),
                        Err(error) => Loaded::ConnectorList(Err(error)),
                    };
                    let _ = descriptors_tx.send(Msg::Loaded(loaded));
                });
            }
            Screen::Download => call(vec!["sources", "list"], |v| Loaded::Sources(rows_of(&v))),
            Screen::Jobs => {}
            Screen::Chat => {
                call(vec!["chat", "harnesses"], |v| {
                    let word = |key| v.get(key).and_then(Value::as_str).map(str::to_owned);
                    Loaded::ChatHarnesses {
                        rows: rows_of(&v),
                        default: word("default_harness"),
                        hint: word("default_hint"),
                    }
                });
                call(vec!["chat", "sessions", "list"], |v| {
                    Loaded::ChatSessions(rows_of(&v))
                });
            }
        }
    }

    pub fn update(&mut self, msg: Msg, backend: &Arc<dyn Backend>, tx: &Sender<Msg>) {
        match msg {
            Msg::Key(key) => self.key(key, backend, tx),
            Msg::Tick => {}
            Msg::Quit => self.quit = true,
            Msg::Loaded(loaded) => {
                let accounts_reloaded = matches!(&loaded, Loaded::ConnectorAccounts(Ok(_)));
                let connector_changed = matches!(
                    &loaded,
                    Loaded::ConnectorAuth { .. } | Loaded::ConnectorChange { .. }
                );
                self.loaded(loaded);
                if accounts_reloaded {
                    self.load_connector_detail(backend, tx);
                }
                if connector_changed {
                    self.refresh(backend, tx);
                }
            }
            Msg::JobEvent { id, event } => {
                if let Some(job) = self.jobs.iter_mut().find(|j| j.id == id) {
                    if event.get("event").and_then(Value::as_str) == Some("progress") {
                        job.percent = event
                            .get("percent")
                            .and_then(Value::as_f64)
                            .unwrap_or(job.percent);
                        job.note = text(&event, "label").to_owned();
                    }
                }
            }
            Msg::JobEnded { id, result } => {
                if let Some(job) = self.jobs.iter_mut().find(|j| j.id == id) {
                    match &result {
                        Ok(data) => {
                            job.state = JobState::Done;
                            job.percent = 100.0;
                            let id = data.get("run_id").and_then(Value::as_str);
                            if let Some(note) = reuse_note(data) {
                                job.note = note;
                            } else if let Some(id) = id.filter(|id| !id.is_empty()) {
                                job.note = format!("new run {id}");
                            }
                        }
                        Err(e) if e.starts_with("CANCELLED") => job.state = JobState::Cancelled,
                        Err(e) => {
                            job.state = JobState::Failed;
                            job.note = e.clone();
                        }
                    }
                    self.status = format!(
                        "{}: {}",
                        job.label,
                        match job.state {
                            JobState::Done if job.note.starts_with("reused") => {
                                format!("done, {}", job.note)
                            }
                            JobState::Done => "done".to_owned(),
                            JobState::Cancelled => "cancelled".to_owned(),
                            _ => job.note.clone(),
                        }
                    );
                }
                self.refresh(backend, tx);
            }
            Msg::ChatStreamDelta(delta) => {
                self.chat.stream_buffer.push_str(&delta);
            }
            Msg::ChatStreamDone(result) => {
                self.chat.streaming = false;
                match result {
                    Ok(data) => {
                        let content = data
                            .pointer("/message/content")
                            .and_then(Value::as_str)
                            .unwrap_or(&self.chat.stream_buffer)
                            .to_owned();
                        self.chat.messages.push(serde_json::json!({
                            "role": "assistant",
                            "content": content,
                        }));
                        if let Some(sess_id) = data.pointer("/session/id").and_then(Value::as_str) {
                            self.chat.active_session_id = Some(sess_id.to_owned());
                        }
                        if let Some(title) = data.pointer("/session/title").and_then(Value::as_str)
                        {
                            self.chat.active_session_title = Some(title.to_owned());
                        }
                        self.chat.stream_buffer.clear();
                        self.chat.message_scroll = self.chat.messages.len().saturating_sub(1);
                        let backend = Arc::clone(backend);
                        let tx2 = tx.clone();
                        thread::spawn(move || {
                            let res =
                                backend.run(&["chat".into(), "sessions".into(), "list".into()]);
                            if let Ok(v) = res {
                                let _ = tx2.send(Msg::Loaded(Loaded::ChatSessions(rows_of(&v))));
                            }
                        });
                    }
                    Err(e) if e.starts_with("CANCELLED") => {
                        self.status = "chat cancelled".to_owned();
                        if !self.chat.stream_buffer.is_empty() {
                            self.chat.messages.push(serde_json::json!({
                                "role": "assistant",
                                "content": format!("{} [cancelled]", self.chat.stream_buffer),
                            }));
                            self.chat.stream_buffer.clear();
                            self.chat.message_scroll = self.chat.messages.len().saturating_sub(1);
                        }
                    }
                    Err(e) => {
                        self.status = format!("chat error: {e}");
                        self.chat.stream_buffer.clear();
                    }
                }
            }
        }
    }

    fn loaded(&mut self, loaded: Loaded) {
        match loaded {
            Loaded::Version(v) => self.version = v,
            Loaded::Library(rows) => self.library = rows,
            Loaded::Runs(rows) => self.runs = rows,
            Loaded::Datasets(rows) => self.datasets = rows,
            Loaded::Paper(p) => self.paper = p,
            Loaded::Sources(rows) => self.dl.sources = rows,
            Loaded::Source { name, text } => {
                self.source_scroll = 0;
                self.source_view = Some((name, text));
            }
            Loaded::RunDetail { run, equity } => self.run_detail = Some((run, equity)),
            Loaded::Preview { id, data } => self.preview = Some((id, data)),
            Loaded::ChatHarnesses {
                rows,
                default,
                hint,
            } => {
                self.chat.harnesses = rows;
                self.chat.harness_hint = hint;
                if self.chat.active_harness.is_none() {
                    let chosen = |row: &Value| Some(text(row, "name")) == default.as_deref();
                    match self.chat.harnesses.iter().position(chosen) {
                        Some(index) => {
                            self.chat.selected_harness = index;
                            self.chat.choose_harness(index);
                        }
                        // The saved one may not be installed: then its send says what to install.
                        None => self.chat.active_harness = default,
                    }
                }
            }
            Loaded::ChatSessions(rows) => {
                self.chat.sessions = rows;
            }
            Loaded::ChatSessionDetail { session, messages } => {
                self.chat.active_session_id =
                    session.get("id").and_then(Value::as_str).map(str::to_owned);
                self.chat.active_session_title = session
                    .get("title")
                    .and_then(Value::as_str)
                    .map(str::to_owned);
                if let Some(h) = session.get("harness").and_then(Value::as_str) {
                    self.chat.active_harness = Some(h.to_owned());
                }
                if let Some(m) = session.get("model").and_then(Value::as_str) {
                    self.chat.active_model = Some(m.to_owned());
                }
                self.chat.active_reasoning = session
                    .get("reasoning")
                    .and_then(Value::as_str)
                    .map(str::to_owned);
                self.chat.messages = messages;
                self.chat.message_scroll = self.chat.messages.len().saturating_sub(1);
            }
            Loaded::ChatModels { items, source } => {
                self.chat.active_model_source = Some(source.clone());
                if !items.is_empty() {
                    let curr = self.chat.active_model.as_deref().unwrap_or("");
                    let idx = items
                        .iter()
                        .position(|m| text(m, "id") == curr)
                        .map(|i| (i + 1) % items.len())
                        .unwrap_or(0);
                    let next = text(&items[idx], "id").to_owned();
                    self.status = format!("model: {next} ({source})");
                    self.chat.active_model = Some(next);
                }
            }
            Loaded::ChatReasoning { items, source } => {
                self.chat.active_reasoning_source = Some(source.clone());
                if !items.is_empty() {
                    let levels: Vec<String> = items
                        .iter()
                        .filter_map(|v| {
                            v.as_str()
                                .map(str::to_owned)
                                .or_else(|| v.get("id").and_then(Value::as_str).map(str::to_owned))
                        })
                        .collect();
                    if !levels.is_empty() {
                        let curr = self.chat.active_reasoning.as_deref().unwrap_or("");
                        let idx = levels
                            .iter()
                            .position(|r| r == curr)
                            .map(|i| (i + 1) % levels.len())
                            .unwrap_or(0);
                        let next = levels[idx].clone();
                        self.status = format!("reasoning: {next} ({source})");
                        self.chat.active_reasoning = Some(next);
                    }
                } else {
                    self.status = format!("no reasoning levels for harness ({source})");
                    self.chat.active_reasoning = None;
                }
            }
            Loaded::ChatSearchResults(rows) => {
                self.status = format!(
                    "found {} messages matching '{}'",
                    rows.len(),
                    self.chat.search_query
                );
                self.chat.sessions = rows;
                self.chat.selected_session = 0;
            }
            Loaded::ConnectorAccounts(result) => match result {
                Ok(rows) => {
                    self.connector.accounts = rows;
                    self.connector.list_error = None;
                    if self.connector.accounts.is_empty() {
                        self.connector.selected = 0;
                        self.connector.clear_detail();
                    } else {
                        self.connector.selected = self
                            .connector
                            .selected
                            .min(self.connector.accounts.len() - 1);
                    }
                }
                Err(error) => {
                    self.connector.list_error = Some(error.clone());
                    self.status = error;
                }
            },
            Loaded::ConnectorList(result) => match result {
                Ok(rows) => self.connector.descriptors = rows,
                Err(error) => self.status = error,
            },
            Loaded::ConnectorDescriptor { connector, result } => match result {
                Ok(descriptor) => {
                    let id = text(&descriptor, "id").to_owned();
                    let id = if id.is_empty() { connector } else { id };
                    self.connector
                        .descriptors
                        .retain(|item| text(item, "id") != id);
                    self.connector.descriptors.push(descriptor);
                    let selected = self.connector.selected().map(|row| row.connector.clone());
                    if self.screen() == Screen::Connectors
                        && selected.as_deref() == Some(id.as_str())
                    {
                        self.open_auth_form();
                    }
                }
                Err(error) => self.status = error,
            },
            Loaded::ConnectorAccount { seq, key, result } => {
                if seq == self.connector.detail_seq && key == self.connector.detail_key {
                    match result {
                        Ok(snapshot) => self.connector.view.snapshot = Some(*snapshot),
                        Err(error) => {
                            self.connector.view.snapshot_error = Some(error.clone());
                            self.status = error;
                        }
                    }
                }
            }
            Loaded::ConnectorOrders { seq, key, result } => {
                if seq == self.connector.detail_seq && key == self.connector.detail_key {
                    match result {
                        Ok(orders) => {
                            self.connector.order_selected = self
                                .connector
                                .order_selected
                                .min(orders.len().saturating_sub(1));
                            self.connector.view.orders = orders;
                            self.connector.view.orders_error = None;
                        }
                        Err(error) => {
                            self.connector.view.orders_error = Some(error.clone());
                            self.status = error;
                        }
                    }
                }
            }
            Loaded::ConnectorFills {
                seq,
                key,
                result,
                cursor,
            } => {
                if seq == self.connector.detail_seq && key == self.connector.detail_key {
                    match result {
                        Ok(fills) => {
                            self.connector.view.fills = fills;
                            self.connector.view.fills_error = None;
                            self.connector.view.fills_cursor = cursor;
                        }
                        Err(error) => {
                            self.connector.view.fills_error = Some(error.clone());
                            self.status = error;
                        }
                    }
                }
            }
            Loaded::ConnectorDoctor { key, result, ok } => {
                let current = self
                    .connector
                    .selected()
                    .map(|row| row.key == key)
                    .unwrap_or(false);
                if !current {
                    return;
                }
                let doctor = match result {
                    Ok(checks) => DoctorView {
                        key,
                        ok,
                        error: None,
                        checks,
                    },
                    Err(error) => DoctorView {
                        key,
                        ok: false,
                        error: Some(error.clone()),
                        checks: Vec::new(),
                    },
                };
                self.status = match &doctor.error {
                    Some(error) => error.clone(),
                    None if doctor.ok => format!("{}: all checks pass", doctor.key),
                    None => format!("{}: a check failed; see Fix", doctor.key),
                };
                self.connector.doctor = Some(doctor);
            }
            Loaded::ConnectorAuth { key, result } => match result {
                Ok(data) => {
                    if backend::auth_authenticated(&data) {
                        self.connector.note = format!("{key}: authenticated");
                        self.status = self.connector.note.clone();
                        self.connector.auth = None;
                    } else if let Some(step) = backend::next_step(&data) {
                        let stored = self
                            .connector
                            .selected()
                            .filter(|row| row.key == key)
                            .map(|row| row.stored_fields.clone())
                            .unwrap_or_default();
                        let next = AuthForm::from_step(key.clone(), step, stored);
                        self.connector.note =
                            format!("{key}: next step {} ({})", next.step_id, next.title);
                        self.status = self.connector.note.clone();
                        self.connector.auth = Some(next);
                    } else {
                        self.connector.note = format!("{key}: not authenticated");
                        self.status = self.connector.note.clone();
                        self.connector.auth = None;
                    }
                }
                Err(error) => {
                    if let Some(form) = self.connector.auth.as_mut() {
                        form.error = Some(error);
                    } else {
                        self.status = error;
                    }
                }
            },
            Loaded::ConnectorChange {
                key,
                action,
                result,
            } => match result {
                Ok(data) => {
                    self.connector.command_error = None;
                    self.connector.note = match action.as_str() {
                        "cancel" => {
                            let canceled = data
                                .get("canceled")
                                .and_then(Value::as_bool)
                                .unwrap_or(false);
                            if canceled {
                                format!("{key}: cancel requested")
                            } else {
                                format!("{key}: the venue did not cancel the order")
                            }
                        }
                        "halt" => format!("{key}: halted; submits are refused until resume"),
                        "resume" => format!("{key}: resumed"),
                        other => format!("{key}: {other} done"),
                    };
                    self.status = self.connector.note.clone();
                }
                Err(error) => {
                    self.connector.command_error = Some(error.clone());
                    self.status = error;
                }
            },
            Loaded::Failed(message) => self.status = message,
        }
    }

    fn goto(&mut self, screen: Screen, backend: &Arc<dyn Backend>, tx: &Sender<Msg>) {
        self.screen = Some(screen);
        self.filter.clear();
        self.run_detail = None;
        self.preview = None;
        self.source_view = None;
        self.connector.auth = None;
        self.connector.doctor = None;
        self.refresh(backend, tx);
    }

    fn key(&mut self, key: KeyEvent, backend: &Arc<dyn Backend>, tx: &Sender<Msg>) {
        if self.filtering {
            match key.code {
                KeyCode::Esc | KeyCode::Enter => self.filtering = false,
                KeyCode::Backspace => {
                    self.filter.pop();
                }
                KeyCode::Char(c) => self.filter.push(c),
                _ => {}
            }
            self.selected[self.index()] = 0;
            return;
        }
        if self.editing {
            let field = self.dl.field;
            let target = match field {
                2 => &mut self.dl.symbols,
                3 => &mut self.dl.id,
                _ => &mut self.dl.interval,
            };
            match key.code {
                KeyCode::Esc | KeyCode::Enter => self.editing = false,
                KeyCode::Backspace => {
                    target.pop();
                }
                KeyCode::Char(c) => target.push(c),
                _ => {}
            }
            return;
        }
        if self.help {
            self.help = false;
            return;
        }
        if self.screen() == Screen::Connectors
            && self.connector.auth.is_some()
            && self.auth_key(key, backend, tx)
        {
            return;
        }
        if self.screen() == Screen::Chat && self.chat_key(key, backend, tx) {
            return;
        }
        if self.screen() == Screen::Download && self.download_key(key.code, backend, tx) {
            return;
        }
        if self.screen() == Screen::Paper && self.paper_key(key.code, backend, tx) {
            return;
        }
        if self.screen() == Screen::Connectors && self.connector_key(key.code, backend, tx) {
            return;
        }
        let ctrl = key.modifiers.contains(KeyModifiers::CONTROL);
        match key.code {
            KeyCode::Char('q') => self.quit = true,
            KeyCode::Char('c') if ctrl => self.quit = true,
            KeyCode::Char('?') => self.help = true,
            KeyCode::Tab => {
                let next = SCREENS[(self.index() + 1) % SCREENS.len()].0;
                self.goto(next, backend, tx);
            }
            KeyCode::BackTab => {
                let prev = SCREENS[(self.index() + SCREENS.len() - 1) % SCREENS.len()].0;
                self.goto(prev, backend, tx);
            }
            KeyCode::Char(d @ '1'..='9') => {
                let i = (d as usize) - ('1' as usize);
                self.goto(SCREENS[i].0, backend, tx);
            }
            KeyCode::Char('j') | KeyCode::Down => self.move_by(1),
            KeyCode::Char('k') | KeyCode::Up => self.move_by(-1),
            KeyCode::Char('/') => {
                self.filtering = true;
                self.filter.clear();
            }
            KeyCode::Char('R') => self.refresh(backend, tx),
            KeyCode::Esc => {
                self.run_detail = None;
                self.preview = None;
                self.source_view = None;
            }
            KeyCode::Enter => self.open(backend, tx),
            KeyCode::Char('r') => self.run_selected(backend, tx, false),
            KeyCode::Char('F') => self.run_selected(backend, tx, true),
            KeyCode::Char('c') => self.cancel_latest(),
            _ => {}
        }
    }

    fn move_by(&mut self, delta: isize) {
        if self.source_view.is_some() {
            self.source_scroll = (self.source_scroll as isize + delta * 3).max(0) as u16;
            return;
        }
        let len = match self.screen() {
            Screen::Jobs => self.jobs.len(),
            Screen::Connectors => self.connector.accounts.len(),
            _ => self.visible().len(),
        };
        let i = self.index();
        let next = (self.selected[i] as isize + delta).clamp(0, len.saturating_sub(1) as isize);
        self.selected[i] = next as usize;
    }

    fn open(&mut self, backend: &Arc<dyn Backend>, tx: &Sender<Msg>) {
        let Some(row) = self.selected_row().cloned() else {
            return;
        };
        match self.screen() {
            Screen::Runs => {
                let id = text(&row, "id").to_owned();
                let backend = Arc::clone(backend);
                let tx = tx.clone();
                thread::spawn(move || {
                    let show = backend.run(&["runs".into(), "show".into(), id.clone()]);
                    let series = backend.run(&[
                        "runs".into(),
                        "series".into(),
                        id,
                        "--max-points".into(),
                        "120".into(),
                    ]);
                    let loaded = match (show, series) {
                        (Ok(run), Ok(equity)) => Loaded::RunDetail {
                            run: run.get("run").cloned().unwrap_or(run),
                            equity,
                        },
                        (Err(e), _) | (_, Err(e)) => Loaded::Failed(e),
                    };
                    let _ = tx.send(Msg::Loaded(loaded));
                });
            }
            Screen::Datasets => {
                let id = text(&row, "id").to_owned();
                let backend = Arc::clone(backend);
                let tx = tx.clone();
                thread::spawn(move || {
                    let argv = ["data", "preview", id.as_str(), "--limit", "15"].map(str::to_owned);
                    let loaded = match backend.run(&argv) {
                        Ok(data) => Loaded::Preview { id, data },
                        Err(e) => Loaded::Failed(e),
                    };
                    let _ = tx.send(Msg::Loaded(loaded));
                });
            }
            Screen::Alphas => {
                let name = text(&row, "name").to_owned();
                let backend = Arc::clone(backend);
                let tx = tx.clone();
                thread::spawn(move || {
                    let argv = ["alphas", "source", name.as_str()].map(str::to_owned);
                    let loaded = match backend.run(&argv) {
                        Ok(data) => Loaded::Source {
                            name,
                            text: text(&data, "source").to_owned(),
                        },
                        Err(e) => Loaded::Failed(e),
                    };
                    let _ = tx.send(Msg::Loaded(loaded));
                });
            }
            _ => {}
        }
    }

    /// Loads the snapshot, open orders and fills of the selected account. The sequence number
    /// makes a late answer from a previous selection harmless.
    fn load_connector_detail(&mut self, backend: &Arc<dyn Backend>, tx: &Sender<Msg>) {
        if self.screen() != Screen::Connectors {
            return;
        }
        let Some(row) = self.connector.selected().cloned() else {
            self.connector.clear_detail();
            return;
        };
        if self.connector.detail_key != row.key {
            self.connector.pane = ConnectorPane::Accounts;
            self.connector.order_selected = 0;
            self.connector.doctor = None;
        }
        self.connector.detail_seq += 1;
        let seq = self.connector.detail_seq;
        self.connector.detail_key = row.key.clone();
        self.connector.view = ConnectorView::default();
        self.connector.command_error = None;
        let key = row.key;
        let backend = Arc::clone(backend);
        let tx = tx.clone();
        thread::spawn(move || {
            let account = backend.run(&["connectors".into(), "account".into(), key.clone()]);
            let loaded = match account {
                Ok(data) => Loaded::ConnectorAccount {
                    seq,
                    key: key.clone(),
                    result: Ok(Box::new(backend::snapshot_of(&data))),
                },
                Err(error) => Loaded::ConnectorAccount {
                    seq,
                    key: key.clone(),
                    result: Err(error),
                },
            };
            let _ = tx.send(Msg::Loaded(loaded));

            let orders = backend.run(&["connectors".into(), "orders".into(), key.clone()]);
            let loaded = match orders {
                Ok(data) => Loaded::ConnectorOrders {
                    seq,
                    key: key.clone(),
                    result: Ok(backend::orders_of(&data)),
                },
                Err(error) => Loaded::ConnectorOrders {
                    seq,
                    key: key.clone(),
                    result: Err(error),
                },
            };
            let _ = tx.send(Msg::Loaded(loaded));

            let fills = backend.run(&["connectors".into(), "fills".into(), key.clone()]);
            let loaded = match fills {
                Ok(data) => Loaded::ConnectorFills {
                    seq,
                    key: key.clone(),
                    result: Ok(backend::fills_of(&data)),
                    cursor: backend::cursor_of(&data),
                },
                Err(error) => Loaded::ConnectorFills {
                    seq,
                    key,
                    result: Err(error),
                    cursor: None,
                },
            };
            let _ = tx.send(Msg::Loaded(loaded));
        });
    }

    /// `a`: open the form of the pending step, else the first credentials step (a re-auth).
    fn open_auth(&mut self, backend: &Arc<dyn Backend>, tx: &Sender<Msg>) {
        let Some(row) = self.connector.selected().cloned() else {
            self.status = "select an account first".to_owned();
            return;
        };
        let known = self
            .connector
            .descriptors
            .iter()
            .any(|descriptor| text(descriptor, "id") == row.connector.as_str());
        if !known {
            let connector = row.connector.clone();
            let argv = vec![
                "connectors".to_owned(),
                "show".to_owned(),
                connector.clone(),
            ];
            let backend = Arc::clone(backend);
            let tx = tx.clone();
            self.status = format!("loading the {connector} descriptor...");
            thread::spawn(move || {
                let result = backend.run(&argv);
                let _ = tx.send(Msg::Loaded(Loaded::ConnectorDescriptor {
                    connector,
                    result,
                }));
            });
            return;
        }
        self.open_auth_form();
    }

    fn open_auth_form(&mut self) {
        let Some(row) = self.connector.selected().cloned() else {
            self.status = "select an account first".to_owned();
            return;
        };
        let pending = row.pending_step.as_deref();
        let Some(step) = backend::find_step(&self.connector.descriptors, &row.connector, pending)
        else {
            self.status = match pending {
                Some(step) => format!(
                    "{}: the pending step '{step}' is not in the connector descriptor; refresh with r",
                    row.key
                ),
                None => format!("{} declares no auth steps", row.connector),
            };
            return;
        };
        let title = backend::step_title(step);
        let step_id = backend::step_id(step);
        let mut form = AuthForm::from_step(row.key.clone(), step, row.stored_fields.clone());
        if form.expires_at.is_none() {
            form.expires_at = row.pending_expires_at.clone();
        }
        self.connector.doctor = None;
        self.connector.pane = ConnectorPane::Accounts;
        self.connector.auth = Some(form);
        self.status = format!("auth {}: step {step_id} ({title})", row.key);
    }

    fn submit_auth(&mut self, backend: &Arc<dyn Backend>, tx: &Sender<Msg>) {
        let (key, body) = {
            let Some(form) = self.connector.auth.as_mut() else {
                return;
            };
            match form.body() {
                Ok(body) => {
                    form.error = None;
                    (form.key.clone(), body)
                }
                Err(error) => {
                    form.error = Some(error);
                    return;
                }
            }
        };
        let argv = vec![
            "connectors".to_owned(),
            "auth".to_owned(),
            key.clone(),
            "--fields-file".to_owned(),
            "-".to_owned(),
        ];
        self.status = format!("posting the auth step for {key}...");
        let backend = Arc::clone(backend);
        let tx = tx.clone();
        thread::spawn(move || {
            let result = backend.run_with_input(&argv, Some(&body));
            let _ = tx.send(Msg::Loaded(Loaded::ConnectorAuth { key, result }));
        });
    }

    /// Keys of the auth form: every printable key belongs to the form, not the screen below.
    fn auth_key(&mut self, key: KeyEvent, backend: &Arc<dyn Backend>, tx: &Sender<Msg>) -> bool {
        if key.modifiers.contains(KeyModifiers::CONTROL) {
            return false;
        }
        match key.code {
            KeyCode::Esc => {
                self.connector.auth = None;
                self.connector.note = "auth cancelled".to_owned();
                self.status = self.connector.note.clone();
                return true;
            }
            KeyCode::Enter => {
                self.submit_auth(backend, tx);
                return true;
            }
            _ => {}
        }
        let Some(form) = self.connector.auth.as_mut() else {
            return false;
        };
        if form.fields.is_empty() {
            return true;
        }
        let count = form.fields.len();
        match key.code {
            KeyCode::Tab | KeyCode::Down => {
                form.focus = (form.focus + 1) % count;
                form.error = None;
            }
            KeyCode::BackTab | KeyCode::Up => {
                form.focus = (form.focus + count - 1) % count;
                form.error = None;
            }
            KeyCode::Left | KeyCode::Right => {
                let focus = form.focus;
                if let Some(entry) = form.fields.get_mut(focus) {
                    if !entry.spec.options.is_empty() {
                        let n = entry.spec.options.len();
                        let index = entry
                            .spec
                            .options
                            .iter()
                            .position(|option| *option == entry.value)
                            .unwrap_or(0);
                        let next = if key.code == KeyCode::Right {
                            (index + 1) % n
                        } else {
                            (index + n - 1) % n
                        };
                        entry.value = entry.spec.options[next].clone();
                        form.error = None;
                    }
                }
            }
            KeyCode::Backspace => {
                let focus = form.focus;
                if let Some(entry) = form.fields.get_mut(focus) {
                    if entry.spec.options.is_empty() {
                        entry.value.pop();
                        form.error = None;
                    }
                }
            }
            KeyCode::Char(c) => {
                let focus = form.focus;
                if let Some(entry) = form.fields.get_mut(focus) {
                    if entry.spec.options.is_empty() {
                        entry.value.push(c);
                        form.error = None;
                    }
                }
            }
            _ => {}
        }
        true
    }

    fn doctor_selected(&mut self, backend: &Arc<dyn Backend>, tx: &Sender<Msg>) {
        let Some(row) = self.connector.selected().cloned() else {
            self.status = "select an account first".to_owned();
            return;
        };
        let key = row.key;
        let argv = vec!["connectors".to_owned(), "doctor".to_owned(), key.clone()];
        self.connector.doctor = None;
        self.connector.auth = None;
        self.status = format!("checking {key}...");
        let backend = Arc::clone(backend);
        let tx = tx.clone();
        thread::spawn(move || {
            let loaded = match backend.run(&argv) {
                Ok(data) => Loaded::ConnectorDoctor {
                    key,
                    ok: data.get("ok").and_then(Value::as_bool).unwrap_or(false),
                    result: Ok(backend::checks_of(&data)),
                },
                Err(error) => Loaded::ConnectorDoctor {
                    key,
                    ok: false,
                    result: Err(error),
                },
            };
            let _ = tx.send(Msg::Loaded(loaded));
        });
    }

    /// `h`: halt the account, or resume it when the halt file is present.
    fn toggle_halt(&mut self, backend: &Arc<dyn Backend>, tx: &Sender<Msg>) {
        let Some(row) = self.connector.selected().cloned() else {
            self.status = "select an account first".to_owned();
            return;
        };
        let action = if row.halted { "resume" } else { "halt" };
        let key = row.key;
        let argv = vec!["connectors".to_owned(), action.to_owned(), key.clone()];
        self.connector.doctor = None;
        self.connector.auth = None;
        self.status = format!("{action} {key}...");
        let backend = Arc::clone(backend);
        let tx = tx.clone();
        thread::spawn(move || {
            let result = backend.run(&argv);
            let _ = tx.send(Msg::Loaded(Loaded::ConnectorChange {
                key,
                action: action.to_owned(),
                result,
            }));
        });
    }

    /// `c` on the orders pane: cancel the selected open order. No order is ever submitted here.
    fn cancel_selected_order(&mut self, backend: &Arc<dyn Backend>, tx: &Sender<Msg>) {
        let Some(account) = self.connector.selected().cloned() else {
            self.status = "select an account first".to_owned();
            return;
        };
        if self.connector.pane != ConnectorPane::Orders {
            self.status = "press o to select an open order, then c cancels it".to_owned();
            return;
        }
        let Some(order) = self.connector.selected_order().cloned() else {
            self.status = "no open order is selected".to_owned();
            return;
        };
        let key = account.key;
        let argv = vec![
            "connectors".to_owned(),
            "cancel".to_owned(),
            key.clone(),
            "--client-order-id".to_owned(),
            order.client_order_id.clone(),
        ];
        self.status = format!("cancelling {} on {key}...", order.client_order_id);
        let backend = Arc::clone(backend);
        let tx = tx.clone();
        thread::spawn(move || {
            let result = backend.run(&argv);
            let _ = tx.send(Msg::Loaded(Loaded::ConnectorChange {
                key,
                action: "cancel".to_owned(),
                result,
            }));
        });
    }

    /// Keys of the Connectors screen; true when the key was used.
    fn connector_key(
        &mut self,
        code: KeyCode,
        backend: &Arc<dyn Backend>,
        tx: &Sender<Msg>,
    ) -> bool {
        match code {
            KeyCode::Char('j') | KeyCode::Down => {
                if self.connector.pane == ConnectorPane::Orders {
                    let count = self.connector.view.orders.len();
                    if count > 0 {
                        self.connector.order_selected =
                            (self.connector.order_selected + 1).min(count - 1);
                    }
                } else {
                    let count = self.connector.accounts.len();
                    if count > 0 {
                        self.connector.selected = (self.connector.selected + 1).min(count - 1);
                        self.load_connector_detail(backend, tx);
                    }
                }
            }
            KeyCode::Char('k') | KeyCode::Up => {
                if self.connector.pane == ConnectorPane::Orders {
                    self.connector.order_selected = self.connector.order_selected.saturating_sub(1);
                } else {
                    self.connector.selected = self.connector.selected.saturating_sub(1);
                    self.load_connector_detail(backend, tx);
                }
            }
            KeyCode::Char('l') => {
                self.connector.pane = ConnectorPane::Accounts;
                self.connector.doctor = None;
                self.status = "refreshing connector accounts".to_owned();
                self.refresh(backend, tx);
            }
            KeyCode::Char('o') => {
                self.connector.pane = ConnectorPane::Orders;
                if self.connector.view.orders.is_empty() {
                    self.status = "no open orders; fills are below".to_owned();
                }
            }
            KeyCode::Char('a') => self.open_auth(backend, tx),
            KeyCode::Char('d') => self.doctor_selected(backend, tx),
            KeyCode::Char('h') => self.toggle_halt(backend, tx),
            KeyCode::Char('r') => {
                self.connector.doctor = None;
                self.connector.auth = None;
                self.status = "refreshing connectors".to_owned();
                self.refresh(backend, tx);
            }
            KeyCode::Char('c') => self.cancel_selected_order(backend, tx),
            KeyCode::Esc => {
                self.connector.doctor = None;
                self.connector.auth = None;
            }
            KeyCode::Enter => {
                if self.connector.pane == ConnectorPane::Accounts {
                    self.load_connector_detail(backend, tx);
                }
            }
            _ => return false,
        }
        true
    }

    /// Keys of the Download screen; true when the key was used.
    fn download_key(
        &mut self,
        code: KeyCode,
        backend: &Arc<dyn Backend>,
        tx: &Sender<Msg>,
    ) -> bool {
        let dl = &mut self.dl;
        match code {
            KeyCode::Down | KeyCode::Char('j') => dl.field = (dl.field + 1).min(4),
            KeyCode::Up | KeyCode::Char('k') => dl.field = dl.field.saturating_sub(1),
            KeyCode::Right | KeyCode::Char('l') => match dl.field {
                0 => {
                    dl.source = (dl.source + 1) % dl.sources.len().max(1);
                    dl.market = 0;
                }
                1 => dl.market = (dl.market + 1) % dl.markets().len().max(1),
                _ => {}
            },
            KeyCode::Left | KeyCode::Char('h') => match dl.field {
                0 => {
                    dl.source = (dl.source + dl.sources.len().max(1) - 1) % dl.sources.len().max(1);
                    dl.market = 0;
                }
                1 => {
                    let n = dl.markets().len().max(1);
                    dl.market = (dl.market + n - 1) % n;
                }
                _ => {}
            },
            KeyCode::Enter if dl.field >= 2 => self.editing = true,
            KeyCode::Char('g') => match self.dl.argv() {
                Ok(argv) => {
                    let label = format!("download {}", self.dl.id);
                    self.start_job(label, argv, backend, tx);
                    self.screen = Some(Screen::Jobs);
                }
                Err(message) => self.status = message,
            },
            _ => return false,
        }
        true
    }

    /// Keys of the Paper screen: p pause, u resume, s stop, S stop and flatten.
    fn paper_key(&mut self, code: KeyCode, backend: &Arc<dyn Backend>, tx: &Sender<Msg>) -> bool {
        let argv: Vec<&str> = match code {
            KeyCode::Char('p') => vec!["paper", "pause"],
            KeyCode::Char('u') => vec!["paper", "resume"],
            KeyCode::Char('s') => vec!["paper", "stop"],
            KeyCode::Char('S') => vec!["paper", "stop", "--flatten"],
            _ => return false,
        };
        let argv: Vec<String> = argv.into_iter().map(str::to_owned).collect();
        self.status = format!("vth {}", argv.join(" "));
        let backend = Arc::clone(backend);
        let tx = tx.clone();
        thread::spawn(move || {
            let loaded = backend
                .run(&argv)
                .map(|v| Loaded::Paper(Some(v)))
                .unwrap_or_else(Loaded::Failed);
            let _ = tx.send(Msg::Loaded(loaded));
        });
        true
    }

    /// `r` on the Alphas screen: backtest the selected alpha as a job; an identical stored run
    /// is reused. `F` (`rerun`) adds `--rerun`, so it always runs again.
    fn run_selected(&mut self, backend: &Arc<dyn Backend>, tx: &Sender<Msg>, rerun: bool) {
        if self.screen() != Screen::Alphas {
            return;
        }
        let Some(row) = self.selected_row() else {
            return;
        };
        let name = text(row, "name").to_owned();
        let dataset = self
            .datasets
            .first()
            .map(|d| text(d, "id").to_owned())
            .unwrap_or_default();
        let mut argv = vec!["backtest".to_owned(), "-a".to_owned(), name.clone()];
        if !dataset.is_empty() {
            argv.extend(["-d".to_owned(), dataset]);
        }
        let label = if rerun {
            argv.push("--rerun".to_owned());
            format!("backtest {name} --rerun")
        } else {
            format!("backtest {name}")
        };
        self.start_job(label, argv, backend, tx);
    }

    pub fn start_job(
        &mut self,
        label: String,
        argv: Vec<String>,
        backend: &Arc<dyn Backend>,
        tx: &Sender<Msg>,
    ) {
        let id = self.next_job;
        self.next_job += 1;
        let pid: Pid = Arc::new(Mutex::new(None));
        self.jobs.insert(
            0,
            Job {
                id,
                label,
                state: JobState::Running,
                percent: 0.0,
                note: String::new(),
                pid: Arc::clone(&pid),
            },
        );
        self.status = "job started; see the Jobs screen".to_owned();
        let backend = Arc::clone(backend);
        let tx = tx.clone();
        thread::spawn(move || {
            let events = tx.clone();
            let result = backend.stream(&argv, &pid, &mut |event| {
                let _ = events.send(Msg::JobEvent { id, event });
            });
            let _ = tx.send(Msg::JobEnded { id, result });
        });
    }

    fn cancel_latest(&mut self) {
        let index = self.selected[7].min(self.jobs.len().saturating_sub(1));
        let job = if self.screen() == Screen::Jobs {
            self.jobs.get(index)
        } else {
            self.jobs.iter().find(|j| j.state == JobState::Running)
        };
        if let Some(job) = job {
            if job.state == JobState::Running {
                if let Some(handle) = job.pid.lock().ok().and_then(|p| p.clone()) {
                    cancel(&handle);
                    self.status = format!("stopping {}", job.label);
                }
            }
        }
    }

    fn chat_key(&mut self, key: KeyEvent, backend: &Arc<dyn Backend>, tx: &Sender<Msg>) -> bool {
        if self.chat.typing {
            match key.code {
                KeyCode::Esc => self.chat.typing = false,
                KeyCode::Enter => self.send_chat(backend, tx),
                KeyCode::Backspace => {
                    self.chat.input.pop();
                }
                KeyCode::Char(c) => self.chat.input.push(c),
                _ => {}
            }
            return true;
        }
        if self.chat.searching {
            match key.code {
                KeyCode::Esc => {
                    self.chat.searching = false;
                    self.chat.search_query.clear();
                }
                KeyCode::Enter => self.search_chat(backend, tx),
                KeyCode::Backspace => {
                    self.chat.search_query.pop();
                }
                KeyCode::Char(c) => self.chat.search_query.push(c),
                _ => {}
            }
            return true;
        }
        match key.code {
            KeyCode::Char('i') => {
                self.chat.typing = true;
                self.chat.pane = ChatPane::Input;
                true
            }
            KeyCode::Tab => {
                self.chat.pane = match self.chat.pane {
                    ChatPane::Harnesses => ChatPane::Sessions,
                    ChatPane::Sessions => ChatPane::Messages,
                    ChatPane::Messages => ChatPane::Input,
                    ChatPane::Input => ChatPane::Harnesses,
                };
                true
            }
            KeyCode::BackTab => {
                self.chat.pane = match self.chat.pane {
                    ChatPane::Harnesses => ChatPane::Input,
                    ChatPane::Sessions => ChatPane::Harnesses,
                    ChatPane::Messages => ChatPane::Sessions,
                    ChatPane::Input => ChatPane::Messages,
                };
                true
            }
            KeyCode::Char('j') | KeyCode::Down => {
                match self.chat.pane {
                    ChatPane::Harnesses => {
                        if !self.chat.harnesses.is_empty() {
                            self.chat.selected_harness =
                                (self.chat.selected_harness + 1).min(self.chat.harnesses.len() - 1);
                        }
                    }
                    ChatPane::Sessions => {
                        if !self.chat.sessions.is_empty() {
                            self.chat.selected_session =
                                (self.chat.selected_session + 1).min(self.chat.sessions.len() - 1);
                        }
                    }
                    ChatPane::Messages => {
                        if !self.chat.messages.is_empty() {
                            self.chat.message_scroll =
                                (self.chat.message_scroll + 1).min(self.chat.messages.len() - 1);
                        }
                    }
                    ChatPane::Input => {}
                }
                true
            }
            KeyCode::Char('k') | KeyCode::Up => {
                match self.chat.pane {
                    ChatPane::Harnesses => {
                        self.chat.selected_harness = self.chat.selected_harness.saturating_sub(1);
                    }
                    ChatPane::Sessions => {
                        self.chat.selected_session = self.chat.selected_session.saturating_sub(1);
                    }
                    ChatPane::Messages => {
                        self.chat.message_scroll = self.chat.message_scroll.saturating_sub(1);
                    }
                    ChatPane::Input => {}
                }
                true
            }
            KeyCode::Enter => {
                match self.chat.pane {
                    ChatPane::Sessions => self.open_selected_session(backend, tx),
                    ChatPane::Harnesses => {
                        self.chat.choose_harness(self.chat.selected_harness);
                    }
                    ChatPane::Input => self.chat.typing = true,
                    ChatPane::Messages => {}
                }
                true
            }
            KeyCode::Char('n') => {
                self.chat.active_session_id = None;
                self.chat.active_session_title = Some("New Session".to_owned());
                self.chat.messages.clear();
                self.chat.message_scroll = 0;
                self.chat.pane = ChatPane::Input;
                self.chat.typing = true;
                self.status = "new session; type your message".to_owned();
                true
            }
            KeyCode::Char('m') => {
                self.cycle_model(backend, tx, false);
                true
            }
            KeyCode::Char('r') => {
                self.cycle_reasoning(backend, tx, false);
                true
            }
            KeyCode::Char('R') => {
                self.cycle_model(backend, tx, true);
                self.cycle_reasoning(backend, tx, true);
                self.refresh(backend, tx);
                self.status = "refreshing models and reasoning".to_owned();
                true
            }
            KeyCode::Char('/') => {
                self.chat.searching = true;
                self.chat.search_query.clear();
                true
            }
            KeyCode::Char('c') if self.chat.streaming => {
                self.cancel_chat();
                true
            }
            _ => false,
        }
    }

    fn send_chat(&mut self, backend: &Arc<dyn Backend>, tx: &Sender<Msg>) {
        let text = self.chat.input.trim().to_owned();
        if text.is_empty() {
            return;
        }
        self.chat.input.clear();
        self.chat.typing = false;
        self.chat.streaming = true;
        self.chat.stream_buffer.clear();
        self.chat.messages.push(serde_json::json!({
            "role": "user",
            "content": text,
        }));
        self.chat.message_scroll = self.chat.messages.len().saturating_sub(1);

        let mut argv = vec!["chat".to_owned(), "send".to_owned()];
        if let Some(sess_id) = &self.chat.active_session_id {
            argv.push(sess_id.clone());
        } else {
            argv.push("--new".to_owned());
            if let Some(harness) = &self.chat.active_harness {
                argv.extend(["--harness".to_owned(), harness.clone()]);
            }
            if let Some(model) = &self.chat.active_model {
                argv.extend(["--model".to_owned(), model.clone()]);
            }
        }
        if let Some(reasoning) = &self.chat.active_reasoning {
            argv.extend(["--reasoning".to_owned(), reasoning.clone()]);
        }
        argv.push(text);

        let pid = Arc::clone(&self.chat_pid);
        let backend = Arc::clone(backend);
        let tx = tx.clone();
        thread::spawn(move || {
            let event_tx = tx.clone();
            let result = backend.stream(&argv, &pid, &mut |event| {
                if event.get("event").and_then(Value::as_str) == Some("delta") {
                    if let Some(delta) = event.get("text").and_then(Value::as_str) {
                        let _ = event_tx.send(Msg::ChatStreamDelta(delta.to_owned()));
                    }
                }
            });
            let _ = tx.send(Msg::ChatStreamDone(result));
        });
    }

    fn cancel_chat(&mut self) {
        if self.chat.streaming {
            if let Some(handle) = self.chat_pid.lock().ok().and_then(|p| p.clone()) {
                cancel(&handle);
                self.status = "cancelling chat stream...".to_owned();
            }
        }
    }

    fn open_selected_session(&mut self, backend: &Arc<dyn Backend>, tx: &Sender<Msg>) {
        let Some(sess) = self.chat.sessions.get(self.chat.selected_session) else {
            return;
        };
        let id = text(sess, "id").to_owned();
        if id.is_empty() {
            return;
        }
        let backend = Arc::clone(backend);
        let tx = tx.clone();
        thread::spawn(move || {
            let res = backend.run(&["chat".into(), "sessions".into(), "show".into(), id]);
            match res {
                Ok(data) => {
                    let session = data.get("session").cloned().unwrap_or(data.clone());
                    let messages = rows_of(
                        &data
                            .get("messages")
                            .cloned()
                            .unwrap_or(Value::Array(vec![])),
                    );
                    let _ = tx.send(Msg::Loaded(Loaded::ChatSessionDetail { session, messages }));
                }
                Err(e) => {
                    let _ = tx.send(Msg::Loaded(Loaded::Failed(e)));
                }
            }
        });
    }

    fn cycle_model(&mut self, backend: &Arc<dyn Backend>, tx: &Sender<Msg>, refresh: bool) {
        let Some(harness) = self.chat.active_harness.clone() else {
            self.status = self.chat.no_harness().to_owned();
            return;
        };
        let backend = Arc::clone(backend);
        let tx = tx.clone();
        thread::spawn(move || {
            let mut argv = vec!["chat".to_owned(), "models".to_owned(), harness];
            if refresh {
                argv.push("--refresh".to_owned());
            }
            let res = backend.run(&argv);
            match res {
                Ok(data) => {
                    let source = data
                        .get("source")
                        .and_then(Value::as_str)
                        .unwrap_or("static")
                        .to_owned();
                    let items = rows_of(&data);
                    let _ = tx.send(Msg::Loaded(Loaded::ChatModels { items, source }));
                }
                Err(e) => {
                    let _ = tx.send(Msg::Loaded(Loaded::Failed(e)));
                }
            }
        });
    }

    fn cycle_reasoning(&mut self, backend: &Arc<dyn Backend>, tx: &Sender<Msg>, refresh: bool) {
        let Some(harness) = self.chat.active_harness.clone() else {
            self.status = self.chat.no_harness().to_owned();
            return;
        };
        let model = self.chat.active_model.clone();
        let backend = Arc::clone(backend);
        let tx = tx.clone();
        thread::spawn(move || {
            let mut argv = vec!["chat".to_owned(), "reasoning".to_owned(), harness];
            if let Some(m) = model {
                argv.extend(["--model".to_owned(), m]);
            }
            if refresh {
                argv.push("--refresh".to_owned());
            }
            let res = backend.run(&argv);
            match res {
                Ok(data) => {
                    let source = data
                        .get("source")
                        .and_then(Value::as_str)
                        .unwrap_or("static")
                        .to_owned();
                    let items = rows_of(&data);
                    let _ = tx.send(Msg::Loaded(Loaded::ChatReasoning { items, source }));
                }
                Err(e) => {
                    let _ = tx.send(Msg::Loaded(Loaded::Failed(e)));
                }
            }
        });
    }

    fn search_chat(&mut self, backend: &Arc<dyn Backend>, tx: &Sender<Msg>) {
        let query = self.chat.search_query.trim().to_owned();
        self.chat.searching = false;
        if query.is_empty() {
            return;
        }
        let backend = Arc::clone(backend);
        let tx = tx.clone();
        thread::spawn(move || {
            let argv = vec!["chat".to_owned(), "search".to_owned(), query];
            let loaded = match backend.run(&argv) {
                Ok(data) => Loaded::ChatSearchResults(rows_of(&data)),
                Err(e) => Loaded::Failed(e),
            };
            let _ = tx.send(Msg::Loaded(loaded));
        });
    }
}

/// The `items` list of a command's data (or the data itself when it is a list).
pub fn rows_of(data: &Value) -> Vec<Value> {
    data.get("items")
        .and_then(Value::as_array)
        .or_else(|| data.as_array())
        .cloned()
        .unwrap_or_default()
}

/// A small summary object for the tests.
#[cfg(test)]
pub fn summary(app: &App) -> Value {
    json!({
        "alphas": app.library.len(),
        "runs": app.runs.len(),
        "datasets": app.datasets.len(),
    })
}

/// The notice of a finished job whose result reused a stored run: read from the result's own
/// `reused` and `run_id` fields, never from log text.
pub fn reuse_note(data: &Value) -> Option<String> {
    if data.get("reused").and_then(Value::as_bool) != Some(true) {
        return None;
    }
    let id = data
        .get("run_id")
        .and_then(Value::as_str)
        .filter(|id| !id.is_empty())?;
    Some(format!(
        "reused stored run {id} (identical inputs; F runs it again)"
    ))
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::backend::Backend;
    use crate::ui;
    use ratatui::backend::TestBackend;
    use ratatui::crossterm::event::KeyEventKind;
    use ratatui::Terminal;
    use std::sync::mpsc;

    fn fake_account_view() -> Value {
        json!({
            "key": "fake:main",
            "connector": "fake",
            "account": "main",
            "environment": "SANDBOX",
            "version": 1,
            "fields": [
                {"name": "api_key", "present": true, "secret": true, "required": true, "fingerprint": null, "source": "store"},
                {"name": "api_secret", "present": false, "secret": true, "required": true, "fingerprint": null, "source": null}
            ],
            "session": {"present": true, "expires_at": "2026-12-24T10:00:00Z"},
            "pending": null,
            "authenticated_at": null,
            "live_enabled": false,
            "max_order_value": "1000.00",
            "max_orders_per_day": null,
            "max_notional_per_day": null,
            "created_at": "2026-11-24T10:00:00Z",
            "updated_at": "2026-11-24T10:00:00Z",
            "halted": false
        })
    }

    fn fake_descriptor() -> Value {
        json!({
            "id": "fake",
            "name": "Fake",
            "version": "1.0",
            "description": "An in-memory connector for tests.",
            "fields": [
                {"name": "api_key", "label": "API key", "kind": "password", "required": true,
                 "secret": true, "help": "", "placeholder": "key", "default": null, "options": []},
                {"name": "api_secret", "label": "API secret", "kind": "password", "required": true,
                 "secret": true, "help": "", "placeholder": "secret", "default": null, "options": []}
            ],
            "auth_steps": [{
                "id": "credentials",
                "kind": "credentials",
                "title": "Credentials",
                "description": "The venue's API key and secret.",
                "fields": [
                    {"name": "api_key", "label": "API key", "kind": "password", "required": true,
                     "secret": true, "help": "", "placeholder": "key", "default": null, "options": []},
                    {"name": "api_secret", "label": "API secret", "kind": "password", "required": true,
                     "secret": true, "help": "", "placeholder": "secret", "default": null, "options": []}
                ],
                "expires_at": null,
                "hint": "Create a read-trade key at the venue."
            }],
            "capabilities": {
                "markets": ["spot"],
                "order_types": ["MARKET", "LIMIT"],
                "tifs": ["DAY"],
                "environments": ["SANDBOX"],
                "supports_cancel": true,
                "supports_partial_fill": true,
                "supports_stream": false,
                "instrument_source": "static",
                "notes": ""
            }
        })
    }

    /// A backend that answers from fixed JSON, so the screens are tested without vth.
    struct Fake;

    impl Backend for Fake {
        fn run_with_input(&self, argv: &[String], input: Option<&str>) -> Result<Value, String> {
            let words: Vec<&str> = argv.iter().map(String::as_str).collect();
            Ok(match words.as_slice() {
                ["version"] => json!({"version": "9.9"}),
                ["alphas", "library"] => json!({"items": [
                    {"name": "momo", "succeeded": 2, "metrics": {"total_return": 0.12, "sharpe_ratio": 1.5, "max_drawdown": -0.1}},
                    {"name": "reversion", "succeeded": 0, "metrics": null}
                ]}),
                ["runs", "list", ..] => json!({"items": [
                    {"id": "r_1", "alpha": "momo", "dataset": "d1", "state": "succeeded", "metrics": {"total_return": -0.05, "sharpe_ratio": -0.4}}
                ]}),
                ["runs", "show", _] => {
                    json!({"run": {"id": "r_1", "alpha": "momo", "dataset": "d1", "profile": "p", "state": "succeeded", "metrics": {"total_return": -0.05, "trades": 12.0}}})
                }
                ["runs", "series", ..] => {
                    json!({"datetime": ["a", "b", "c"], "equity": [100.0, 110.0, 105.0]})
                }
                ["data", "list"] => {
                    json!({"items": [{"id": "d1", "rows": 100, "symbols": ["A", "B"], "interval": "1d", "start": "2024-01-01T00:00:00Z", "end": "2024-02-01T00:00:00Z"}]})
                }
                ["data", "preview", ..] => {
                    json!({"columns": ["symbol", "close"], "rows": [["A", 1.5]]})
                }
                ["alphas", "source", name] => {
                    json!({"name": name, "source": "def momo(df):\n    return df"})
                }
                ["sources", "list"] => json!({"items": [
                    {"id": "dnse", "markets": [{"id": "hose"}, {"id": "futures"}]},
                    {"id": "binance", "markets": [{"id": "spot-usdt"}]}
                ]}),
                ["paper", "pause"] => {
                    json!({"session": {"id": "p_1"}, "control_state": "paused", "positions": []})
                }
                ["paper", "status"] => {
                    json!({"session": {"id": "p_1", "alpha": "momo", "feed": "dataset:d1", "profile": "binance_spot"}, "control_state": "running", "last_bar": "2024-01-02T00:00:00Z", "equity": 10100.0, "cash": 50.0, "drawdown": -0.01, "positions": [{"symbol": "A", "qty": 2.0, "avg_price": 10.0, "market_value": 21.0}]})
                }
                ["chat", "harnesses"] => {
                    json!({"default_harness": "agy", "default_hint": null, "items": [
                        {
                            "name": "agy",
                            "display_name": "Antigravity",
                            "status": "ready",
                            "detected": true,
                            "path": "/bin/agy",
                            "version": "1.0",
                            "enabled": true,
                            "default_model": "gemini-3.8-flash-low",
                            "extra_args": []
                        }
                    ]})
                }
                ["chat", "sessions", "list", ..] => json!({"items": [
                    {
                        "id": "s_1",
                        "title": "Alpha Research Chat",
                        "harness": "agy",
                        "model": "gemini-3.8-flash-low",
                        "created_at": "2026-11-21T10:00:00Z",
                        "updated_at": "2026-11-21T10:05:00Z",
                        "message_count": 2
                    }
                ]}),
                ["chat", "sessions", "show", _] => json!({
                    "session": {
                        "id": "s_1",
                        "title": "Alpha Research Chat",
                        "harness": "agy",
                        "model": "gemini-3.8-flash-low"
                    },
                    "messages": [
                        {"id": "m_1", "role": "user", "content": "How to create momentum alpha?"},
                        {"id": "m_2", "role": "assistant", "content": "You can use the ta operators."}
                    ]
                }),
                ["chat", "sessions", "new", ..] => json!({
                    "id": "s_2",
                    "title": "New Chat",
                    "harness": "agy",
                    "model": "gemini-3.8-flash-low"
                }),
                ["chat", "models", ..] => json!({
                    "harness": "agy",
                    "source": "live",
                    "items": [
                        {"id": "gemini-3.8-flash-low", "name": "Flash Low", "is_default": true},
                        {"id": "gemini-3.8-flash-high", "name": "Flash High", "is_default": false}
                    ]
                }),
                ["chat", "reasoning", ..] => json!({
                    "harness": "agy",
                    "source": "live",
                    "items": ["low", "high"]
                }),
                ["chat", "search", _, ..] => json!({
                    "query": "momentum",
                    "items": [
                        {
                            "id": "s_1",
                            "title": "Alpha Research Chat",
                            "snippet": "momentum alpha"
                        }
                    ]
                }),
                ["connectors", "accounts"] => json!({"accounts": [fake_account_view()]}),
                ["connectors", "list"] => json!({"connectors": [fake_descriptor()]}),
                ["connectors", "show", _] => fake_descriptor(),
                ["connectors", "account", _] => json!({
                    "key": "fake:main",
                    "account_id": "main",
                    "environment": "SANDBOX",
                    "currency": "USDT",
                    "cash": "1000.00",
                    "equity": "1100.00",
                    "buying_power": "900.00",
                    "at": "2026-11-24T10:00:00Z",
                    "positions": [{
                        "symbol": "BTCUSDT",
                        "qty": "0.01",
                        "avg_price": "30000.00",
                        "market_price": null,
                        "market_value": null
                    }]
                }),
                ["connectors", "orders", _] => json!({
                    "key": "fake:main",
                    "open_orders": [{
                        "client_order_id": "c1",
                        "venue_order_id": "v1",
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
                    }],
                    "history": []
                }),
                ["connectors", "fills", _] => json!({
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
                    "cursor": "next-page"
                }),
                ["connectors", "doctor", _] => json!({
                    "key": "fake:main",
                    "ok": false,
                    "checks": [
                        {
                            "name": "fields",
                            "ok": true,
                            "detail": "every required field is present",
                            "fix": ""
                        },
                        {
                            "name": "live_guard",
                            "ok": false,
                            "detail": "max_order_value is missing",
                            "fix": "vth connectors enable fake:main --max-order-value 1000"
                        }
                    ]
                }),
                ["connectors", "auth", ..] => {
                    if input.is_none() || !words.contains(&"--fields-file") || !words.contains(&"-")
                    {
                        return Err("auth must pass --fields-file - and write stdin".to_owned());
                    }
                    json!({
                        "key": "fake:main",
                        "authenticated": true,
                        "step": null,
                        "account": fake_account_view()
                    })
                }
                ["connectors", action @ ("halt" | "resume" | "cancel"), ..] => json!({
                    "action": action,
                    "key": "fake:main",
                    "account": fake_account_view(),
                    "removed": false,
                    "canceled": *action == "cancel",
                    "client_order_id": if *action == "cancel" { "c1" } else { "" }
                }),
                _ => return Err(format!("unexpected {words:?}")),
            })
        }

        fn stream(
            &self,
            argv: &[String],
            _pid: &Pid,
            on_event: &mut dyn FnMut(Value),
        ) -> Result<Value, String> {
            let words: Vec<&str> = argv.iter().map(String::as_str).collect();
            if words.len() >= 2 && words[0] == "chat" && words[1] == "send" {
                let text = if words.contains(&"--reasoning") {
                    "Hello world with reasoning!"
                } else {
                    "Hello world!"
                };
                on_event(json!({"event": "delta", "text": text}));
                return Ok(json!({
                    "session": {"id": "s_1", "title": "Chat"},
                    "message": {"id": "m_3", "role": "assistant", "content": text},
                    "conversation_id": "c_1"
                }));
            }
            on_event(json!({"event": "progress", "percent": 50.0, "label": "half"}));
            if words.first() == Some(&"backtest") {
                // a stored run with identical inputs is reused unless --rerun is given
                return Ok(if words.contains(&"--rerun") {
                    json!({"run_id": "r_10"})
                } else {
                    json!({"run_id": "r_9", "reused": true})
                });
            }
            Ok(json!({"run_id": "r_9"}))
        }
    }

    fn key(code: KeyCode) -> Msg {
        let mut event = KeyEvent::new(code, KeyModifiers::NONE);
        event.kind = KeyEventKind::Press;
        Msg::Key(event)
    }

    /// Feeds `keys` and every message the backend calls send back, then returns the app.
    fn session(keys: &[KeyCode]) -> App {
        let backend: Arc<dyn Backend> = Arc::new(Fake);
        let (tx, rx) = mpsc::channel();
        let mut app = App::new();
        app.refresh(&backend, &tx);
        let settle = |app: &mut App| {
            while let Ok(msg) = rx.recv_timeout(std::time::Duration::from_millis(150)) {
                app.update(msg, &backend, &tx);
            }
        };
        settle(&mut app);
        for code in keys {
            app.update(key(*code), &backend, &tx);
            settle(&mut app);
        }
        app
    }

    fn screen_text(app: &App) -> String {
        let mut terminal = Terminal::new(TestBackend::new(110, 30)).unwrap();
        terminal.draw(|f| ui::draw(f, app)).unwrap();
        let buffer = terminal.backend().buffer();
        let mut out = String::new();
        for y in 0..buffer.area.height {
            for x in 0..buffer.area.width {
                out.push_str(buffer[(x, y)].symbol());
            }
            out.push('\n');
        }
        out
    }

    #[test]
    fn the_overview_shows_counts_and_the_best_alpha() {
        let app = session(&[]);
        let screen = screen_text(&app);
        assert!(screen.contains("Vector Trading Harness 9.9"), "{screen}");
        assert!(
            screen.contains("Best by Sharpe") && screen.contains("momo"),
            "{screen}"
        );
        assert_eq!(
            summary(&app),
            json!({"alphas": 2, "runs": 1, "datasets": 1})
        );
    }

    #[test]
    fn tab_and_numbers_switch_screens_and_load_their_data() {
        let app = session(&[KeyCode::Tab]);
        assert_eq!(app.screen(), Screen::Alphas);
        assert!(screen_text(&app).contains("reversion"));
        let app = session(&[KeyCode::Char('4')]);
        assert_eq!(app.screen(), Screen::Datasets);
        assert!(screen_text(&app).contains("d1"));
        let app = session(&[KeyCode::BackTab]);
        assert_eq!(
            app.screen(),
            Screen::Chat,
            "Shift-Tab from the first screen wraps"
        );
    }

    #[test]
    fn the_selection_moves_inside_the_list_and_the_filter_narrows_it() {
        let app = session(&[
            KeyCode::Char('2'),
            KeyCode::Char('j'),
            KeyCode::Char('j'),
            KeyCode::Char('j'),
        ]);
        assert_eq!(app.selected[1], 1, "stops at the last row");
        let app = session(&[
            KeyCode::Char('2'),
            KeyCode::Char('/'),
            KeyCode::Char('r'),
            KeyCode::Char('e'),
            KeyCode::Enter,
        ]);
        let names: Vec<&str> = app.visible().iter().map(|r| text(r, "name")).collect();
        assert_eq!(names, vec!["reversion"]);
    }

    #[test]
    fn enter_opens_a_run_with_its_equity_and_metrics_and_escape_closes_it() {
        let app = session(&[KeyCode::Char('3'), KeyCode::Enter]);
        let screen = screen_text(&app);
        assert!(
            screen.contains("Equity (3 points)") && screen.contains("total_return"),
            "{screen}"
        );
        let app = session(&[KeyCode::Char('3'), KeyCode::Enter, KeyCode::Esc]);
        assert!(app.run_detail.is_none());
    }

    #[test]
    fn a_dataset_opens_as_a_preview() {
        let app = session(&[KeyCode::Char('4'), KeyCode::Enter]);
        let screen = screen_text(&app);
        assert!(
            screen.contains("symbol") && screen.contains("1.5"),
            "{screen}"
        );
    }

    #[test]
    fn the_paper_screen_shows_the_session_and_positions() {
        let app = session(&[KeyCode::Char('5')]);
        let screen = screen_text(&app);
        assert!(
            screen.contains("p_1") && screen.contains("running") && screen.contains("Positions"),
            "{screen}"
        );
    }

    #[test]
    fn the_connectors_screen_lists_accounts_and_shows_the_snapshot() {
        let app = session(&[KeyCode::Char('6')]);
        assert_eq!(app.screen(), Screen::Connectors);
        assert_eq!(app.connector.accounts.len(), 1);
        let screen = screen_text(&app);
        assert!(screen.contains("fake:main"), "{screen}");
        assert!(screen.contains("1000.00"), "{screen}");
        assert!(screen.contains("BTCUSDT"), "{screen}");
        assert!(screen.contains("Open orders"), "{screen}");
        assert!(screen.contains("c1"), "{screen}");
        assert!(screen.contains("Recent fills"), "{screen}");
    }

    #[test]
    fn a_opens_the_auth_step_form_and_never_shows_the_typed_secret() {
        let keys = [
            KeyCode::Char('6'),
            KeyCode::Char('a'),
            KeyCode::Char('h'),
            KeyCode::Char('u'),
            KeyCode::Char('n'),
            KeyCode::Char('t'),
            KeyCode::Char('e'),
            KeyCode::Char('r'),
            KeyCode::Char('2'),
        ];
        let app = session(&keys);
        let form = app.connector.auth.as_ref().expect("the auth form is open");
        assert_eq!(form.step_id, "credentials");
        assert_eq!(form.fields[0].value, "hunter2");
        let screen = screen_text(&app);
        assert!(screen.contains("API key"), "{screen}");
        assert!(
            !screen.contains("hunter2"),
            "the secret is masked: {screen}"
        );
    }

    #[test]
    fn the_auth_form_posts_one_step_and_closes_on_success() {
        let keys = [
            KeyCode::Char('6'),
            KeyCode::Char('a'),
            KeyCode::Char('k'),
            KeyCode::Tab,
            KeyCode::Char('s'),
            KeyCode::Enter,
        ];
        let app = session(&keys);
        assert!(app.connector.auth.is_none());
        assert!(
            app.connector.note.contains("authenticated"),
            "{}",
            app.connector.note
        );
    }

    #[test]
    fn d_shows_the_doctor_checks_with_their_fix_line() {
        let app = session(&[KeyCode::Char('6'), KeyCode::Char('d')]);
        let screen = screen_text(&app);
        assert!(screen.contains("Doctor"), "{screen}");
        assert!(screen.contains("live_guard"), "{screen}");
        assert!(screen.contains("Fix: vth connectors enable"), "{screen}");
    }

    #[test]
    fn c_on_the_orders_pane_cancels_the_selected_order() {
        let app = session(&[KeyCode::Char('6'), KeyCode::Char('o'), KeyCode::Char('c')]);
        assert_eq!(app.connector.pane, ConnectorPane::Orders);
        assert!(
            app.connector.note.contains("cancel requested"),
            "{}",
            app.connector.note
        );
    }

    #[test]
    fn r_on_an_alpha_starts_a_job_that_finishes() {
        let app = session(&[KeyCode::Char('2'), KeyCode::Char('r'), KeyCode::Char('8')]);
        assert_eq!(app.jobs.len(), 1);
        assert_eq!(app.jobs[0].state, JobState::Done);
        assert!(screen_text(&app).contains("backtest momo"));
    }

    #[test]
    fn r_reuses_an_identical_run_and_the_job_names_the_stored_run() {
        let app = session(&[KeyCode::Char('2'), KeyCode::Char('r'), KeyCode::Char('8')]);
        assert_eq!(app.jobs[0].state, JobState::Done);
        assert!(
            app.jobs[0].note.contains("reused stored run r_9"),
            "{}",
            app.jobs[0].note
        );
        assert!(
            app.status.contains("reused stored run r_9"),
            "{}",
            app.status
        );
        assert!(screen_text(&app).contains("reused stored run r_9"));
    }

    #[test]
    fn capital_f_runs_the_backtest_again_with_rerun() {
        let app = session(&[KeyCode::Char('2'), KeyCode::Char('F'), KeyCode::Char('8')]);
        assert_eq!(app.jobs.len(), 1);
        assert_eq!(app.jobs[0].state, JobState::Done);
        assert!(
            app.jobs[0].label.contains("--rerun"),
            "{}",
            app.jobs[0].label
        );
        assert_eq!(app.jobs[0].note, "new run r_10");
        assert!(!screen_text(&app).contains("reused"));
    }

    #[test]
    fn capital_f_outside_the_alphas_screen_starts_nothing() {
        let app = session(&[KeyCode::Char('1'), KeyCode::Char('F')]);
        assert!(app.jobs.is_empty());
    }

    #[test]
    fn reuse_note_reads_only_the_structured_field() {
        let reused = json!({"run_id": "r_1", "reused": true});
        assert_eq!(
            reuse_note(&reused).as_deref(),
            Some("reused stored run r_1 (identical inputs; F runs it again)")
        );
        assert_eq!(reuse_note(&json!({"run_id": "r_1"})), None);
        assert_eq!(
            reuse_note(&json!({"run_id": "r_1", "reused": "true"})),
            None
        );
        assert_eq!(reuse_note(&json!({"reused": true})), None);
        assert_eq!(reuse_note(&json!({"log": "reused run r_1"})), None);
    }

    #[test]
    fn the_alphas_title_and_the_help_name_the_rerun_key() {
        let app = session(&[KeyCode::Char('2')]);
        assert!(screen_text(&app).contains("F = run again"));
        let app = session(&[KeyCode::Char('?')]);
        assert!(screen_text(&app).contains("--rerun"));
    }

    #[test]
    fn help_opens_and_any_key_closes_it_and_q_quits() {
        let app = session(&[KeyCode::Char('?')]);
        assert!(screen_text(&app).contains("Keys"));
        let app = session(&[KeyCode::Char('?'), KeyCode::Char('x')]);
        assert!(!app.help);
        assert!(session(&[KeyCode::Char('q')]).quit);
    }

    #[test]
    fn enter_on_an_alpha_shows_its_source_and_escape_closes_it() {
        let app = session(&[KeyCode::Char('2'), KeyCode::Enter]);
        let screen = screen_text(&app);
        assert!(
            screen.contains("momo.py") && screen.contains("return df"),
            "{screen}"
        );
        let app = session(&[KeyCode::Char('2'), KeyCode::Enter, KeyCode::Esc]);
        assert!(app.source_view.is_none());
    }

    #[test]
    fn paper_keys_run_the_control_commands() {
        let app = session(&[KeyCode::Char('5'), KeyCode::Char('p')]);
        assert!(screen_text(&app).contains("paused"));
    }

    #[test]
    fn the_download_form_builds_the_command_and_starts_a_job() {
        let app = session(&[KeyCode::Char('7')]);
        assert_eq!(app.dl.source_id(), "dnse");
        let keys = [
            KeyCode::Char('7'),
            KeyCode::Char('l'), // source: binance
            KeyCode::Char('j'), // market field
            KeyCode::Char('j'), // symbols
            KeyCode::Enter,
            KeyCode::Char('B'),
            KeyCode::Char('T'),
            KeyCode::Char('C'),
            KeyCode::Enter,
            KeyCode::Char('j'), // id
            KeyCode::Enter,
            KeyCode::Char('b'),
            KeyCode::Enter,
        ];
        let app = session(&keys);
        let argv = app.dl.argv().unwrap();
        assert_eq!(
            &argv[2..8],
            [
                "--source",
                "binance",
                "--market",
                "spot-usdt",
                "--symbols",
                "BTC"
            ]
        );
        let app = session(&[keys.as_slice(), &[KeyCode::Char('g')]].concat());
        assert_eq!(app.screen(), Screen::Jobs);
        assert_eq!(app.jobs.len(), 1);
        assert!(app.jobs[0].label.contains("download b"));
    }

    #[test]
    fn an_incomplete_download_form_says_what_is_missing() {
        let app = session(&[KeyCode::Char('7'), KeyCode::Char('g')]);
        assert!(app.status.contains("symbol"), "{}", app.status);
        assert!(app.jobs.is_empty());
    }

    #[test]
    fn a_quit_message_ends_the_loop() {
        let backend: Arc<dyn Backend> = Arc::new(Fake);
        let (tx, _rx) = mpsc::channel();
        let mut app = App::new();
        app.update(Msg::Quit, &backend, &tx);
        assert!(app.quit);
    }

    #[test]
    fn chat_screen_loads_harnesses_and_sessions() {
        let app = session(&[KeyCode::Char('9')]);
        assert_eq!(app.screen(), Screen::Chat);
        let screen = screen_text(&app);
        assert!(
            screen.contains("agy") && screen.contains("Alpha Research Chat"),
            "{screen}"
        );
        assert_eq!(app.chat.harnesses.len(), 1);
        assert_eq!(app.chat.sessions.len(), 1);
    }

    /// The chat screen after vth answered `chat harnesses` with `default` and `hint`.
    fn chat_with(names: &[&str], default: Option<&str>, hint: Option<&str>) -> App {
        let backend: Arc<dyn Backend> = Arc::new(Fake);
        let (tx, _rx) = mpsc::channel();
        let mut app = App::new();
        app.screen = Some(Screen::Chat);
        let rows = names
            .iter()
            .map(|name| json!({"name": name, "default_model": format!("{name}-model")}))
            .collect();
        let loaded = Loaded::ChatHarnesses {
            rows,
            default: default.map(str::to_owned),
            hint: hint.map(str::to_owned),
        };
        app.update(Msg::Loaded(loaded), &backend, &tx);
        app
    }

    #[test]
    fn the_chat_starts_with_the_harness_that_vth_reports_and_not_with_the_first_row() {
        let app = chat_with(&["claude", "codex"], Some("codex"), None);
        assert_eq!(app.chat.active_harness.as_deref(), Some("codex"));
        assert_eq!(app.chat.active_model.as_deref(), Some("codex-model"));
        assert_eq!(app.chat.selected_harness, 1);
        // A saved default whose plugin is missing has no row. It is not exchanged for another one.
        let app = chat_with(&["codex"], Some("claude"), None);
        assert_eq!(app.chat.active_harness.as_deref(), Some("claude"));
        assert_eq!(app.chat.active_model, None);
    }

    #[test]
    fn without_a_harness_the_chat_says_what_to_install_and_names_none() {
        let hint = "No chat harness is installed. Run: vth plugins install --starter chat";
        let mut app = chat_with(&[], None, Some(hint));
        assert_eq!(app.chat.active_harness, None);
        let screen = screen_text(&app);
        assert!(screen.contains(hint), "{screen}");
        assert!(!screen.contains("agy"), "{screen}");
        let backend: Arc<dyn Backend> = Arc::new(Fake);
        let (tx, rx) = mpsc::channel();
        for code in ['m', 'r'] {
            app.status.clear();
            app.update(key(KeyCode::Char(code)), &backend, &tx);
            assert_eq!(app.status, hint);
        }
        let wait = std::time::Duration::from_millis(150);
        assert!(rx.recv_timeout(wait).is_err(), "no harness was asked");
    }

    #[test]
    fn chat_tab_cycles_focus_between_panes() {
        let app = session(&[KeyCode::Char('9')]);
        assert_eq!(app.chat.pane, ChatPane::Sessions);
        let app = session(&[KeyCode::Char('9'), KeyCode::Tab]);
        assert_eq!(app.chat.pane, ChatPane::Messages);
        let app = session(&[KeyCode::Char('9'), KeyCode::Tab, KeyCode::Tab]);
        assert_eq!(app.chat.pane, ChatPane::Input);
        let app = session(&[KeyCode::Char('9'), KeyCode::Tab, KeyCode::Tab, KeyCode::Tab]);
        assert_eq!(app.chat.pane, ChatPane::Harnesses);
        let app = session(&[
            KeyCode::Char('9'),
            KeyCode::Tab,
            KeyCode::Tab,
            KeyCode::Tab,
            KeyCode::Tab,
        ]);
        assert_eq!(app.chat.pane, ChatPane::Sessions);
    }

    #[test]
    fn chat_enter_on_session_opens_history() {
        let app = session(&[KeyCode::Char('9'), KeyCode::Enter]);
        let screen = screen_text(&app);
        assert!(
            screen.contains("How to create momentum alpha?") && screen.contains("ta operators"),
            "{screen}"
        );
        assert_eq!(app.chat.messages.len(), 2);
    }

    #[test]
    fn chat_typing_and_sending_dispatches_chat_send_and_accumulates_stream() {
        let keys = [
            KeyCode::Char('9'),
            KeyCode::Char('i'),
            KeyCode::Char('h'),
            KeyCode::Char('i'),
            KeyCode::Enter,
        ];
        let app = session(&keys);
        let screen = screen_text(&app);
        assert!(screen.contains("Hello world!"), "{screen}");
        assert!(app.chat.messages.iter().any(|m| text(m, "content") == "hi"));
        assert!(app
            .chat
            .messages
            .iter()
            .any(|m| text(m, "content") == "Hello world!"));
    }

    #[test]
    fn chat_cancel_stream() {
        let mut app = App::new();
        app.chat.streaming = true;
        let cancel_file =
            std::env::temp_dir().join(format!("vt-test-cancel-{}", std::process::id()));
        if let Ok(mut slot) = app.chat_pid.lock() {
            *slot = Some(crate::backend::Handle {
                pid: std::process::id(),
                cancel_file: cancel_file.clone(),
            });
        }
        app.cancel_chat();
        assert!(cancel_file.exists());
        let _ = std::fs::remove_file(cancel_file);
        assert!(app.status.contains("cancelling"));
    }

    #[test]
    fn chat_cycle_model_shows_source() {
        let app = session(&[KeyCode::Char('9'), KeyCode::Char('m')]);
        assert_eq!(app.screen(), Screen::Chat);
        assert_eq!(
            app.chat.active_model.as_deref(),
            Some("gemini-3.8-flash-high")
        );
        assert_eq!(app.chat.active_model_source.as_deref(), Some("live"));
        assert!(app.status.contains("model: gemini-3.8-flash-high (live)"));
        let screen = screen_text(&app);
        assert!(screen.contains("gemini-3.8-flash-high (live)"), "{screen}");
    }

    #[test]
    fn chat_cycle_reasoning_shows_source() {
        let app = session(&[KeyCode::Char('9'), KeyCode::Char('r')]);
        assert_eq!(app.screen(), Screen::Chat);
        assert_eq!(app.chat.active_reasoning.as_deref(), Some("low"));
        assert_eq!(app.chat.active_reasoning_source.as_deref(), Some("live"));
        assert!(app.status.contains("reasoning: low (live)"));
        let screen = screen_text(&app);
        assert!(screen.contains("reasoning: low (live)"), "{screen}");
    }

    #[test]
    fn chat_refresh_models_and_reasoning() {
        let app = session(&[KeyCode::Char('9'), KeyCode::Char('R')]);
        assert_eq!(app.screen(), Screen::Chat);
        assert_eq!(app.chat.active_model_source.as_deref(), Some("live"));
        assert_eq!(app.chat.active_reasoning_source.as_deref(), Some("live"));
    }

    #[test]
    fn chat_send_passes_reasoning_when_set() {
        let keys = [
            KeyCode::Char('9'),
            KeyCode::Char('r'),
            KeyCode::Char('i'),
            KeyCode::Char('h'),
            KeyCode::Char('i'),
            KeyCode::Enter,
        ];
        let app = session(&keys);
        let screen = screen_text(&app);
        assert!(screen.contains("Hello world with reasoning!"), "{screen}");
    }
}
