//! `vth-tui`: a terminal UI for Vector Trading Harness. It runs `vth` commands and draws their
//! JSON.

mod app;
mod backend;
mod ui;

use std::ffi::OsString;
use std::path::PathBuf;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::mpsc;
use std::sync::Arc;
use std::thread;
use std::time::Duration;

use ratatui::crossterm::event::{self, Event, KeyEventKind};

use app::{App, Msg};
use backend::{Backend, CliBackend};

/// Set by the `SIGTERM` handler; the loop checks it on every tick and quits, which restores the
/// terminal.
static TERMINATED: AtomicBool = AtomicBool::new(false);

#[cfg(unix)]
extern "C" fn on_term(_: i32) {
    TERMINATED.store(true, Ordering::SeqCst);
}

struct Args {
    cli: PathBuf,
    home: Option<PathBuf>,
}

const USAGE: &str = "usage: vth-tui [--cli PATH] [--home DIR]";
const LEGACY_USAGE: &str = "--pbt PATH and VT_PBT still work until 0.3.0."; // legacy name until 0.3.0
const ABOUT: &str = "Vector Trading Harness terminal UI. Runs the vth command line (from --cli, \
    VT_CLI or PATH) and shows the results.";

/// The command line comes from `--cli`, then its old alias, then `VT_CLI`, then the old variable,
/// then the path search of [`backend::default_cli`]. `env` reads a variable; an empty value counts
/// as unset.
fn parse_args(
    args: impl IntoIterator<Item = String>,
    env: impl Fn(&str) -> Option<OsString>,
) -> Result<Args, String> {
    let var = |name: &str| {
        env(name)
            .filter(|value| !value.is_empty())
            .map(PathBuf::from)
    };
    let mut cli = None;
    let mut legacy_cli = None;
    let mut home = env("VT_HOME").map(PathBuf::from);
    let mut args = args.into_iter();
    while let Some(arg) = args.next() {
        let slot = match arg.as_str() {
            "--cli" => &mut cli,
            "--pbt" => &mut legacy_cli, // legacy name until 0.3.0
            "--home" => &mut home,
            "--help" | "-h" => return Err(format!("{USAGE}\n{LEGACY_USAGE}\n{ABOUT}")),
            other => return Err(format!("unknown argument '{other}'. Try --help.")),
        };
        let value = args
            .next()
            .ok_or_else(|| format!("{arg} needs a value. Try --help."))?;
        *slot = Some(PathBuf::from(value));
    }
    let cli = cli
        .or(legacy_cli)
        .or_else(|| var("VT_CLI"))
        .or_else(|| var("VT_PBT")) // legacy name until 0.3.0
        .unwrap_or_else(|| backend::default_cli(env("PATH").as_deref()));
    Ok(Args { cli, home })
}

fn main() {
    let args = match parse_args(std::env::args().skip(1), |name| std::env::var_os(name)) {
        Ok(args) => args,
        Err(message) => {
            eprintln!("{message}");
            std::process::exit(2);
        }
    };
    let backend: Arc<dyn Backend> = Arc::new(CliBackend {
        cli: args.cli,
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

#[cfg(test)]
mod tests {
    use super::*;

    fn parsed(args: &[&str], vars: &[(&str, &str)]) -> Result<Args, String> {
        let args = args.iter().map(|arg| (*arg).to_owned());
        parse_args(args, |name| {
            vars.iter()
                .find(|(key, _)| *key == name)
                .map(|(_, value)| OsString::from(value))
        })
    }

    fn cli(args: &[&str], vars: &[(&str, &str)]) -> PathBuf {
        parsed(args, vars).expect("the arguments parse").cli
    }

    const ALL_VARS: [(&str, &str); 2] = [
        ("VT_CLI", "/env/vth"),
        ("VT_PBT", "/env/pbt"), // legacy name until 0.3.0
    ];

    #[test]
    fn the_cli_flag_wins_over_the_alias_and_the_variables() {
        let both = ["--cli", "/flag/vth", "--pbt", "/flag/pbt"]; // legacy name until 0.3.0
        assert_eq!(cli(&both, &ALL_VARS), PathBuf::from("/flag/vth"));
        let reversed = ["--pbt", "/flag/pbt", "--cli", "/flag/vth"]; // legacy name until 0.3.0
        assert_eq!(cli(&reversed, &ALL_VARS), PathBuf::from("/flag/vth"));
    }

    #[test]
    fn the_alias_flag_wins_over_the_variables() {
        let alias = ["--pbt", "/flag/pbt"]; // legacy name until 0.3.0
        assert_eq!(cli(&alias, &ALL_VARS), PathBuf::from("/flag/pbt")); // legacy name until 0.3.0
    }

    #[test]
    fn vt_cli_wins_over_the_old_variable() {
        assert_eq!(cli(&[], &ALL_VARS), PathBuf::from("/env/vth"));
        let old = [("VT_PBT", "/env/pbt")]; // legacy name until 0.3.0
        assert_eq!(cli(&[], &old), PathBuf::from("/env/pbt")); // legacy name until 0.3.0
    }

    #[test]
    fn an_empty_variable_counts_as_unset() {
        let empty = [("VT_CLI", ""), ("VT_PBT", "/env/pbt")]; // legacy name until 0.3.0
        assert_eq!(cli(&[], &empty), PathBuf::from("/env/pbt")); // legacy name until 0.3.0
    }

    #[test]
    fn without_flags_or_variables_the_path_is_searched_and_vth_is_the_default() {
        assert_eq!(cli(&[], &[]), PathBuf::from("vth"));
        assert_eq!(cli(&[], &[("PATH", "")]), PathBuf::from("vth"));
    }

    #[test]
    fn home_comes_from_the_flag_then_the_variable() {
        let vars = [("VT_HOME", "/env/home")];
        let home = |args: &[&str]| parsed(args, &vars).expect("the arguments parse").home;
        assert_eq!(home(&[]), Some(PathBuf::from("/env/home")));
        assert_eq!(
            home(&["--home", "/flag/home"]),
            Some(PathBuf::from("/flag/home"))
        );
    }

    #[test]
    fn a_flag_without_its_value_is_an_error() {
        let flags = ["--cli", "--pbt", "--home"]; // legacy name until 0.3.0
        for flag in flags {
            let error = parsed(&[flag], &[]).err().unwrap_or_default();
            assert_eq!(error, format!("{flag} needs a value. Try --help."));
        }
    }

    #[test]
    fn help_names_vth_tui_and_the_old_names_that_still_work() {
        let help = parsed(&["--help"], &[]).err().unwrap_or_default();
        let lines: Vec<&str> = help.lines().collect();
        assert_eq!(
            lines.first(),
            Some(&"usage: vth-tui [--cli PATH] [--home DIR]")
        );
        let legacy = "--pbt PATH and VT_PBT still work until 0.3.0."; // legacy name until 0.3.0
        assert_eq!(lines.get(1), Some(&legacy));
        assert_eq!(parsed(&["-h"], &[]).err(), Some(help));
    }

    #[test]
    fn an_unknown_argument_is_an_error() {
        let error = parsed(&["--bogus"], &[]).err().unwrap_or_default();
        assert_eq!(error, "unknown argument '--bogus'. Try --help.");
    }
}
