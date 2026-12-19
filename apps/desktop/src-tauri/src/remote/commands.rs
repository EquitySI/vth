//! The app's commands of the remote role: what the Devices screen and the shell's link to the
//! main call. None of them returns the token.

use serde_json::{json, Value};
use tauri::{AppHandle, Manager, State};

use super::RemoteView;
use crate::AppState;

/// Whether this app is a remote of a main, and of which one.
#[tauri::command]
pub fn remote_status(state: State<'_, AppState>) -> RemoteView {
    state.remote.view()
}

/// Pairs this app with a main: the address and fingerprint read at the main's console, and the
/// code `vth remote pair --scope operator` made there.
#[tauri::command]
pub async fn remote_pair(
    app: AppHandle,
    state: State<'_, AppState>,
    address: String,
    fingerprint: Option<String>,
    code: String,
    device_name: String,
) -> Result<RemoteView, String> {
    if state.remote.current().is_some() {
        return Err("this app is already a remote of a main: unpair it first".to_owned());
    }
    let dir = crate::config_dir(&app)?;
    let paired = tauri::async_runtime::spawn_blocking(move || {
        super::pair(&dir, &address, fingerprint.as_deref(), &code, &device_name)
    })
    .await
    .map_err(|e| e.to_string())??;
    state.remote.set(Some(paired.clone()));
    state
        .remote
        .note(&paired, &super::link::Answer::Reached(200, &Value::Null));
    Ok(state.remote.view())
}

/// Asks the paired main once whether it still answers and takes this app
/// (`GET /api/v1/remote/me`), and returns the pairing with the link it read: `linked`,
/// `last_contact`, `last_error`, `skew` and `revoked_at`. Not paired, nothing is dialed.
#[tauri::command]
pub async fn remote_check(app: AppHandle) -> Result<RemoteView, String> {
    let handle = app.clone();
    tauri::async_runtime::spawn_blocking(move || {
        let Some(state) = handle.try_state::<AppState>() else {
            return Err("the app is closing".to_owned());
        };
        Ok(match state.remote.current() {
            Some(paired) => super::check(&state.remote, &paired),
            None => state.remote.view(),
        })
    })
    .await
    .map_err(|e| e.to_string())?
}

/// Ends the pairing: the app runs `vth` on this computer again.
#[tauri::command]
pub async fn remote_unpair(app: AppHandle, state: State<'_, AppState>) -> Result<Value, String> {
    let Some(paired) = state.remote.current() else {
        return Ok(json!({"unpaired": false, "main_confirmed": null}));
    };
    let dir = crate::config_dir(&app)?;
    state.remote.set(None);
    let confirmed = tauri::async_runtime::spawn_blocking(move || super::unpair(&dir, &paired))
        .await
        .map_err(|e| e.to_string())?;
    Ok(json!({"unpaired": true, "main_confirmed": confirmed}))
}
