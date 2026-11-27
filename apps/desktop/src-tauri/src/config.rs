//! The app's own settings: which `vth` to run and where the data lives.

use std::ffi::OsString;
use std::fs;
use std::path::{Path, PathBuf};

use serde::{Deserialize, Serialize};

#[derive(Debug, Clone, Default, Serialize, Deserialize)]
pub struct AppConfig {
    /// Path of the `vth` executable; `None` means search for it.
    #[serde(alias = "pbt")] // legacy name until 0.3.0
    pub cli: Option<String>,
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

/// The variables that name the program, the new one first.
const CLI_VARS: [&str; 2] = ["VT_CLI", "VT_PBT"]; // legacy name until 0.3.0

/// The program names to look for, the new command first.
fn names() -> [&'static str; 2] {
    if cfg!(windows) {
        ["vth.exe", "pbt.exe"] // legacy name until 0.3.0
    } else {
        ["vth", "pbt"] // legacy name until 0.3.0
    }
}

/// The first program found in `dirs`: every folder is tried for the new name before any for the
/// old one.
fn first_in(dirs: &[PathBuf]) -> Option<PathBuf> {
    names()
        .iter()
        .flat_map(|name| dirs.iter().map(move |dir| dir.join(name)))
        .find(|candidate| is_file(candidate))
}

/// The `vth` to run: the setting, then `CLI_VARS`, then a bundled sidecar next to the app, then
/// `PATH`, then a development virtualenv next to the repository. Each place is searched for
/// `vth` before the old command name.
pub fn find_cli(config: &AppConfig) -> Option<PathBuf> {
    let exe_dir = std::env::current_exe()
        .ok()
        .and_then(|e| e.parent().map(PathBuf::from));
    let cwd = std::env::current_dir().ok();
    search(
        config,
        &|key| std::env::var_os(key),
        exe_dir.as_deref(),
        cwd.as_deref(),
    )
}

/// `find_cli` with the environment, the app's folder and the working directory passed in.
fn search(
    config: &AppConfig,
    var: &dyn Fn(&str) -> Option<OsString>,
    exe_dir: Option<&Path>,
    cwd: Option<&Path>,
) -> Option<PathBuf> {
    if let Some(path) = config.cli.as_deref().filter(|p| !p.is_empty()) {
        let path = PathBuf::from(path);
        return is_file(&path).then_some(path);
    }
    for key in CLI_VARS {
        if let Some(path) = var(key).map(PathBuf::from).filter(|p| is_file(p)) {
            return Some(path);
        }
    }
    if let Some(found) = exe_dir.and_then(|dir| first_in(&[dir.to_path_buf()])) {
        return Some(found);
    }
    let on_path: Vec<PathBuf> = var("PATH")
        .map(|paths| std::env::split_paths(&paths).collect())
        .unwrap_or_default();
    if let Some(found) = first_in(&on_path) {
        return Some(found);
    }
    let bin = if cfg!(windows) { "Scripts" } else { "bin" };
    let venvs: Vec<PathBuf> = cwd?
        .ancestors()
        .take(4)
        .map(|dir| dir.join(".venv").join(bin))
        .collect();
    first_in(&venvs)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn scratch(name: &str) -> PathBuf {
        let dir = std::env::temp_dir().join(format!("vt-desktop-{name}-{}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        fs::create_dir_all(&dir).unwrap_or_default();
        dir
    }

    fn touch(dir: &Path, name: &str) -> PathBuf {
        fs::create_dir_all(dir).unwrap_or_default();
        let path = dir.join(name);
        fs::write(&path, "").unwrap_or_default();
        path
    }

    fn no_vars(_: &str) -> Option<OsString> {
        None
    }

    #[test]
    fn a_missing_setting_file_gives_the_default() {
        let config = AppConfig::load(Path::new("/definitely/not/here"));
        assert!(config.cli.is_none() && config.home.is_none());
    }

    #[test]
    fn a_configured_path_that_does_not_exist_finds_nothing() {
        let config = AppConfig {
            cli: Some("/no/such/vth".into()),
            home: None,
        };
        assert!(find_cli(&config).is_none());
    }

    #[test]
    fn settings_round_trip() {
        let dir = scratch("round-trip");
        let config = AppConfig {
            cli: Some("/usr/bin/vth".into()),
            home: Some("/data".into()),
        };
        assert!(config.save(&dir).is_ok());
        let back = AppConfig::load(&dir);
        assert_eq!(back.cli.as_deref(), Some("/usr/bin/vth"));
        assert_eq!(back.home.as_deref(), Some("/data"));
        let _ = fs::remove_dir_all(dir);
    }

    #[test]
    fn a_saved_old_setting_loads_as_cli_and_is_written_back_as_cli() {
        let dir = scratch("old-setting");
        let old = r#"{"pbt": "/x", "home": null}"#; // legacy name until 0.3.0
        fs::write(dir.join("config.json"), old).unwrap_or_default();
        let config = AppConfig::load(&dir);
        assert_eq!(config.cli.as_deref(), Some("/x"));
        assert!(config.save(&dir).is_ok());
        let text = fs::read_to_string(dir.join("config.json")).unwrap_or_default();
        let saved: serde_json::Value = serde_json::from_str(&text).unwrap_or_default();
        assert_eq!(saved["cli"], "/x");
        assert!(saved.get("pbt").is_none()); // legacy name until 0.3.0
        let _ = fs::remove_dir_all(dir);
    }

    #[test]
    fn the_new_command_is_tried_before_the_old_one() {
        assert_eq!(names()[0], if cfg!(windows) { "vth.exe" } else { "vth" });
        assert_eq!(names().len(), 2);
    }

    #[test]
    fn the_setting_comes_first() {
        let dir = scratch("setting");
        let chosen = touch(&dir.join("chosen"), "anything");
        let sidecar = dir.join("app");
        touch(&sidecar, names()[0]);
        let config = AppConfig {
            cli: Some(chosen.display().to_string()),
            home: None,
        };
        assert_eq!(
            search(&config, &no_vars, Some(&sidecar), None),
            Some(chosen)
        );
        let _ = fs::remove_dir_all(dir);
    }

    #[test]
    fn vt_cli_is_read_before_the_old_variable() {
        let dir = scratch("vars");
        let new = touch(&dir, "new");
        let old = touch(&dir, "old");
        let (new_var, old_var) = (new.clone().into_os_string(), old.clone().into_os_string());
        let both = |key: &str| match key {
            "VT_CLI" => Some(new_var.clone()),
            "VT_PBT" => Some(old_var.clone()), // legacy name until 0.3.0
            _ => None,
        };
        let config = AppConfig::default();
        assert_eq!(search(&config, &both, None, None), Some(new));
        let only_old = |key: &str| (key == "VT_PBT").then(|| old_var.clone()); // legacy name until 0.3.0
        assert_eq!(search(&config, &only_old, None, None), Some(old));
        let _ = fs::remove_dir_all(dir);
    }

    #[test]
    fn a_sidecar_vth_is_found_before_a_sidecar_pbt_and_before_path() {
        let dir = scratch("sidecar");
        let app = dir.join("app");
        let on_path = dir.join("bin");
        touch(&on_path, names()[0]);
        let old = touch(&app, names()[1]);
        let path = std::env::join_paths([&on_path]).unwrap_or_default();
        let vars = |key: &str| (key == "PATH").then(|| path.clone());
        let config = AppConfig::default();
        assert_eq!(search(&config, &vars, Some(&app), None), Some(old));
        let new = touch(&app, names()[0]);
        assert_eq!(search(&config, &vars, Some(&app), None), Some(new));
        let _ = fs::remove_dir_all(dir);
    }

    #[test]
    fn vth_anywhere_on_path_is_found_before_pbt() {
        let dir = scratch("path");
        let first = dir.join("first");
        let second = dir.join("second");
        touch(&first, names()[1]);
        let new = touch(&second, names()[0]);
        let path = std::env::join_paths([&first, &second]).unwrap_or_default();
        let vars = |key: &str| (key == "PATH").then(|| path.clone());
        assert_eq!(search(&AppConfig::default(), &vars, None, None), Some(new));
        let _ = fs::remove_dir_all(dir);
    }

    #[test]
    fn a_development_virtualenv_is_found_vth_first() {
        let dir = scratch("venv");
        let bin = if cfg!(windows) { "Scripts" } else { "bin" };
        let cwd = dir.join("a").join("b");
        let old = touch(&cwd.join(".venv").join(bin), names()[1]);
        let config = AppConfig::default();
        assert_eq!(search(&config, &no_vars, None, Some(&cwd)), Some(old));
        let new = touch(&dir.join("a").join(".venv").join(bin), names()[0]);
        assert_eq!(search(&config, &no_vars, None, Some(&cwd)), Some(new));
        let _ = fs::remove_dir_all(dir);
    }

    #[test]
    fn a_virtualenv_more_than_three_folders_up_is_not_used() {
        let dir = scratch("venv-far");
        let bin = if cfg!(windows) { "Scripts" } else { "bin" };
        let venv = touch(&dir.join(".venv").join(bin), names()[0]);
        let three_below = dir.join("a").join("b").join("c");
        let four_below = three_below.join("d");
        fs::create_dir_all(&four_below).unwrap_or_default();
        let config = AppConfig::default();
        assert_eq!(
            search(&config, &no_vars, None, Some(&three_below)),
            Some(venv)
        );
        assert_eq!(search(&config, &no_vars, None, Some(&four_below)), None);
        let _ = fs::remove_dir_all(dir);
    }
}
