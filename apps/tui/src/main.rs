//! `pbt-tui`: a terminal UI for VectorTrading. It runs `pbt` commands and draws their JSON.

mod app;
mod backend;
mod ui;

use std::path::PathBuf;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::mpsc;
use std::sync::Arc;
use std::thread;
use std::time::Duration;

use ratatui::crossterm::event::{self, Event, KeyEventKind};

use app::{App, Msg};
use backend::{Backend, PbtBackend};

/// Set by the `SIGTERM` handler; the loop checks it on every tick and quits, which restores the
/// terminal.
static TERMINATED: AtomicBool = AtomicBool::new(false);

#[cfg(unix)]
extern "C" fn on_term(_: i32) {
    TERMINATED.store(true, Ordering::SeqCst);
}

struct Args {
    pbt: PathBuf,
    home: Option<PathBuf>,
}

fn parse_args() -> Result<Args, String> {
    let mut pbt = std::env::var_os("VT_PBT").map(PathBuf::from);
    let mut home = std::env::var_os("VT_HOME").map(PathBuf::from);
    let mut args = std::env::args().skip(1);
    while let Some(arg) = args.next() {
        match arg.as_str() {
            "--pbt" => pbt = args.next().map(PathBuf::from),
            "--home" => home = args.next().map(PathBuf::from),
            "--help" | "-h" => {
                return Err("usage: pbt-tui [--pbt PATH] [--home DIR]\n\
                    Runs the pbt command line (found on PATH or in VT_PBT) and shows the results."
                    .to_owned())
            }
            other => return Err(format!("unknown argument '{other}'. Try --help.")),
        }
    }
    Ok(Args {
        pbt: pbt.unwrap_or_else(|| PathBuf::from("pbt")),
        home,
    })
}

fn main() {
    let args = match parse_args() {
        Ok(args) => args,
        Err(message) => {
            eprintln!("{message}");
            std::process::exit(2);
        }
    };
    let backend: Arc<dyn Backend> = Arc::new(PbtBackend {
        pbt: args.pbt,
        home: args.home,
    });
    // `ratatui::init` enters raw mode and the alternate screen and installs a panic hook that
    // restores the terminal; `restore` below runs on every normal exit.
    #[cfg(unix)]
    // SAFETY: the handler only stores into an atomic, which is async-signal-safe.
    unsafe {
        libc::signal(libc::SIGTERM, on_term as *const () as libc::sighandler_t);
        libc::signal(libc::SIGHUP, on_term as *const () as libc::sighandler_t);
    }
    let mut terminal = ratatui::init();
    let result = run(&mut terminal, &backend);
    ratatui::restore();
    if let Err(message) = result {
        eprintln!("{message}");
        std::process::exit(1);
    }
}

fn run(terminal: &mut ratatui::DefaultTerminal, backend: &Arc<dyn Backend>) -> Result<(), String> {
    let (tx, rx) = mpsc::channel::<Msg>();
    // Input and ticks arrive on one channel with the results of the backend calls, so the UI
    // thread never blocks on a command.
    let input_tx = tx.clone();
    thread::spawn(move || loop {
        match event::poll(Duration::from_millis(250)) {
            Ok(true) => {
                if let Ok(Event::Key(key)) = event::read() {
                    if key.kind == KeyEventKind::Press && input_tx.send(Msg::Key(key)).is_err() {
                        return;
                    }
                }
            }
            Ok(false) => {
                if TERMINATED.load(Ordering::SeqCst) {
                    let _ = input_tx.send(Msg::Quit);
                }
                if input_tx.send(Msg::Tick).is_err() {
                    return;
                }
            }
            Err(_) => return,
        }
    });

    let mut app = App::new();
    app.refresh(backend, &tx);
    while !app.quit {
        terminal
            .draw(|frame| ui::draw(frame, &app))
            .map_err(|e| e.to_string())?;
        match rx.recv() {
            Ok(msg) => app.update(msg, backend, &tx),
            Err(_) => break,
        }
    }
    Ok(())
}
