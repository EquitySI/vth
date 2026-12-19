//! Vector Trading Harness desktop app: the web UI in a Tauri window.
//!
//! The window never touches the core. It calls three commands of this app (`pbt_run`,
//! `pbt_stream`, `pbt_cancel`), which send arguments from an allow-list to the app's one
//! long-lived `vth worker --stdio` and hand back its JSON (Spec 28, section 5.3, APP-08). When
//! no worker can start, each command is one spawned `vth`, as before the worker. Paired with a
//! main (`remote`, DIST-07), the app sends them to that main instead and runs no `vth` itself.

mod allowlist;
mod config;
mod links;
mod notify;
mod remote;
mod routes;
mod runner;
mod save;
mod updater;
mod window;
mod worker;

use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{Arc, Mutex};

use serde::Serialize;
use serde_json::{json, Value};
use tauri::ipc::Channel;
use tauri::menu::{Menu, MenuItem};
use tauri::tray::TrayIconBuilder;
use tauri::{AppHandle, Manager, RunEvent, State};

use config::AppConfig;
use runner::Calls;
use updater::{Closing, UpdaterState};
use worker::{Outcome, Worker};

#[derive(Default)]
pub struct AppState {
    config: Mutex<AppConfig>,
    pub(crate) calls: Calls,
    pub(crate) closing: Closing,
    counter: AtomicU64,
    pub(crate) updater: UpdaterState,
    worker: Worker,
    pub(crate) remote: remote::RemoteState,
}

/// Where the app keeps its settings, and the default data directory.
pub(crate) fn config_dir(app: &AppHandle) -> Result<PathBuf, String> {
    app.path().app_config_dir().map_err(|e| e.to_string())
}

fn home_dir(app: &AppHandle, config: &AppConfig) -> Result<PathBuf, String> {
    let home = match config.home.as_deref().filter(|h| !h.is_empty()) {
        Some(home) => PathBuf::from(home),
        None => app
            .path()
            .app_data_dir()
            .map_err(|e| e.to_string())?
            .join("vector-trading"),
    };
    std::fs::create_dir_all(&home).map_err(|e| format!("cannot create {}: {e}", home.display()))?;
    Ok(home)
}

/// What a call needs: the `vth` to run and the data directory.
fn target(app: &AppHandle, state: &AppState) -> Result<(PathBuf, PathBuf), String> {
    let config = state.config.lock().map_err(|e| e.to_string())?.clone();
    let cli = config::find_cli(&config).ok_or_else(|| NOT_FOUND.to_owned())?;
    Ok((cli, home_dir(app, &config)?))
}

const NOT_FOUND: &str =
    "vth was not found. Install it (pip install . in a checkout) or set its path in Setup.";

/// The file whose creation asks the command of call `id` to stop (`VT_CANCEL_FILE`).
fn cancel_file(id: &str) -> PathBuf {
    std::env::temp_dir().join(format!("vt-cancel-{}-{id}", std::process::id()))
}

/// Records a started call; while the app is closing it is ended at once.
fn register(calls: &Calls, closing: &Closing, id: &str) -> impl Fn(u32) {
    let calls = Arc::clone(calls);
    let closing = Arc::clone(closing);
    let id = id.to_owned();
    move |pid| {
        let running = runner::Running {
            pid,
            cancel_file: cancel_file(&id),
        };
        updater::track(&calls, &closing, id.clone(), running);
    }
}

fn forget(calls: &Calls, id: &str) {
    if let Ok(mut map) = calls.lock() {
        map.remove(id);
    }
    let _ = std::fs::remove_file(cancel_file(id));
}

/// One call: to the worker, or, when no worker can start, to a `vth` spawned for it. A streaming
/// call sends its events to `on_event` first; the envelope comes back.
#[allow(clippy::too_many_arguments)]
fn run_call(
    worker: &Worker,
    calls: &Calls,
    closing: &Closing,
    cli: &Path,
    home: &Path,
    id: &str,
    argv: &[String],
    stdin: Option<String>,
    stream: bool,
    on_event: &mut dyn FnMut(Value),
) -> Result<Value, String> {
    let request = worker::Request {
        id,
        argv,
        stdin,
        stream,
    };
    let outcome = worker.call(cli, home, &request, on_event, calls, closing)?;
    let result = match outcome {
        Outcome::Answer(envelope) => Ok(envelope),
        Outcome::Unavailable if stream => runner::run_stream(
            cli,
            home,
            argv,
            request.stdin,
            &cancel_file(id),
            &register(calls, closing, id),
            on_event,
        ),
        Outcome::Unavailable => runner::run_json(
            cli,
            home,
            argv,
            request.stdin,
            &cancel_file(id),
            &register(calls, closing, id),
        ),
    };
    forget(calls, id);
    result
}

fn next_id(state: &AppState) -> String {
    format!("c_{}", state.counter.fetch_add(1, Ordering::Relaxed) + 1)
}

/// Runs a command and returns its envelope. A command that fails is still an `Ok` envelope with
/// `ok: false`; an `Err` means the app could not run it at all.
#[tauri::command]
async fn pbt_run(
    app: AppHandle,
    state: State<'_, AppState>,
    argv: Vec<String>,
    stdin: Option<String>,
) -> Result<Value, String> {
    allowlist::resolve(&argv)?;
    allowlist::check_flags(&argv)?;
    let id = next_id(&state);
    if let Some(paired) = state.remote.current() {
        let handle = app.clone();
        return tauri::async_runtime::spawn_blocking(move || {
            let Some(state) = handle.try_state::<AppState>() else {
                return Err("the app is closing".to_owned());
            };
            remote::call(
                &state.remote,
                &paired,
                &id,
                &argv,
                stdin,
                false,
                &mut |_| {},
            )
        })
        .await
        .map_err(|e| e.to_string())?;
    }
    let (cli, home) = target(&app, &state)?;
    let handle = app.clone();
    tauri::async_runtime::spawn_blocking(move || {
        let Some(state) = handle.try_state::<AppState>() else {
            return Err("the app is closing".to_owned());
        };
        run_call(
            &state.worker,
            &state.calls,
            &state.closing,
            &cli,
            &home,
            &id,
            &argv,
            stdin,
            false,
            &mut |_| {},
        )
    })
    .await
    .map_err(|e| e.to_string())?
}

/// Runs a streaming command: every event goes to `on_event`, the final envelope is returned.
/// The first event is a `start` event with the `call_id` that `pbt_cancel` takes.
#[tauri::command]
async fn pbt_stream(
    app: AppHandle,
    state: State<'_, AppState>,
    argv: Vec<String>,
    stdin: Option<String>,
    on_event: Channel<Value>,
) -> Result<Value, String> {
    let spec = allowlist::resolve(&argv)?;
    if !spec.stream {
        return Err(format!("'{}' does not stream.", spec.name));
    }
    allowlist::check_flags(&argv)?;
    let id = next_id(&state);
    let paired = state.remote.current();
    let local = match paired {
        Some(_) => None,
        None => Some(target(&app, &state)?),
    };
    let handle = app.clone();
    tauri::async_runtime::spawn_blocking(move || {
        let Some(state) = handle.try_state::<AppState>() else {
            return Err("the app is closing".to_owned());
        };
        let call_id = id.clone();
        let mut send = |event: Value| {
            let mut event = event;
            if event.get("event").and_then(Value::as_str) == Some("start") {
                event["call_id"] = json!(call_id);
            }
            let _ = on_event.send(event);
        };
        if let Some(paired) = paired {
            return remote::call(&state.remote, &paired, &id, &argv, stdin, true, &mut send);
        }
        let Some((cli, home)) = local else {
            return Err(NOT_FOUND.to_owned());
        };
        run_call(
            &state.worker,
            &state.calls,
            &state.closing,
            &cli,
            &home,
            &id,
            &argv,
            stdin,
            true,
            &mut send,
        )
    })
    .await
    .map_err(|e| e.to_string())?
}

/// Stops a running streaming command. The command ends with a `cancelled` event.
///
/// A call on the worker is cancelled by a line to the worker, which ends that call only; a call
/// that was spawned is asked through its cancel file.
#[tauri::command]
fn pbt_cancel(state: State<'_, AppState>, call_id: String) {
    cancel_call(&state, &call_id);
}

fn cancel_call(state: &AppState, call_id: &str) {
    if state.remote.cancel(call_id)
        || state.worker.cancel(call_id)
        || worker::is_worker_key(call_id)
    {
        return;
    }
    runner::request_cancel(&state.calls, call_id);
}

#[derive(Serialize)]
struct Status {
    cli: Option<String>,
    home: String,
    version: Option<Value>,
}

/// Where `vth` is, which data directory is used and the version `vth` reports.
#[tauri::command]
async fn app_status(app: AppHandle, state: State<'_, AppState>) -> Result<Status, String> {
    let config = state.config.lock().map_err(|e| e.to_string())?.clone();
    let home = home_dir(&app, &config)?;
    let cli = config::find_cli(&config);
    let found = cli.clone();
    let version = tauri::async_runtime::spawn_blocking({
        let home = home.clone();
        move || {
            let cli = found?;
            let argv = vec!["version".to_owned()];
            let reply =
                runner::run_json(&cli, &home, &argv, None, &cancel_file("status"), &|_| {}).ok()?;
            reply.get("data").cloned()
        }
    })
    .await
    .map_err(|e| e.to_string())?;
    Ok(Status {
        cli: cli.map(|p| p.display().to_string()),
        home: home.display().to_string(),
        version,
    })
}

/// Saves the `vth` path and the data directory chosen in Setup.
#[tauri::command]
fn app_set_config(
    app: AppHandle,
    state: State<'_, AppState>,
    cli: Option<String>,
    home: Option<String>,
) -> Result<(), String> {
    let new = AppConfig { cli, home };
    new.save(&config_dir(&app)?)?;
    *state.config.lock().map_err(|e| e.to_string())? = new;
    Ok(())
}

fn show_window(app: &AppHandle) {
    if let Some(window) = app.get_webview_window(window::MAIN) {
        let _ = window.show();
        let _ = window.unminimize();
        let _ = window.set_focus();
    }
}

fn build_tray(app: &AppHandle) -> tauri::Result<()> {
    let show = MenuItem::with_id(
        app,
        "show",
        "Show Vector Trading Harness",
        true,
        None::<&str>,
    )?;
    let quit = MenuItem::with_id(app, "quit", "Quit", true, None::<&str>)?;
    let menu = Menu::with_items(app, &[&show, &quit])?;
    let mut tray = TrayIconBuilder::new()
        .menu(&menu)
        .tooltip("Vector Trading Harness")
        .on_menu_event(|app, event| match event.id.as_ref() {
            "show" => show_window(app),
            "quit" => app.exit(0),
            _ => {}
        });
    if let Some(icon) = app.default_window_icon() {
        tray = tray.icon(icon.clone());
    }
    tray.build(app)?;
    Ok(())
}

pub fn run() {
    let built = tauri::Builder::default()
        .plugin(tauri_plugin_single_instance::init(|app, _args, _cwd| {
            show_window(app);
        }))
        .plugin(tauri_plugin_window_state::Builder::default().build())
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_notification::init())
        .plugin(tauri_plugin_opener::init())
        .plugin(tauri_plugin_updater::Builder::new().build())
        .manage(AppState::default())
        .setup(|app| {
            let handle = app.handle().clone();
            let saved = AppConfig::load(&config_dir(&handle)?);
            if let Some(state) = app.try_state::<AppState>() {
                if let Ok(mut config) = state.config.lock() {
                    *config = saved;
                }
                state.remote.set(remote::load(&config_dir(&handle)?));
            }
            window::create_main(&handle)?;
            build_tray(&handle)?;
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![
            pbt_run,
            pbt_stream,
            pbt_cancel,
            app_status,
            app_set_config,
            remote::commands::remote_status,
            remote::commands::remote_check,
            remote::commands::remote_pair,
            remote::commands::remote_unpair,
            notify::app_notify,
            save::app_save_file,
            updater::app_check_update,
            updater::app_install_update,
            updater::app_restart
        ])
        .build(tauri::generate_context!());
    match built {
        Ok(app) => app.run(|handle, event| {
            if matches!(event, RunEvent::Exit) {
                if let Some(state) = handle.try_state::<AppState>() {
                    state.worker.shutdown();
                    let _ = updater::cleanup_active_calls(&state.calls, &state.closing);
                }
            }
        }),
        Err(error) => {
            eprintln!("cannot start the app: {error}");
            std::process::exit(1);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_status_names_the_program_cli() {
        let status = Status {
            cli: Some("/usr/bin/vth".into()),
            home: "/data".into(),
            version: None,
        };
        let value = serde_json::to_value(status).unwrap_or_default();
        assert_eq!(value["cli"], "/usr/bin/vth");
        assert_eq!(value.as_object().map(|o| o.len()), Some(3));
    }

    /// A `vth` that is the fake worker (`tests/fake_worker.py`) on a data directory of its own.
    #[cfg(unix)]
    fn fake_vth(name: &str, refuse_worker: bool) -> (PathBuf, PathBuf) {
        use std::os::unix::fs::PermissionsExt;
        let dir = std::env::temp_dir().join(format!("vt-lib-{name}-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        let home = dir.join("home");
        std::fs::create_dir_all(&home).unwrap_or_default();
        if refuse_worker {
            std::fs::write(home.join("refuse-worker"), "").unwrap_or_default();
        }
        let script = Path::new(env!("CARGO_MANIFEST_DIR")).join("tests/fake_worker.py");
        let cli = dir.join("vth");
        let body = format!("#!/bin/sh\nexec python3 '{}' \"$@\"\n", script.display());
        std::fs::write(&cli, body).unwrap_or_default();
        let _ = std::fs::set_permissions(&cli, std::fs::Permissions::from_mode(0o755));
        (cli, home)
    }

    #[cfg(unix)]
    fn argv(words: &[&str]) -> Vec<String> {
        words.iter().map(|word| (*word).to_owned()).collect()
    }

    #[cfg(unix)]
    #[test]
    fn worker_a_call_goes_to_the_worker_and_without_one_to_a_spawned_vth() {
        let calls = Calls::default();
        let closing = Closing::default();
        for (refuse, via) in [(false, "worker"), (true, "spawn")] {
            let (cli, home) = fake_vth(via, refuse);
            let worker = Worker::default();
            let words = argv(&["backtest", "--alpha", "fast"]);
            let one = run_call(
                &worker,
                &calls,
                &closing,
                &cli,
                &home,
                "c_1",
                &words,
                None,
                false,
                &mut |_| {},
            );
            assert_eq!(one.map(|v| v["data"]["via"].clone()), Ok(json!(via)));
            let mut events = Vec::new();
            let two = run_call(
                &worker,
                &calls,
                &closing,
                &cli,
                &home,
                "c_2",
                &words,
                None,
                true,
                &mut |event| events.push(event),
            );
            assert_eq!(two.map(|v| v["data"]["via"].clone()), Ok(json!(via)));
            let last = events.last().map(|event| event["event"].clone());
            assert_eq!(
                last,
                Some(json!("result")),
                "{via}: the result event comes last"
            );
            worker.shutdown();
            if let Some(dir) = home.parent() {
                let _ = std::fs::remove_dir_all(dir);
            }
        }
    }

    #[cfg(unix)]
    #[test]
    fn worker_a_call_the_allow_list_refuses_is_refused_before_any_process_starts() {
        let (cli, home) = fake_vth("refused", false);
        let worker = Worker::default();
        let result = run_call(
            &worker,
            &Calls::default(),
            &Closing::default(),
            &cli,
            &home,
            "c_1",
            &argv(&["serve"]),
            None,
            false,
            &mut |_| {},
        );
        assert!(result.is_err());
        assert!(
            !home.join("starts.log").exists(),
            "no worker was started for it"
        );
        if let Some(dir) = home.parent() {
            let _ = std::fs::remove_dir_all(dir);
        }
    }

    #[test]
    fn worker_keys_of_the_call_table_are_no_call_ids() {
        assert!(worker::is_worker_key("worker:42"));
        assert!(!worker::is_worker_key("c_42"));
    }
}
