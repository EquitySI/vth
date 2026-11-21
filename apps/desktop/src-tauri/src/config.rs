//! The app's own settings: which `pbt` to run and where the data lives.

use std::fs;
use std::path::{Path, PathBuf};

use serde::{Deserialize, Serialize};

#[derive(Debug, Clone, Default, Serialize, Deserialize)]
pub struct AppConfig {
    /// Path of the `pbt` executable; `None` means search for it.
    pub pbt: Option<String>,
    /// The data directory (`--home`); `None` means the app's own data directory.
    pub home: Option<String>,
}

impl AppConfig {
    pub fn load(dir: &Path) -> AppConfig {
        fs::read_to_string(dir.join("config.json"))
            .ok()
            .and_then(|text| serde_json::from_str(&text).ok())
            .unwrap_or_default()
    }

    pub fn save(&self, dir: &Path) -> Result<(), String> {
        fs::create_dir_all(dir).map_err(|e| format!("cannot create {}: {e}", dir.display()))?;
        let text = serde_json::to_string_pretty(self).map_err(|e| e.to_string())?;
        fs::write(dir.join("config.json"), text).map_err(|e| e.to_string())
    }
}

fn is_file(path: &Path) -> bool {
    path.is_file()
}

/// The `pbt` to run: the setting, then `VT_PBT`, then a bundled sidecar next to the app, then
/// `PATH`, then a development virtualenv next to the repository.
pub fn find_pbt(config: &AppConfig) -> Option<PathBuf> {
    if let Some(path) = config.pbt.as_deref().filter(|p| !p.is_empty()) {
        let path = PathBuf::from(path);
        return is_file(&path).then_some(path);
    }
    if let Ok(path) = std::env::var("VT_PBT") {
        let path = PathBuf::from(path);
        if is_file(&path) {
            return Some(path);
        }
    }
    let name = if cfg!(windows) { "pbt.exe" } else { "pbt" };
    // A bundled sidecar sits next to the app's own executable.
    if let Some(dir) = std::env::current_exe()
        .ok()
        .and_then(|e| e.parent().map(PathBuf::from))
    {
        let bundled = dir.join(name);
        if is_file(&bundled) {
            return Some(bundled);
        }
    }
    if let Some(paths) = std::env::var_os("PATH") {
        for dir in std::env::split_paths(&paths) {
            let candidate = dir.join(name);
            if is_file(&candidate) {
                return Some(candidate);
            }
        }
    }
    let bin = if cfg!(windows) { "Scripts" } else { "bin" };
    let cwd = std::env::current_dir().ok()?;
    cwd.ancestors()
        .take(4)
        .map(|dir| dir.join(".venv").join(bin).join(name))
        .find(|candidate| is_file(candidate))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_missing_setting_file_gives_the_default() {
        let config = AppConfig::load(Path::new("/definitely/not/here"));
        assert!(config.pbt.is_none() && config.home.is_none());
    }

    #[test]
    fn a_configured_path_that_does_not_exist_finds_nothing() {
        let config = AppConfig {
            pbt: Some("/no/such/pbt".into()),
            home: None,
        };
        assert!(find_pbt(&config).is_none());
    }

    #[test]
    fn settings_round_trip() {
        let dir = std::env::temp_dir().join(format!("vt-desktop-test-{}", std::process::id()));
        let config = AppConfig {
            pbt: Some("/usr/bin/pbt".into()),
            home: Some("/data".into()),
        };
        assert!(config.save(&dir).is_ok());
        let back = AppConfig::load(&dir);
        assert_eq!(back.pbt.as_deref(), Some("/usr/bin/pbt"));
        assert_eq!(back.home.as_deref(), Some("/data"));
        let _ = fs::remove_dir_all(dir);
    }
}
