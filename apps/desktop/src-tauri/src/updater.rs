//! Self-updating from the releases of the public core with `tauri-plugin-updater`, and a restart
//! that first ends every running `pbt` call.
//!
//! The app sends a request only when the window calls `app_check_update` or
//! `app_install_update`: a GET of the manifest at the endpoint in `tauri.conf.json`, then a GET of
//! the artifact that manifest names, which must lie under [`RELEASE_DOWNLOADS`].

use std::collections::{HashMap, HashSet};
use std::fmt;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, MutexGuard, PoisonError};
use std::time::{Duration, Instant};

use semver::Version;
use serde::Serialize;
use serde_json::Value;
use tauri::ipc::Channel;
use tauri::{AppHandle, State, Url};
use tauri_plugin_updater::{Error as PluginUpdaterError, Update, UpdaterExt};

use crate::runner::{self, Calls, Running};
use crate::AppState;

/// The only place an update artifact may be downloaded from.
pub const RELEASE_DOWNLOADS: &str = "https://github.com/EquitySI/vth-oss/releases/download/";

/// Set while the app ends its calls to exit or restart. A call that starts then is ended at once.
pub type Closing = Arc<AtomicBool>;

/// Whether a download or install runs, or a restart has begun, and the prerelease choice.
#[derive(Default)]
pub struct UpdaterState {
    busy: AtomicBool,
    prerelease: AtomicBool,
}

impl UpdaterState {
    fn set_prerelease(&self, enabled: bool) {
        self.prerelease.store(enabled, Ordering::Relaxed);
    }

    fn prerelease(&self) -> bool {
        self.prerelease.load(Ordering::Relaxed)
    }

    fn try_acquire(&self) -> bool {
        self.busy
            .compare_exchange(false, true, Ordering::SeqCst, Ordering::SeqCst)
            .is_ok()
    }

    fn release(&self) {
        self.busy.store(false, Ordering::SeqCst);
    }

    /// Takes the slot for an install; it is given back when the guard is dropped.
    fn begin_install(&self) -> Result<InstallGuard<'_>, UpdaterError> {
        if !self.try_acquire() {
            return Err(UpdaterError::already_in_progress());
        }
        Ok(InstallGuard { state: self })
    }

    /// Takes the slot for a restart and keeps it, so no install can start while calls are ended.
    fn begin_restart(&self) -> Result<(), UpdaterError> {
        if !self.try_acquire() {
            return Err(UpdaterError::install_in_progress_restart());
        }
        Ok(())
    }
}

struct InstallGuard<'a> {
    state: &'a UpdaterState,
}

impl Drop for InstallGuard<'_> {
    fn drop(&mut self) {
        self.state.release();
    }
}

/// Structured error returned by updater commands.
#[derive(Debug, Clone, Serialize, PartialEq, Eq)]
pub struct UpdaterError {
    pub code: String,
    pub message: String,
}

impl UpdaterError {
    fn new(code: impl Into<String>, message: impl Into<String>) -> Self {
        Self {
            code: code.into(),
            message: message.into(),
        }
    }

    fn missing_pubkey() -> Self {
        Self::new(
            "MISSING_PUBKEY",
            "Updater public key is not configured for this build.",
        )
    }

    fn no_update_available() -> Self {
        Self::new("NO_UPDATE_AVAILABLE", "No update is currently available.")
    }

    fn already_in_progress() -> Self {
        Self::new(
            "ALREADY_IN_PROGRESS",
            "An update download, installation or restart is already in progress.",
        )
    }

    fn install_in_progress_restart() -> Self {
        Self::new(
            "INSTALL_IN_PROGRESS",
            "Cannot restart while an update installation or another restart is in progress.",
        )
    }

    fn untrusted_download() -> Self {
        Self::new(
            "UNTRUSTED_DOWNLOAD_URL",
            "The update manifest names a download outside the public core releases.",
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

/// Progress event streamed by `app_install_update`. Every event carries the total length (when
/// the server gives it) and the bytes downloaded so far.
#[derive(Debug, Clone, Serialize, PartialEq, Eq)]
#[serde(tag = "event", rename_all = "snake_case")]
pub enum UpdateEvent {
    Started {
        content_length: Option<u64>,
        downloaded: u64,
    },
    Progress {
        chunk_length: usize,
        content_length: Option<u64>,
        downloaded: u64,
    },
    Finished {
        content_length: Option<u64>,
        downloaded: u64,
    },
}

/// Turns the plugin's download callbacks into [`UpdateEvent`]s.
#[derive(Default)]
struct DownloadProgress {
    started: bool,
    content_length: Option<u64>,
    downloaded: u64,
}

impl DownloadProgress {
    fn started(&mut self) -> Option<UpdateEvent> {
        if self.started {
            return None;
        }
        self.started = true;
        Some(UpdateEvent::Started {
            content_length: self.content_length,
            downloaded: self.downloaded,
        })
    }

    fn chunk(&mut self, chunk_length: usize, content_length: Option<u64>) -> Vec<UpdateEvent> {
        self.content_length = content_length.or(self.content_length);
        let mut events: Vec<UpdateEvent> = self.started().into_iter().collect();
        self.downloaded = self.downloaded.saturating_add(chunk_length as u64);
        events.push(UpdateEvent::Progress {
            chunk_length,
            content_length: self.content_length,
            downloaded: self.downloaded,
        });
        events
    }

    fn finish(&mut self) -> Vec<UpdateEvent> {
        let mut events: Vec<UpdateEvent> = self.started().into_iter().collect();
        events.push(UpdateEvent::Finished {
            content_length: self.content_length,
            downloaded: self.downloaded,
        });
        events
    }
}

/// Result of `app_install_update`.
#[derive(Debug, Clone, Serialize, PartialEq, Eq)]
pub struct UpdateInstallResult {
    pub installed: bool,
    pub version: String,
    pub restart_required: bool,
}

fn ensure_pubkey_configured(pubkey: Option<&str>) -> Result<&str, UpdaterError> {
    match pubkey.map(str::trim).filter(|s| !s.is_empty()) {
        Some(key) => Ok(key),
        None => Err(UpdaterError::missing_pubkey()),
    }
}

/// `plugins.updater.pubkey` of the app config; the release build writes it.
fn configured_pubkey(app: &AppHandle) -> Option<String> {
    app.config()
        .plugins
        .0
        .get("updater")
        .and_then(|v| v.get("pubkey"))
        .and_then(Value::as_str)
        .map(str::to_owned)
}

fn is_newer_release(current: &Version, candidate: &Version, allow_prerelease: bool) -> bool {
    if !allow_prerelease && !candidate.pre.is_empty() {
        return false;
    }
    candidate > current
}

/// Accepts only an HTTPS download under [`RELEASE_DOWNLOADS`], with no credentials, port, query
/// or fragment, so the manifest cannot send the app anywhere else.
fn ensure_release_download(url: &Url) -> Result<(), UpdaterError> {
    let plain = url.username().is_empty()
        && url.password().is_none()
        && url.port().is_none()
        && url.query().is_none()
        && url.fragment().is_none();
    if plain && url.as_str().starts_with(RELEASE_DOWNLOADS) {
        Ok(())
    } else {
        Err(UpdaterError::untrusted_download())
    }
}

fn request_error(unreachable: bool) -> UpdaterError {
    if unreachable {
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

/// Maps a plugin error to a code the window can act on, without its URLs or headers.
fn map_updater_error(err: &PluginUpdaterError) -> UpdaterError {
    match err {
        PluginUpdaterError::EmptyEndpoints => {
            UpdaterError::new("EMPTY_ENDPOINTS", "No updater endpoints are configured.")
        }
        PluginUpdaterError::InsecureTransportProtocol => {
            UpdaterError::new("INSECURE_TRANSPORT", "Updater endpoint must use HTTPS.")
        }
        PluginUpdaterError::Reqwest(req_err) => {
            request_error(req_err.is_connect() || req_err.is_timeout())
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

/// Records a started call. While the app is closing the call is asked to stop and ended at once;
/// it stays in the table so the cleanup still waits for it.
pub fn track(calls: &Calls, closing: &AtomicBool, id: String, running: Running) {
    let mut map = lock(calls);
    if closing.load(Ordering::SeqCst) {
        let _ = std::fs::write(&running.cancel_file, b"cancel\n");
        runner::terminate(running.pid);
    }
    map.insert(id, running);
}

/// The call table, also after a thread panicked while holding it: ending calls must not stop.
fn lock(calls: &Calls) -> MutexGuard<'_, HashMap<String, Running>> {
    calls.lock().unwrap_or_else(PoisonError::into_inner)
}

/// Lets calls start normally again, after an exit that did not happen.
fn reopen(calls: &Calls, closing: &AtomicBool) {
    let _map = lock(calls);
    closing.store(false, Ordering::SeqCst);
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
fn any_alive(entries: &[(String, Running)]) -> bool {
    entries
        .iter()
        .filter_map(|(_, r)| i32::try_from(r.pid).ok())
        .any(is_process_alive)
}

#[cfg(unix)]
fn wait_for_exit_or_kill(entries: &[(String, Running)], grace: Duration) {
    let deadline = Instant::now() + grace;
    while any_alive(entries) && Instant::now() < deadline {
        std::thread::sleep(CLEANUP_POLL_INTERVAL);
    }

    let mut killed_any = false;
    for (_, running) in entries {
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
        while any_alive(entries) && Instant::now() < kill_deadline {
            std::thread::sleep(CLEANUP_POLL_INTERVAL);
        }
    }
}

/// Asks `entries` to stop, signals every call in the table and waits for `entries` to end.
fn end_calls(calls: &Calls, entries: &[(String, Running)], grace: Duration) {
    for (_, running) in entries {
        let _ = std::fs::write(&running.cancel_file, b"cancel\n");
    }
    runner::terminate_all(calls);
    #[cfg(unix)]
    wait_for_exit_or_kill(entries, grace);
    #[cfg(not(unix))]
    let _ = grace;
}

/// Ends every running call before an exit or restart and returns how many it ended. It marks the
/// app as closing, asks each call to stop through its cancel file, signals it, waits up to `grace`
/// (then `SIGKILL` on Unix), and repeats for calls that started meanwhile. Only the ended calls
/// leave the table.
fn cleanup_active_calls_with_grace(calls: &Calls, closing: &AtomicBool, grace: Duration) -> usize {
    let mut ended: HashSet<String> = HashSet::new();
    loop {
        let batch: Vec<(String, Running)> = {
            let map = lock(calls);
            closing.store(true, Ordering::SeqCst);
            map.iter()
                .filter(|(id, _)| !ended.contains(*id))
                .map(|(id, running)| (id.clone(), running.clone()))
                .collect()
        };
        if batch.is_empty() {
            break;
        }
        end_calls(calls, &batch, grace);
        ended.extend(batch.into_iter().map(|(id, _)| id));
    }

    let mut map = lock(calls);
    for id in &ended {
        if let Some(running) = map.remove(id) {
            let _ = std::fs::remove_file(&running.cancel_file);
        }
    }
    ended.len()
}

pub fn cleanup_active_calls(calls: &Calls, closing: &AtomicBool) -> usize {
    cleanup_active_calls_with_grace(calls, closing, CLEANUP_GRACE)
}

fn build_updater(
    app: &AppHandle,
    calls: Calls,
    closing: Closing,
    before_exit_ran: Arc<AtomicBool>,
    allow_prerelease: bool,
) -> Result<tauri_plugin_updater::Updater, UpdaterError> {
    let app_for_exit = app.clone();
    app.updater_builder()
        .version_comparator(move |current, release| {
            is_newer_release(&current, &release.version, allow_prerelease)
        })
        .on_before_exit(move || {
            before_exit_ran.store(true, Ordering::SeqCst);
            app_for_exit.cleanup_before_exit();
            let _ = cleanup_active_calls(&calls, &closing);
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
    ensure_pubkey_configured(configured_pubkey(&app).as_deref())?;

    let allow_prerelease = prerelease.unwrap_or(false);
    state.updater.set_prerelease(allow_prerelease);

    let updater = build_updater(
        &app,
        Arc::clone(&state.calls),
        Arc::clone(&state.closing),
        Arc::new(AtomicBool::new(false)),
        allow_prerelease,
    )?;
    let update = updater.check().await.map_err(|e| map_updater_error(&e))?;
    let current_version = app.package_info().version.to_string();
    Ok(update_status_from_check(current_version, update.as_ref()))
}

/// Downloads, verifies and installs the available update while streaming progress events.
#[tauri::command]
pub async fn app_install_update(
    app: AppHandle,
    state: State<'_, AppState>,
    on_event: Channel<UpdateEvent>,
    prerelease: Option<bool>,
) -> Result<UpdateInstallResult, UpdaterError> {
    ensure_pubkey_configured(configured_pubkey(&app).as_deref())?;
    let _guard = state.updater.begin_install()?;

    let allow_prerelease = prerelease.unwrap_or_else(|| state.updater.prerelease());
    let before_exit_ran = Arc::new(AtomicBool::new(false));
    let updater = build_updater(
        &app,
        Arc::clone(&state.calls),
        Arc::clone(&state.closing),
        Arc::clone(&before_exit_ran),
        allow_prerelease,
    )?;
    let update = updater
        .check()
        .await
        .map_err(|e| map_updater_error(&e))?
        .ok_or_else(UpdaterError::no_update_available)?;
    ensure_release_download(&update.download_url)?;

    let version = update.version.clone();
    let progress = std::sync::Mutex::new(DownloadProgress::default());
    let send = |events: Vec<UpdateEvent>| {
        for event in events {
            let _ = on_event.send(event);
        }
    };
    let installed = update
        .download_and_install(
            |chunk_length, content_length| {
                if let Ok(mut progress) = progress.lock() {
                    send(progress.chunk(chunk_length, content_length));
                }
            },
            || {
                if let Ok(mut progress) = progress.lock() {
                    send(progress.finish());
                }
            },
        )
        .await;
    if let Err(err) = installed {
        if before_exit_ran.load(Ordering::SeqCst) {
            reopen(&state.calls, &state.closing);
        }
        return Err(map_updater_error(&err));
    }

    Ok(UpdateInstallResult {
        installed: true,
        version,
        restart_required: true,
    })
}

/// Ends every running `pbt` call and relaunches the app. It holds the install slot from the
/// start, so no install can begin during the cleanup.
#[tauri::command]
pub async fn app_restart(app: AppHandle, state: State<'_, AppState>) -> Result<(), UpdaterError> {
    state.updater.begin_restart()?;
    let calls = Arc::clone(&state.calls);
    let closing = Arc::clone(&state.closing);
    let cleaned =
        tauri::async_runtime::spawn_blocking(move || cleanup_active_calls(&calls, &closing)).await;
    if cleaned.is_err() {
        reopen(&state.calls, &state.closing);
        state.updater.release();
        return Err(UpdaterError::new(
            "INTERNAL",
            "The running calls could not be ended, so the app did not restart.",
        ));
    }
    app.restart();
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::path::{Path, PathBuf};
    use std::sync::Mutex;

    const MANIFEST: &str =
        "https://github.com/EquitySI/vth-oss/releases/latest/download/latest.json";

    fn table() -> Calls {
        Arc::new(Mutex::new(HashMap::new()))
    }

    fn running(pid: u32, cancel_file: &Path) -> Running {
        Running {
            pid,
            cancel_file: cancel_file.to_path_buf(),
        }
    }

    fn ids(calls: &Calls) -> Vec<String> {
        let mut ids: Vec<String> = calls
            .lock()
            .map(|m| m.keys().cloned().collect())
            .unwrap_or_default();
        ids.sort();
        ids
    }

    fn json(value: impl Serialize) -> Value {
        serde_json::to_value(value).unwrap_or(Value::Null)
    }

    fn scratch(name: &str) -> PathBuf {
        let dir = std::env::temp_dir().join(format!("vt-upd06-{name}-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        let _ = std::fs::create_dir_all(&dir);
        dir
    }

    /// Waits up to 10 s for `path` to exist.
    fn wait_for(path: &Path) -> bool {
        let deadline = Instant::now() + Duration::from_secs(10);
        while !path.exists() {
            if Instant::now() >= deadline {
                return false;
            }
            std::thread::sleep(Duration::from_millis(10));
        }
        true
    }

    #[test]
    fn update_status_serializes_expected_fields() {
        let available = json(UpdateStatus {
            current_version: "0.1.0".to_owned(),
            available: true,
            version: Some("0.2.0".to_owned()),
            date: Some("2026-11-26T00:00:00Z".to_owned()),
            body: Some("Release notes".to_owned()),
        });
        assert_eq!(available["current_version"], "0.1.0");
        assert_eq!(available["available"], true);
        assert_eq!(available["version"], "0.2.0");
        assert_eq!(available["date"], "2026-11-26T00:00:00Z");
        assert_eq!(available["body"], "Release notes");

        let none = json(update_status_from_check("0.1.0".to_owned(), None));
        assert_eq!(none["current_version"], "0.1.0");
        assert_eq!(none["available"], false);
        assert!(none["version"].is_null());
        assert!(none["date"].is_null());
        assert!(none["body"].is_null());
    }

    #[test]
    fn every_progress_event_carries_event_content_length_and_downloaded() {
        let mut progress = DownloadProgress::default();
        let mut events = progress.chunk(1024, Some(4096));
        events.extend(progress.chunk(2048, Some(4096)));
        events.extend(progress.finish());
        let values: Vec<Value> = events.into_iter().map(json).collect();

        let names: Vec<&str> = values.iter().filter_map(|v| v["event"].as_str()).collect();
        assert_eq!(names, ["started", "progress", "progress", "finished"]);
        for value in &values {
            assert_eq!(value["content_length"], 4096, "{value}");
            assert!(value["downloaded"].is_u64(), "{value}");
        }
        assert_eq!(values[0]["downloaded"], 0);
        assert_eq!(values[1]["chunk_length"], 1024);
        assert_eq!(values[1]["downloaded"], 1024);
        assert_eq!(values[2]["chunk_length"], 2048);
        assert_eq!(values[2]["downloaded"], 3072);
        assert_eq!(values[3]["downloaded"], 3072);
    }

    #[test]
    fn progress_without_a_known_length_or_any_chunk_still_has_every_field() {
        let mut progress = DownloadProgress::default();
        let values: Vec<Value> = progress.finish().into_iter().map(json).collect();
        assert_eq!(values.len(), 2);
        assert_eq!(values[0]["event"], "started");
        assert_eq!(values[1]["event"], "finished");
        for value in &values {
            let fields = value.as_object().map(|o| o.len()).unwrap_or(0);
            assert_eq!(fields, 3, "{value}");
            assert!(value["content_length"].is_null(), "{value}");
            assert_eq!(value["downloaded"], 0, "{value}");
        }

        let mut unknown = DownloadProgress::default();
        let events: Vec<Value> = unknown.chunk(10, None).into_iter().map(json).collect();
        assert!(events[1]["content_length"].is_null());
        assert_eq!(events[1]["downloaded"], 10);
    }

    #[test]
    fn install_result_serializes_expected_shape() {
        let result = json(UpdateInstallResult {
            installed: true,
            version: "0.2.0".to_owned(),
            restart_required: true,
        });
        assert_eq!(result["installed"], true);
        assert_eq!(result["version"], "0.2.0");
        assert_eq!(result["restart_required"], true);
    }

    #[test]
    fn missing_or_empty_pubkey_returns_structured_error() {
        for missing in [None, Some(""), Some("   ")] {
            assert_eq!(
                ensure_pubkey_configured(missing),
                Err(UpdaterError::missing_pubkey())
            );
        }
        assert_eq!(
            ensure_pubkey_configured(Some(" dW50cnVzdGVk ")),
            Ok("dW50cnVzdGVk")
        );
    }

    #[test]
    fn unreachable_server_is_offline_and_other_request_errors_are_network_errors() {
        let offline = request_error(true);
        assert_eq!(offline.code, "OFFLINE");
        assert!(offline.message.contains("network connection"));
        assert_eq!(request_error(false).code, "NETWORK_ERROR");
    }

    #[test]
    fn updater_error_mapping_covers_each_failure_class() {
        let cases = [
            (PluginUpdaterError::EmptyEndpoints, "EMPTY_ENDPOINTS"),
            (
                PluginUpdaterError::InsecureTransportProtocol,
                "INSECURE_TRANSPORT",
            ),
            (
                PluginUpdaterError::Network("connection reset".to_owned()),
                "NETWORK_ERROR",
            ),
            (PluginUpdaterError::ReleaseNotFound, "RELEASE_NOT_FOUND"),
            (
                PluginUpdaterError::MissingSignedVersion,
                "SIGNATURE_INVALID",
            ),
            (
                PluginUpdaterError::AuthenticationFailed,
                "INSTALL_CANCELLED",
            ),
            (PluginUpdaterError::DebInstallFailed, "INSTALL_FAILED"),
            (PluginUpdaterError::UnsupportedOs, "UNSUPPORTED_PLATFORM"),
        ];
        for (err, code) in cases {
            assert_eq!(map_updater_error(&err).code, code, "{err}");
        }
    }

    #[test]
    fn prerelease_comparator_filters_prereleases_unless_enabled() {
        let parse = |v: &str| Version::parse(v).unwrap_or_else(|_| Version::new(0, 0, 0));
        let current = parse("0.1.0");
        let pre = parse("0.2.0-rc.1");
        let stable = parse("0.2.0");
        assert!(!is_newer_release(&current, &pre, false));
        assert!(is_newer_release(&current, &pre, true));
        assert!(is_newer_release(&current, &stable, false));
        assert!(!is_newer_release(&stable, &current, true));
        assert!(!is_newer_release(&stable, &stable, true));
    }

    #[test]
    fn the_only_endpoint_is_the_public_core_manifest() {
        let raw = include_str!("../tauri.conf.json");
        let parsed: Value = serde_json::from_str(raw).unwrap_or(Value::Null);
        let section = parsed["plugins"]["updater"].clone();
        let cfg: Result<tauri_plugin_updater::Config, _> = serde_json::from_value(section);
        let Ok(cfg) = cfg else {
            panic!("plugins.updater does not deserialize");
        };
        let endpoints: Vec<&str> = cfg.endpoints.iter().map(Url::as_str).collect();
        assert_eq!(endpoints, [MANIFEST]);
        assert!(cfg.pubkey.is_empty(), "the release build writes the key");
        assert!(!cfg.dangerous_insecure_transport_protocol);
        assert!(!cfg.dangerous_accept_invalid_certs);
        assert!(!cfg.dangerous_accept_invalid_hostnames);
    }

    #[test]
    fn downloads_are_accepted_only_under_the_public_core_releases() {
        let check = |raw: &str| {
            Url::parse(raw)
                .map_err(|_| UpdaterError::untrusted_download())
                .and_then(|url| ensure_release_download(&url))
        };
        assert_eq!(
            check("https://github.com/EquitySI/vth-oss/releases/download/v0.2.0/app.tar.gz"),
            Ok(())
        );
        assert_eq!(
            check("https://GitHub.com:443/EquitySI/vth-oss/releases/download/v0.2.0/app.msi"),
            Ok(())
        );
        for bad in [
            "http://github.com/EquitySI/vth-oss/releases/download/v0.2.0/app.tar.gz",
            "https://github.com/EquitySI/vth/releases/download/v0.2.0/app.tar.gz",
            "https://github.com/EquitySI/vth-oss-fork/releases/download/v0.2.0/app.tar.gz",
            "https://github.com/EquitySI/vth-oss/releases/download/../../../x/app.tar.gz",
            "https://github.com/EquitySI/vth-oss/releases/download/%2e%2e/%2e%2e/x/app",
            "https://github.com.evil.example/EquitySI/vth-oss/releases/download/v1/app",
            "https://github.com@evil.example/EquitySI/vth-oss/releases/download/v1/app",
            "https://user:pw@github.com/EquitySI/vth-oss/releases/download/v1/app",
            "https://github.com:8443/EquitySI/vth-oss/releases/download/v1/app",
            "https://github.com/EquitySI/vth-oss/releases/download/v1/app?id=1",
            "https://github.com/EquitySI/vth-oss/releases/download/v1/app#x",
            "https://objects.githubusercontent.com/EquitySI/vth-oss/releases/download/v1/app",
        ] {
            assert_eq!(check(bad), Err(UpdaterError::untrusted_download()), "{bad}");
        }
    }

    #[test]
    fn an_install_takes_the_slot_until_its_guard_drops() {
        let state = UpdaterState::default();
        {
            let guard = state.begin_install();
            assert!(guard.is_ok());
            assert_eq!(
                state.begin_install().err(),
                Some(UpdaterError::already_in_progress())
            );
            assert_eq!(
                state.begin_restart(),
                Err(UpdaterError::install_in_progress_restart())
            );
        }
        assert!(state.begin_install().is_ok());
    }

    #[test]
    fn a_restart_holds_the_slot_so_no_install_or_second_restart_starts() {
        let state = UpdaterState::default();
        assert_eq!(state.begin_restart(), Ok(()));
        assert_eq!(
            state.begin_install().err(),
            Some(UpdaterError::already_in_progress())
        );
        assert_eq!(
            state.begin_restart(),
            Err(UpdaterError::install_in_progress_restart())
        );
        assert_eq!(
            state.begin_install().err(),
            Some(UpdaterError::already_in_progress())
        );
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
        assert_eq!(names, ["core:default", "dialog:allow-open"]);
    }

    #[test]
    fn a_call_tracked_while_open_is_recorded_and_not_signalled() {
        let dir = scratch("open");
        let cancel = dir.join("cancel");
        let calls = table();
        let closing = AtomicBool::new(false);
        track(
            &calls,
            &closing,
            "c_1".to_owned(),
            running(u32::MAX, &cancel),
        );
        assert_eq!(ids(&calls), ["c_1"]);
        assert!(!cancel.exists());
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn cleanup_of_an_empty_table_marks_the_app_closing_and_reopen_clears_it() {
        let calls = table();
        let closing = AtomicBool::new(false);
        assert_eq!(
            cleanup_active_calls_with_grace(&calls, &closing, Duration::ZERO),
            0
        );
        assert!(closing.load(Ordering::SeqCst));
        reopen(&calls, &closing);
        assert!(!closing.load(Ordering::SeqCst));
    }

    #[test]
    fn tracking_and_cleanup_survive_a_poisoned_table() {
        let calls = table();
        let poisoner = Arc::clone(&calls);
        let _ = std::thread::spawn(move || {
            let _held = poisoner.lock();
            panic!("poison the table");
        })
        .join();
        assert!(calls.is_poisoned());
        let closing = AtomicBool::new(false);
        track(
            &calls,
            &closing,
            "c_1".to_owned(),
            running(u32::MAX, Path::new("unused")),
        );
        assert_eq!(lock(&calls).len(), 1);
        lock(&calls).clear();
        assert_eq!(
            cleanup_active_calls_with_grace(&calls, &closing, Duration::ZERO),
            0
        );
        assert!(closing.load(Ordering::SeqCst));
    }

    #[cfg(unix)]
    #[test]
    fn cleanup_active_calls_terminates_running_processes_and_clears_map() {
        use std::os::unix::process::ExitStatusExt;

        let dir = scratch("cleanup");
        let cancel = dir.join("cancel-1");
        let Ok(mut child) = std::process::Command::new("sleep").arg("30").spawn() else {
            panic!("cannot start sleep");
        };
        let calls = table();
        let closing = AtomicBool::new(false);
        track(
            &calls,
            &closing,
            "c_1".to_owned(),
            running(child.id(), &cancel),
        );

        let started = Instant::now();
        assert_eq!(cleanup_active_calls(&calls, &closing), 1);
        assert!(ids(&calls).is_empty());
        assert!(!cancel.exists());
        assert!(started.elapsed() < Duration::from_secs(5));
        let status = child.wait().ok().and_then(|s| s.signal());
        assert_eq!(status, Some(libc::SIGTERM));
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[cfg(unix)]
    #[test]
    fn cleanup_active_calls_keeps_cancel_file_during_grace_and_escalates_sigkill() {
        use std::os::unix::process::ExitStatusExt;

        let dir = scratch("grace");
        let cancel_coop = dir.join("cancel-coop");
        let saw_cancel = dir.join("saw-cancel");
        let cancel_stubborn = dir.join("cancel-stubborn");
        let coop_ready = dir.join("coop-ready");
        let stubborn_ready = dir.join("stubborn-ready");

        let coop_script = format!(
            "trap 'if [ -f \"{}\" ]; then touch \"{}\"; fi; exit 0' TERM; touch \"{}\"; \
             while true; do sleep 0.02; done",
            cancel_coop.display(),
            saw_cancel.display(),
            coop_ready.display()
        );
        let stubborn_script = format!(
            "trap '' TERM; touch \"{}\"; while true; do sleep 0.05; done",
            stubborn_ready.display()
        );
        let Ok(mut coop) = std::process::Command::new("sh")
            .args(["-c", &coop_script])
            .spawn()
        else {
            panic!("cannot start sh");
        };
        let Ok(mut stubborn) = std::process::Command::new("sh")
            .args(["-c", &stubborn_script])
            .spawn()
        else {
            let _ = coop.kill();
            panic!("cannot start sh");
        };
        assert!(wait_for(&coop_ready) && wait_for(&stubborn_ready));

        let calls = table();
        let closing = AtomicBool::new(false);
        track(
            &calls,
            &closing,
            "c_coop".to_owned(),
            running(coop.id(), &cancel_coop),
        );
        track(
            &calls,
            &closing,
            "c_stubborn".to_owned(),
            running(stubborn.id(), &cancel_stubborn),
        );

        let cleaned = cleanup_active_calls_with_grace(&calls, &closing, Duration::from_secs(2));
        assert_eq!(cleaned, 2);
        assert!(ids(&calls).is_empty());
        assert!(!cancel_coop.exists());
        assert!(!cancel_stubborn.exists());
        assert!(saw_cancel.exists());
        assert!(coop.wait().map(|s| s.success()).unwrap_or(false));
        let status = stubborn.wait().ok().and_then(|s| s.signal());
        assert_eq!(status, Some(libc::SIGKILL));
        let _ = std::fs::remove_dir_all(&dir);
    }

    /// R1: a call that starts while the cleanup waits for an earlier one is ended too, and the
    /// cleanup does not return before it is gone.
    #[cfg(unix)]
    #[test]
    fn a_call_started_during_the_cleanup_wait_is_ended_before_cleanup_returns() {
        use std::os::unix::process::ExitStatusExt;

        let dir = scratch("late");
        let slow_ready = dir.join("slow-ready");
        let slow_signalled = dir.join("slow-signalled");
        let late_tracked = dir.join("late-tracked");
        let slow_script = format!(
            "trap 'touch \"{}\"; while [ ! -f \"{}\" ]; do sleep 0.02; done; exit 0' TERM; \
             touch \"{}\"; while true; do sleep 0.02; done",
            slow_signalled.display(),
            late_tracked.display(),
            slow_ready.display()
        );
        let Ok(mut slow) = std::process::Command::new("sh")
            .args(["-c", &slow_script])
            .spawn()
        else {
            panic!("cannot start sh");
        };
        assert!(wait_for(&slow_ready));

        let calls = table();
        let closing: Closing = Arc::new(AtomicBool::new(false));
        track(
            &calls,
            &closing,
            "c_slow".to_owned(),
            running(slow.id(), &dir.join("cancel-slow")),
        );

        let late = std::thread::spawn({
            let calls = Arc::clone(&calls);
            let closing = Arc::clone(&closing);
            let dir = dir.clone();
            move || {
                if !wait_for(&slow_signalled) {
                    return None;
                }
                let child = std::process::Command::new("sleep").arg("30").spawn().ok()?;
                let cancel = dir.join("cancel-late");
                track(
                    &calls,
                    &closing,
                    "c_late".to_owned(),
                    running(child.id(), &cancel),
                );
                let _ = std::fs::write(&late_tracked, b"");
                Some(child)
            }
        });

        let cleaned = cleanup_active_calls_with_grace(&calls, &closing, Duration::from_secs(10));
        let Ok(Some(mut late)) = late.join() else {
            let _ = slow.kill();
            panic!("the late call did not start");
        };
        assert_eq!(cleaned, 2);
        assert!(ids(&calls).is_empty());
        assert!(slow.wait().map(|s| s.success()).unwrap_or(false));
        let status = late.wait().ok().and_then(|s| s.signal());
        assert_eq!(status, Some(libc::SIGTERM));
        assert!(!dir.join("cancel-late").exists());
        let _ = std::fs::remove_dir_all(&dir);
    }

    /// R1: once the cleanup has run, a call that still starts is asked to stop and ended at once,
    /// and stays in the table for the exit pass.
    #[cfg(unix)]
    #[test]
    fn a_call_started_after_the_cleanup_is_ended_at_once_and_kept_for_the_exit_pass() {
        use std::os::unix::process::ExitStatusExt;

        let dir = scratch("after");
        let cancel = dir.join("cancel-after");
        let calls = table();
        let closing = AtomicBool::new(false);
        assert_eq!(
            cleanup_active_calls_with_grace(&calls, &closing, Duration::ZERO),
            0
        );

        let Ok(mut child) = std::process::Command::new("sleep").arg("30").spawn() else {
            panic!("cannot start sleep");
        };
        track(
            &calls,
            &closing,
            "c_after".to_owned(),
            running(child.id(), &cancel),
        );
        assert!(cancel.exists());
        assert_eq!(ids(&calls), ["c_after"]);

        let cleaned = cleanup_active_calls_with_grace(&calls, &closing, Duration::from_secs(5));
        assert_eq!(cleaned, 1);
        assert!(ids(&calls).is_empty());
        assert!(!cancel.exists());
        let status = child.wait().ok().and_then(|s| s.signal());
        assert_eq!(status, Some(libc::SIGTERM));
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[cfg(unix)]
    #[test]
    fn after_reopen_a_new_call_runs_normally() {
        let dir = scratch("reopen");
        let cancel = dir.join("cancel");
        let Ok(mut child) = std::process::Command::new("sleep").arg("30").spawn() else {
            panic!("cannot start sleep");
        };
        let calls = table();
        let closing = AtomicBool::new(false);
        assert_eq!(
            cleanup_active_calls_with_grace(&calls, &closing, Duration::ZERO),
            0
        );
        reopen(&calls, &closing);
        track(
            &calls,
            &closing,
            "c_1".to_owned(),
            running(child.id(), &cancel),
        );
        std::thread::sleep(Duration::from_millis(100));
        assert!(matches!(child.try_wait(), Ok(None)));
        assert!(!cancel.exists());
        let _ = child.kill();
        let _ = child.wait();
        let _ = std::fs::remove_dir_all(&dir);
    }
}
