//! Native desktop self-updating and safe relaunch via `tauri-plugin-updater` and
//! `tauri-plugin-process`.

use std::fmt;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Arc;
use std::time::{Duration, Instant};

use semver::Version;
use serde::Serialize;
use serde_json::Value;
use tauri::ipc::Channel;
use tauri::{AppHandle, State};
use tauri_plugin_updater::{Error as PluginUpdaterError, Update, UpdaterExt};

use crate::runner::{self, Calls};
use crate::AppState;

/// Runtime updater state tracked in [`AppState`].
#[derive(Default)]
pub struct UpdaterState {
    installing: AtomicBool,
    prerelease: AtomicBool,
}

impl UpdaterState {
    pub fn set_prerelease(&self, enabled: bool) {
        self.prerelease.store(enabled, Ordering::Relaxed);
    }

    pub fn prerelease(&self) -> bool {
        self.prerelease.load(Ordering::Relaxed)
    }

    pub fn is_installing(&self) -> bool {
        self.installing.load(Ordering::SeqCst)
    }

    fn try_acquire_install(&self) -> bool {
        self.installing
            .compare_exchange(false, true, Ordering::SeqCst, Ordering::SeqCst)
            .is_ok()
    }

    fn release_install(&self) {
        self.installing.store(false, Ordering::SeqCst);
    }
}

struct InstallGuard<'a> {
    state: &'a UpdaterState,
}

impl Drop for InstallGuard<'_> {
    fn drop(&mut self) {
        self.state.release_install();
    }
}

/// Structured error returned by updater commands.
#[derive(Debug, Clone, Serialize, PartialEq, Eq)]
pub struct UpdaterError {
    pub code: String,
    pub message: String,
}

impl UpdaterError {
    pub fn new(code: impl Into<String>, message: impl Into<String>) -> Self {
        Self {
            code: code.into(),
            message: message.into(),
        }
    }

    pub fn missing_pubkey() -> Self {
        Self::new(
            "MISSING_PUBKEY",
            "Updater public key is not configured for this build.",
        )
    }

    pub fn no_update_available() -> Self {
        Self::new("NO_UPDATE_AVAILABLE", "No update is currently available.")
    }

    pub fn already_in_progress() -> Self {
        Self::new(
            "ALREADY_IN_PROGRESS",
            "An update download or installation is already in progress.",
        )
    }

    pub fn install_in_progress_restart() -> Self {
        Self::new(
            "INSTALL_IN_PROGRESS",
            "Cannot restart while an update installation is in progress.",
        )
    }
}

impl fmt::Display for UpdaterError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(f, "{}: {}", self.code, self.message)
    }
}

impl std::error::Error for UpdaterError {}

/// Result of `app_check_update`.
#[derive(Debug, Clone, Serialize, PartialEq, Eq)]
pub struct UpdateStatus {
    pub current_version: String,
    pub available: bool,
    pub version: Option<String>,
    pub date: Option<String>,
    pub body: Option<String>,
}

/// Streaming progress event emitted by `app_install_update`.
#[derive(Debug, Clone, Serialize, PartialEq, Eq)]
#[serde(tag = "event", rename_all = "snake_case")]
pub enum UpdateEvent {
    Started {
        content_length: Option<u64>,
    },
    Progress {
        chunk_length: usize,
        downloaded: u64,
    },
    Finished,
}

/// Result of `app_install_update`.
#[derive(Debug, Clone, Serialize, PartialEq, Eq)]
pub struct UpdateInstallResult {
    pub installed: bool,
    pub version: String,
    pub restart_required: bool,
}

/// Validates that a non-empty updater public key is configured.
pub fn ensure_pubkey_configured(pubkey: Option<&str>) -> Result<&str, UpdaterError> {
    match pubkey.map(str::trim).filter(|s| !s.is_empty()) {
        Some(key) => Ok(key),
        None => Err(UpdaterError::missing_pubkey()),
    }
}

/// Reads `plugins.updater.pubkey` from the resolved Tauri application config.
pub fn configured_pubkey(app: &AppHandle) -> Option<String> {
    let raw = app
        .config()
        .plugins
        .0
        .get("updater")
        .and_then(|v| v.get("pubkey"))
        .and_then(Value::as_str)
        .map(str::trim)
        .filter(|s| !s.is_empty());
    raw.map(str::to_owned)
}

/// Determines whether `candidate` is a valid update over `current`.
pub fn is_newer_release(current: &Version, candidate: &Version, allow_prerelease: bool) -> bool {
    if !allow_prerelease && !candidate.pre.is_empty() {
        return false;
    }
    candidate > current
}

/// Maps `tauri_plugin_updater::Error` into a structured [`UpdaterError`] without leaking
/// credentials or secrets.
pub fn map_updater_error(err: &PluginUpdaterError) -> UpdaterError {
    match err {
        PluginUpdaterError::EmptyEndpoints => {
            UpdaterError::new("EMPTY_ENDPOINTS", "No updater endpoints are configured.")
        }
        PluginUpdaterError::InsecureTransportProtocol => {
            UpdaterError::new("INSECURE_TRANSPORT", "Updater endpoint must use HTTPS.")
        }
        PluginUpdaterError::Reqwest(req_err) => {
            if req_err.is_connect() || req_err.is_timeout() {
                UpdaterError::new(
                    "OFFLINE",
                    "Unable to reach update server. Check your network connection.",
                )
            } else {
                UpdaterError::new(
                    "NETWORK_ERROR",
                    "Update request failed due to a network error.",
                )
            }
        }
        PluginUpdaterError::Network(_) => {
            UpdaterError::new("NETWORK_ERROR", "Update download failed.")
        }
        PluginUpdaterError::ReleaseNotFound => UpdaterError::new(
            "RELEASE_NOT_FOUND",
            "No release manifest was found at the update endpoint.",
        ),
        PluginUpdaterError::TargetNotFound(_)
        | PluginUpdaterError::TargetsNotFound(_)
        | PluginUpdaterError::UnsupportedArch
        | PluginUpdaterError::UnsupportedOs => UpdaterError::new(
            "UNSUPPORTED_PLATFORM",
            "No update package is available for this platform.",
        ),
        PluginUpdaterError::Minisign(_)
        | PluginUpdaterError::Base64(_)
        | PluginUpdaterError::SignatureUtf8(_)
        | PluginUpdaterError::SignedVersionMismatch { .. }
        | PluginUpdaterError::MissingSignedVersion => {
            UpdaterError::new("SIGNATURE_INVALID", "Update signature verification failed.")
        }
        PluginUpdaterError::AuthenticationFailed => UpdaterError::new(
            "INSTALL_CANCELLED",
            "System authentication was cancelled or failed.",
        ),
        PluginUpdaterError::Io(_)
        | PluginUpdaterError::TempDirNotOnSameMountPoint
        | PluginUpdaterError::PreviousAppNotRestored(_)
        | PluginUpdaterError::BinaryNotFoundInArchive
        | PluginUpdaterError::TempDirNotFound
        | PluginUpdaterError::DebInstallFailed
        | PluginUpdaterError::PackageInstallFailed
        | PluginUpdaterError::InvalidUpdaterFormat
        | PluginUpdaterError::FailedToDetermineExtractPath => {
            UpdaterError::new("INSTALL_FAILED", err.to_string())
        }
        #[cfg(target_os = "windows")]
        PluginUpdaterError::Extract(_) => UpdaterError::new("INSTALL_FAILED", err.to_string()),
        _ => UpdaterError::new("INTERNAL", err.to_string()),
    }
}

fn format_update_date(update: &Update) -> Option<String> {
    update
        .raw_json
        .get("pub_date")
        .and_then(Value::as_str)
        .map(str::to_owned)
        .or_else(|| update.date.map(|d| d.to_string()))
}

fn update_status_from_check(current_version: String, update: Option<&Update>) -> UpdateStatus {
    match update {
        Some(info) => UpdateStatus {
            current_version: info.current_version.clone(),
            available: true,
            version: Some(info.version.clone()),
            date: format_update_date(info),
            body: info.body.clone(),
        },
        None => UpdateStatus {
            current_version,
            available: false,
            version: None,
            date: None,
            body: None,
        },
    }
}

const CLEANUP_GRACE: Duration = Duration::from_millis(1000);
const CLEANUP_POLL_INTERVAL: Duration = Duration::from_millis(25);
#[cfg(unix)]
const KILL_WAIT_GRACE: Duration = Duration::from_millis(200);

#[cfg(unix)]
fn is_process_alive(pid: i32) -> bool {
    // SAFETY: signal 0 probes process existence without delivering a signal.
    let rc = unsafe { libc::kill(pid, 0) };
    if rc != 0 {
        return false;
    }
    #[cfg(target_os = "linux")]
    if let Ok(stat) = std::fs::read_to_string(format!("/proc/{pid}/stat")) {
        if let Some(after_comm) = stat.rsplit_once(") ").map(|(_, rest)| rest) {
            if after_comm.starts_with('Z') || after_comm.starts_with('X') {
                return false;
            }
        }
    }
    true
}

#[cfg(unix)]
fn wait_for_exit_or_kill(entries: &[runner::Running], grace: Duration) {
    let deadline = Instant::now() + grace;
    loop {
        let any_alive = entries
            .iter()
            .filter_map(|r| i32::try_from(r.pid).ok())
            .any(is_process_alive);
        if !any_alive || Instant::now() >= deadline {
            break;
        }
        std::thread::sleep(CLEANUP_POLL_INTERVAL);
    }

    let mut killed_any = false;
    for running in entries {
        if let Ok(pid) = i32::try_from(running.pid) {
            if is_process_alive(pid) {
                // SAFETY: `pid` was registered as a child process started by `runner`.
                unsafe {
                    libc::kill(pid, libc::SIGKILL);
                }
                killed_any = true;
            }
        }
    }

    if killed_any {
        let kill_deadline = Instant::now() + KILL_WAIT_GRACE;
        while Instant::now() < kill_deadline {
            let any_alive = entries
                .iter()
                .filter_map(|r| i32::try_from(r.pid).ok())
                .any(is_process_alive);
            if !any_alive {
                break;
            }
            std::thread::sleep(CLEANUP_POLL_INTERVAL);
        }
    }
}

/// Signals active `pbt` child processes to cancel, terminates them via `runner::terminate_all`,
/// waits up to `grace` for cooperative exit (escalating to `SIGKILL` on Unix if needed),
/// clears the active call table, and removes temporary cancel files afterwards.
pub fn cleanup_active_calls_with_grace(calls: &Calls, grace: Duration) -> usize {
    let entries: Vec<runner::Running> = match calls.lock() {
        Ok(map) => map.values().cloned().collect(),
        Err(poisoned) => poisoned.into_inner().values().cloned().collect(),
    };
    let count = entries.len();
    if count == 0 {
        return 0;
    }
    for running in &entries {
        let _ = std::fs::write(&running.cancel_file, b"cancel\n");
    }
    runner::terminate_all(calls);
    #[cfg(unix)]
    wait_for_exit_or_kill(&entries, grace);
    #[cfg(not(unix))]
    let _ = grace;
    match calls.lock() {
        Ok(mut map) => map.clear(),
        Err(mut poisoned) => poisoned.get_mut().clear(),
    }
    for running in &entries {
        let _ = std::fs::remove_file(&running.cancel_file);
    }
    count
}

/// Signals active `pbt` child processes to cancel, terminates them via `runner::terminate_all`,
/// waits briefly for clean exit, clears the active call table, and removes temporary cancel files.
pub fn cleanup_active_calls(calls: &Calls) -> usize {
    cleanup_active_calls_with_grace(calls, CLEANUP_GRACE)
}

/// Ensures no update download/installation is currently running before restarting.
pub fn ensure_not_installing(state: &UpdaterState) -> Result<(), UpdaterError> {
    if state.is_installing() {
        return Err(UpdaterError::install_in_progress_restart());
    }
    Ok(())
}

fn build_updater(
    app: &AppHandle,
    calls: Calls,
    allow_prerelease: bool,
) -> Result<tauri_plugin_updater::Updater, UpdaterError> {
    let app_for_exit = app.clone();
    app.updater_builder()
        .version_comparator(move |current, release| {
            is_newer_release(&current, &release.version, allow_prerelease)
        })
        .on_before_exit(move || {
            app_for_exit.cleanup_before_exit();
            let _ = cleanup_active_calls(&calls);
        })
        .build()
        .map_err(|e| map_updater_error(&e))
}

/// Checks the configured updater endpoint for an available update.
#[tauri::command]
pub async fn app_check_update(
    app: AppHandle,
    state: State<'_, AppState>,
    prerelease: Option<bool>,
) -> Result<UpdateStatus, UpdaterError> {
    let pubkey = configured_pubkey(&app);
    ensure_pubkey_configured(pubkey.as_deref())?;

    let allow_prerelease = prerelease.unwrap_or(false);
    state.updater.set_prerelease(allow_prerelease);

    let updater = build_updater(&app, Arc::clone(&state.calls), allow_prerelease)?;
    let update = updater.check().await.map_err(|e| map_updater_error(&e))?;
    let current_version = app.package_info().version.to_string();
    Ok(update_status_from_check(current_version, update.as_ref()))
}

/// Downloads, verifies, and installs the available update while streaming progress events.
#[tauri::command]
pub async fn app_install_update(
    app: AppHandle,
    state: State<'_, AppState>,
    on_event: Channel<UpdateEvent>,
    prerelease: Option<bool>,
) -> Result<UpdateInstallResult, UpdaterError> {
    let pubkey = configured_pubkey(&app);
    ensure_pubkey_configured(pubkey.as_deref())?;

    if !state.updater.try_acquire_install() {
        return Err(UpdaterError::already_in_progress());
    }
    let _guard = InstallGuard {
        state: &state.updater,
    };

    let allow_prerelease = prerelease.unwrap_or_else(|| state.updater.prerelease());
    let updater = build_updater(&app, Arc::clone(&state.calls), allow_prerelease)?;
    let update = updater
        .check()
        .await
        .map_err(|e| map_updater_error(&e))?
        .ok_or_else(UpdaterError::no_update_available)?;

    let version = update.version.clone();
    let started = AtomicBool::new(false);
    let mut downloaded: u64 = 0;

    update
        .download_and_install(
            |chunk_length, content_length| {
                if !started.swap(true, Ordering::Relaxed) {
                    let _ = on_event.send(UpdateEvent::Started { content_length });
                }
                downloaded = downloaded.saturating_add(chunk_length as u64);
                let _ = on_event.send(UpdateEvent::Progress {
                    chunk_length,
                    downloaded,
                });
            },
            || {
                if !started.load(Ordering::Relaxed) {
                    let _ = on_event.send(UpdateEvent::Started {
                        content_length: Some(0),
                    });
                }
                let _ = on_event.send(UpdateEvent::Finished);
            },
        )
        .await
        .map_err(|e| map_updater_error(&e))?;

    Ok(UpdateInstallResult {
        installed: true,
        version,
        restart_required: true,
    })
}

/// Stops any active `pbt` child calls and relaunches the desktop application.
#[tauri::command]
pub async fn app_restart(app: AppHandle, state: State<'_, AppState>) -> Result<(), UpdaterError> {
    ensure_not_installing(&state.updater)?;
    let _ = cleanup_active_calls(&state.calls);
    app.restart();
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::collections::HashMap;
    use std::path::PathBuf;
    use std::sync::Mutex;

    #[test]
    fn update_status_serializes_expected_fields() {
        let available = UpdateStatus {
            current_version: "0.1.0".to_owned(),
            available: true,
            version: Some("0.2.0".to_owned()),
            date: Some("2026-11-26T00:00:00Z".to_owned()),
            body: Some("Release notes".to_owned()),
        };
        let value = serde_json::to_value(&available).unwrap_or(Value::Null);
        assert_eq!(value["current_version"], "0.1.0");
        assert_eq!(value["available"], true);
        assert_eq!(value["version"], "0.2.0");
        assert_eq!(value["date"], "2026-11-26T00:00:00Z");
        assert_eq!(value["body"], "Release notes");

        let none = UpdateStatus {
            current_version: "0.1.0".to_owned(),
            available: false,
            version: None,
            date: None,
            body: None,
        };
        let value = serde_json::to_value(&none).unwrap_or(Value::Null);
        assert_eq!(value["available"], false);
        assert!(value["version"].is_null());
        assert!(value["date"].is_null());
        assert!(value["body"].is_null());
    }

    #[test]
    fn update_events_and_install_result_serialize_expected_shapes() {
        let started = serde_json::to_value(UpdateEvent::Started {
            content_length: Some(4096),
        })
        .unwrap_or(Value::Null);
        assert_eq!(started["event"], "started");
        assert_eq!(started["content_length"], 4096);

        let progress = serde_json::to_value(UpdateEvent::Progress {
            chunk_length: 1024,
            downloaded: 2048,
        })
        .unwrap_or(Value::Null);
        assert_eq!(progress["event"], "progress");
        assert_eq!(progress["chunk_length"], 1024);
        assert_eq!(progress["downloaded"], 2048);

        let finished = serde_json::to_value(UpdateEvent::Finished).unwrap_or(Value::Null);
        assert_eq!(finished["event"], "finished");

        let result = serde_json::to_value(UpdateInstallResult {
            installed: true,
            version: "0.2.0".to_owned(),
            restart_required: true,
        })
        .unwrap_or(Value::Null);
        assert_eq!(result["installed"], true);
        assert_eq!(result["version"], "0.2.0");
        assert_eq!(result["restart_required"], true);
    }

    #[test]
    fn missing_or_empty_pubkey_returns_structured_error() {
        assert_eq!(
            ensure_pubkey_configured(None),
            Err(UpdaterError::missing_pubkey())
        );
        assert_eq!(
            ensure_pubkey_configured(Some("")),
            Err(UpdaterError::missing_pubkey())
        );
        assert_eq!(
            ensure_pubkey_configured(Some("   ")),
            Err(UpdaterError::missing_pubkey())
        );
        assert_eq!(
            ensure_pubkey_configured(Some("dW50cnVzdGVk")),
            Ok("dW50cnVzdGVk")
        );
    }

    #[test]
    fn updater_error_mapping_covers_offline_and_signature_errors() {
        assert_eq!(
            map_updater_error(&PluginUpdaterError::EmptyEndpoints).code,
            "EMPTY_ENDPOINTS"
        );
        assert_eq!(
            map_updater_error(&PluginUpdaterError::InsecureTransportProtocol).code,
            "INSECURE_TRANSPORT"
        );
        assert_eq!(
            map_updater_error(&PluginUpdaterError::Network("connection reset".to_owned())).code,
            "NETWORK_ERROR"
        );
        assert_eq!(
            map_updater_error(&PluginUpdaterError::ReleaseNotFound).code,
            "RELEASE_NOT_FOUND"
        );
        assert_eq!(
            map_updater_error(&PluginUpdaterError::MissingSignedVersion).code,
            "SIGNATURE_INVALID"
        );
        assert_eq!(
            map_updater_error(&PluginUpdaterError::DebInstallFailed).code,
            "INSTALL_FAILED"
        );
        assert_eq!(
            map_updater_error(&PluginUpdaterError::UnsupportedOs).code,
            "UNSUPPORTED_PLATFORM"
        );
    }

    #[test]
    fn prerelease_comparator_filters_prereleases_unless_enabled() {
        let Ok(current) = Version::parse("0.1.0") else {
            return;
        };
        let Ok(pre) = Version::parse("0.2.0-rc.1") else {
            return;
        };
        let Ok(stable) = Version::parse("0.2.0") else {
            return;
        };
        assert!(!is_newer_release(&current, &pre, false));
        assert!(is_newer_release(&current, &pre, true));
        assert!(is_newer_release(&current, &stable, false));
        assert!(!is_newer_release(&stable, &current, true));
    }

    #[test]
    fn tauri_conf_updater_section_deserializes_with_empty_pubkey() {
        let raw = include_str!("../tauri.conf.json");
        let parsed: Value = serde_json::from_str(raw).unwrap_or(Value::Null);
        let updater_val = parsed["plugins"]["updater"].clone();
        let cfg: Result<tauri_plugin_updater::Config, _> = serde_json::from_value(updater_val);
        assert!(cfg.is_ok());
        if let Ok(cfg) = cfg {
            assert!(cfg.pubkey.is_empty());
            assert!(!cfg.endpoints.is_empty());
        }
    }

    #[test]
    fn install_guard_prevents_concurrent_installs_and_resets_on_drop() {
        let state = UpdaterState::default();
        assert!(!state.is_installing());
        assert!(ensure_not_installing(&state).is_ok());
        assert!(state.try_acquire_install());
        {
            let _guard = InstallGuard { state: &state };
            assert!(state.is_installing());
            assert_eq!(
                ensure_not_installing(&state),
                Err(UpdaterError::install_in_progress_restart())
            );
            assert!(!state.try_acquire_install());
        }
        assert!(!state.is_installing());
        assert!(ensure_not_installing(&state).is_ok());
        assert!(state.try_acquire_install());
        state.release_install();
    }

    #[test]
    fn default_capabilities_do_not_expose_raw_updater_or_process_plugins() {
        let raw = include_str!("../capabilities/default.json");
        let parsed: Value = serde_json::from_str(raw).unwrap_or(Value::Null);
        let perms = parsed["permissions"]
            .as_array()
            .cloned()
            .unwrap_or_default();
        let names: Vec<&str> = perms.iter().filter_map(Value::as_str).collect();
        assert!(names.contains(&"core:default"));
        assert!(names.contains(&"dialog:allow-open"));
        assert!(!names
            .iter()
            .any(|p| p.starts_with("updater:") || p.starts_with("process:")));
    }

    #[cfg(unix)]
    #[test]
    fn cleanup_active_calls_terminates_running_processes_and_clears_map() {
        use std::os::unix::process::ExitStatusExt;

        let dir = std::env::temp_dir().join(format!("vt-upd03-cleanup-{}", std::process::id()));
        let _ = std::fs::create_dir_all(&dir);
        let cancel_file = dir.join("cancel-1");

        let Ok(mut child) = std::process::Command::new("sleep").arg("30").spawn() else {
            let _ = std::fs::remove_dir_all(&dir);
            return;
        };
        let pid = child.id();

        let calls: Calls = Arc::new(Mutex::new(HashMap::new()));
        if let Ok(mut map) = calls.lock() {
            map.insert(
                "c_1".to_owned(),
                runner::Running {
                    pid,
                    cancel_file: PathBuf::from(&cancel_file),
                },
            );
        }

        let started = Instant::now();
        let cleaned = cleanup_active_calls(&calls);
        assert_eq!(cleaned, 1);
        assert!(calls.lock().map(|m| m.is_empty()).unwrap_or(false));
        assert!(!cancel_file.exists());
        assert!(started.elapsed() < Duration::from_secs(5));

        let Ok(status) = child.wait() else {
            let _ = std::fs::remove_dir_all(&dir);
            return;
        };
        assert!(!status.success());
        assert_eq!(status.signal(), Some(libc::SIGTERM));
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[cfg(unix)]
    #[test]
    fn cleanup_active_calls_keeps_cancel_file_during_grace_and_escalates_sigkill() {
        use std::os::unix::process::ExitStatusExt;

        let dir = std::env::temp_dir().join(format!("vt-upd03-grace-{}", std::process::id()));
        let _ = std::fs::create_dir_all(&dir);
        let cancel_coop = dir.join("cancel-coop");
        let saw_cancel = dir.join("saw-cancel");
        let cancel_stubborn = dir.join("cancel-stubborn");

        let coop_cmd = format!(
            "trap 'if [ -f \"{}\" ]; then touch \"{}\"; fi; exit 0' TERM; while true; do sleep 0.02; done",
            cancel_coop.display(),
            saw_cancel.display()
        );
        let Ok(mut coop_child) = std::process::Command::new("sh")
            .args(["-c", &coop_cmd])
            .spawn()
        else {
            let _ = std::fs::remove_dir_all(&dir);
            return;
        };

        let Ok(mut stubborn_child) = std::process::Command::new("sh")
            .args(["-c", "trap '' TERM; while true; do sleep 0.05; done"])
            .spawn()
        else {
            let _ = coop_child.kill();
            let _ = coop_child.wait();
            let _ = std::fs::remove_dir_all(&dir);
            return;
        };

        // Give both shells a brief moment to install signal traps before signalling.
        std::thread::sleep(Duration::from_millis(50));

        let calls: Calls = Arc::new(Mutex::new(HashMap::new()));
        if let Ok(mut map) = calls.lock() {
            map.insert(
                "c_coop".to_owned(),
                runner::Running {
                    pid: coop_child.id(),
                    cancel_file: cancel_coop.clone(),
                },
            );
            map.insert(
                "c_stubborn".to_owned(),
                runner::Running {
                    pid: stubborn_child.id(),
                    cancel_file: cancel_stubborn.clone(),
                },
            );
        }

        let cleaned = cleanup_active_calls_with_grace(&calls, Duration::from_millis(200));
        assert_eq!(cleaned, 2);
        assert!(calls.lock().map(|m| m.is_empty()).unwrap_or(false));
        assert!(!cancel_coop.exists());
        assert!(!cancel_stubborn.exists());
        assert!(saw_cancel.exists());

        if let Ok(status) = coop_child.wait() {
            assert!(status.success());
        }
        if let Ok(status) = stubborn_child.wait() {
            assert_eq!(status.signal(), Some(libc::SIGKILL));
        }
        let _ = std::fs::remove_dir_all(&dir);
    }
}
