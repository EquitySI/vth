//! Vector Trading Harness desktop app: the web UI in a Tauri window.
//!
//! The window never touches the core. It calls three commands of this app (`pbt_run`,
//! `pbt_stream`, `pbt_cancel`), which start the `vth` command line program with arguments from
//! an allow-list and hand back its JSON (Spec 28, section 5.3).

mod allowlist;
mod config;
mod notify;
mod runner;
mod updater;

use std::path::PathBuf;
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

#[derive(Default)]
pub struct AppState {
    config: Mutex<AppConfig>,
    pub(crate) calls: Calls,
    pub(crate) closing: Closing,
    counter: AtomicU64,
    pub(crate) updater: UpdaterState,
}

/// Where the app keeps its settings, and the default data directory.
fn config_dir(app: &AppHandle) -> Result<PathBuf, String> {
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
    let (cli, home) = target(&app, &state)?;
    let id = next_id(&state);
    let calls = Arc::clone(&state.calls);
    let closing = Arc::clone(&state.closing);
    let out = tauri::async_runtime::spawn_blocking(move || {
        let result = runner::run_json(
            &cli,
            &home,
            &argv,
            stdin,
            &cancel_file(&id),
            &register(&calls, &closing, &id),
        );
        forget(&calls, &id);
        result
    })
    .await
    .map_err(|e| e.to_string())??;
    Ok(out)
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
    let (cli, home) = target(&app, &state)?;
    let id = next_id(&state);
    let calls = Arc::clone(&state.calls);
    let closing = Arc::clone(&state.closing);
    let call_id = id.clone();
    let out = tauri::async_runtime::spawn_blocking(move || {
        let mut send = |event: Value| {
            let mut event = event;
            if event.get("event").and_then(Value::as_str) == Some("start") {
                event["call_id"] = json!(call_id);
            }
            let _ = on_event.send(event);
        };
        let result = runner::run_stream(
            &cli,
            &home,
            &argv,
            stdin,
            &cancel_file(&call_id),
            &register(&calls, &closing, &call_id),
            &mut send,
        );
        forget(&calls, &call_id);
        result
    })
    .await
    .map_err(|e| e.to_string())??;
    Ok(out)
}

/// Stops a running streaming command. The command ends with a `cancelled` event.
#[tauri::command]
fn pbt_cancel(state: State<'_, AppState>, call_id: String) {
    runner::request_cancel(&state.calls, &call_id);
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
    if let Some(window) = app.get_webview_window("main") {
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
        .plugin(tauri_plugin_updater::Builder::new().build())
        .manage(AppState::default())
        .setup(|app| {
            let handle = app.handle().clone();
            let saved = AppConfig::load(&config_dir(&handle)?);
            if let Some(state) = app.try_state::<AppState>() {
                if let Ok(mut config) = state.config.lock() {
                    *config = saved;
                }
            }
            build_tray(&handle)?;
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![
            pbt_run,
            pbt_stream,
            pbt_cancel,
            app_status,
            app_set_config,
            notify::app_notify,
            updater::app_check_update,
            updater::app_install_update,
            updater::app_restart
        ])
        .build(tauri::generate_context!());
    match built {
        Ok(app) => app.run(|handle, event| {
            if matches!(event, RunEvent::Exit) {
                if let Some(state) = handle.try_state::<AppState>() {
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
}
