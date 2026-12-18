//! The app's commands of the remote role: what the Devices screen of this app calls. None of
//! them returns the token.

use serde_json::{json, Value};
use tauri::{AppHandle, State};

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
    let view = RemoteView::of(Some(&paired));
    state.remote.set(Some(paired));
    Ok(view)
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
