//! The state of the terminal UI and what each key does. No drawing and no I/O here except
//! starting backend calls on threads; the result of every call comes back as a [`Msg`].

use std::sync::mpsc::Sender;
use std::sync::{Arc, Mutex};
use std::thread;

use ratatui::crossterm::event::{KeyCode, KeyEvent, KeyModifiers};
#[cfg(test)]
use serde_json::json;
use serde_json::Value;

use crate::backend::{cancel, Backend, Pid};

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum Screen {
    Overview,
    Alphas,
    Runs,
    Datasets,
    Paper,
    Download,
    Jobs,
}

pub const SCREENS: [(Screen, &str); 7] = [
    (Screen::Overview, "Overview"),
    (Screen::Alphas, "Alphas"),
    (Screen::Runs, "Runs"),
    (Screen::Datasets, "Datasets"),
    (Screen::Paper, "Paper"),
    (Screen::Download, "Download"),
    (Screen::Jobs, "Jobs"),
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
    Source { name: String, text: String },
    RunDetail { run: Value, equity: Value },
    Preview { id: String, data: Value },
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

    /// The `pbt data download` arguments, or what is missing.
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
    pub selected: [usize; 7],
    pub source_view: Option<(String, String)>,
    pub source_scroll: u16,
    pub dl: DownloadForm,
    pub editing: bool,
    pub run_detail: Option<(Value, Value)>,
    pub preview: Option<(String, Value)>,
    pub jobs: Vec<Job>,
    pub status: String,
    pub quit: bool,
    next_job: usize,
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
            Screen::Download => call(vec!["sources", "list"], |v| Loaded::Sources(rows_of(&v))),
            Screen::Jobs => {}
        }
    }

    pub fn update(&mut self, msg: Msg, backend: &Arc<dyn Backend>, tx: &Sender<Msg>) {
        match msg {
            Msg::Key(key) => self.key(key, backend, tx),
            Msg::Tick => {}
            Msg::Quit => self.quit = true,
            Msg::Loaded(loaded) => self.loaded(loaded),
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
                        Ok(_) => {
                            job.state = JobState::Done;
                            job.percent = 100.0;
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
                            JobState::Done => "done".to_owned(),
                            JobState::Cancelled => "cancelled".to_owned(),
                            _ => job.note.clone(),
                        }
                    );
                }
                self.refresh(backend, tx);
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
            Loaded::Failed(message) => self.status = message,
        }
    }

    fn goto(&mut self, screen: Screen, backend: &Arc<dyn Backend>, tx: &Sender<Msg>) {
        self.screen = Some(screen);
        self.filter.clear();
        self.run_detail = None;
        self.preview = None;
        self.source_view = None;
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
        if self.screen() == Screen::Download && self.download_key(key.code, backend, tx) {
            return;
        }
        if self.screen() == Screen::Paper && self.paper_key(key.code, backend, tx) {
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
            KeyCode::Char(d @ '1'..='7') => {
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
            KeyCode::Char('r') => self.run_selected(backend, tx),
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
        self.status = format!("pbt {}", argv.join(" "));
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

    /// `r` on the Alphas screen: backtest the selected alpha as a job.
    fn run_selected(&mut self, backend: &Arc<dyn Backend>, tx: &Sender<Msg>) {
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
        self.start_job(format!("backtest {name}"), argv, backend, tx);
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
        let index = self.selected[6].min(self.jobs.len().saturating_sub(1));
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

#[cfg(test)]
mod tests {
    use super::*;
    use crate::backend::Backend;
    use crate::ui;
    use ratatui::backend::TestBackend;
    use ratatui::crossterm::event::KeyEventKind;
    use ratatui::Terminal;
    use std::sync::mpsc;

    /// A backend that answers from fixed JSON, so the screens are tested without pbt.
    struct Fake;

    impl Backend for Fake {
        fn run(&self, argv: &[String]) -> Result<Value, String> {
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
                _ => return Err(format!("unexpected {words:?}")),
            })
        }

        fn stream(
            &self,
            _argv: &[String],
            _pid: &Pid,
            on_event: &mut dyn FnMut(Value),
        ) -> Result<Value, String> {
            on_event(json!({"event": "progress", "percent": 50.0, "label": "half"}));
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
                let (tx2, _rx2) = mpsc::channel();
                app.update(msg, &backend, &tx2);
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
        assert!(screen.contains("VectorTrading 9.9"), "{screen}");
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
            Screen::Jobs,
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
    fn r_on_an_alpha_starts_a_job_that_finishes() {
        let app = session(&[KeyCode::Char('2'), KeyCode::Char('r'), KeyCode::Char('7')]);
        assert_eq!(app.jobs.len(), 1);
        assert_eq!(app.jobs[0].state, JobState::Done);
        assert!(screen_text(&app).contains("backtest momo"));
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
        let app = session(&[KeyCode::Char('6')]);
        assert_eq!(app.dl.source_id(), "dnse");
        let keys = [
            KeyCode::Char('6'),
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
        let app = session(&[KeyCode::Char('6'), KeyCode::Char('g')]);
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
}
