//! The commands the window may run. The list is generated from the CLI's own registry
//! (`scripts/export_cli_commands.py`), and a test keeps it in sync. A page can therefore start
//! `vth backtest` but not `vth serve`, and it cannot pass anything but `vth` arguments: there is
//! no shell and no other program.

use serde::Deserialize;

#[derive(Debug, Clone, Deserialize)]
pub struct CommandSpec {
    pub name: String,
    pub stream: bool,
}

const LIST: &str = include_str!("../allowlist.json");

fn commands() -> Vec<CommandSpec> {
    serde_json::from_str(LIST).unwrap_or_default()
}

/// The registered command an argument list starts with (the longest match, one to three words).
pub fn resolve(argv: &[String]) -> Result<CommandSpec, String> {
    let words: Vec<&str> = argv
        .iter()
        .map(String::as_str)
        .filter(|a| !a.starts_with('-'))
        .take(3)
        .collect();
    let all = commands();
    for size in [3usize, 2, 1] {
        if words.len() < size {
            continue;
        }
        let name = words[..size].join(" ");
        if let Some(found) = all.iter().find(|c| c.name == name) {
            return Ok(found.clone());
        }
    }
    Err(format!(
        "'{}' is not a command the app may run.",
        words.join(" ")
    ))
}

/// Arguments the app sets itself and the page may not.
pub fn check_flags(argv: &[String]) -> Result<(), String> {
    for arg in argv {
        let flag = arg.split('=').next().unwrap_or(arg);
        if matches!(flag, "--home" | "--json" | "--ndjson") {
            return Err(format!("{flag} is set by the app."));
        }
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn args(items: &[&str]) -> Vec<String> {
        items.iter().map(|s| (*s).to_owned()).collect()
    }

    #[test]
    fn a_registered_command_is_found_by_one_or_two_words() {
        assert_eq!(
            resolve(&args(&["backtest", "-a", "x"])).map(|c| c.name),
            Ok("backtest".into())
        );
        assert_eq!(
            resolve(&args(&["runs", "list", "--page", "2"])).map(|c| c.name),
            Ok("runs list".into())
        );
        assert!(resolve(&args(&["data", "download"])).is_ok_and(|c| c.stream));
        assert_eq!(
            resolve(&args(&["chat", "sessions", "list", "--json"])).map(|c| c.name),
            Ok("chat sessions list".into())
        );
    }

    #[test]
    fn servers_and_unknown_commands_are_refused() {
        assert!(resolve(&args(&["serve"])).is_err());
        assert!(resolve(&args(&["ui"])).is_err());
        assert!(resolve(&args(&["rm", "-rf"])).is_err());
        assert!(resolve(&args(&[])).is_err());
    }

    #[test]
    fn the_doc_of_rest_only_plugin_features_names_every_plugin_command() {
        let doc = include_str!("../../docs/rest-only-plugin-features.md");
        let listed: Vec<String> = doc
            .lines()
            .filter_map(|line| line.strip_prefix("| `plugins "))
            .filter_map(|rest| rest.split('`').next())
            .map(|name| format!("plugins {name}"))
            .collect();
        let allowed: Vec<String> = commands()
            .into_iter()
            .map(|c| c.name)
            .filter(|name| name.starts_with("plugins "))
            .collect();
        assert_eq!(listed, allowed, "update docs/rest-only-plugin-features.md");
    }

    #[test]
    fn the_app_may_run_no_command_that_changes_a_plugin() {
        // The reads of the Plugins page and a JS plugin's tab; a change stays a command a person
        // types on their own terminal (docs/rest-only-plugin-features.md).
        let reads = [
            "plugins asset",
            "plugins catalog",
            "plugins entry",
            "plugins js-datasets",
            "plugins js-file",
            "plugins js-history",
            "plugins js-list",
            "plugins list",
            "plugins offers",
            "plugins source list",
        ];
        for spec in commands()
            .into_iter()
            .filter(|c| c.name.starts_with("plugins "))
        {
            assert!(
                reads.contains(&spec.name.as_str()),
                "{} changes plugins",
                spec.name
            );
        }
        for change in [
            "install",
            "update",
            "remove",
            "pin",
            "unpin",
            "js-install",
            "js-remove",
            "js-update",
            "js-use",
            "js-pin",
            "js-unpin",
            "js-prune",
        ] {
            assert!(
                resolve(&args(&["plugins", change, "x"])).is_err(),
                "plugins {change}"
            );
        }
        assert!(resolve(&args(&[
            "plugins",
            "js-file",
            "a/b",
            "folder",
            "index.html"
        ]))
        .is_ok());
    }

    #[test]
    fn the_page_cannot_set_home_or_output_mode() {
        assert!(check_flags(&args(&["--home", "/etc"])).is_err());
        assert!(check_flags(&args(&["--json"])).is_err());
        assert!(check_flags(&args(&["--ndjson"])).is_err());
        assert!(check_flags(&args(&["--alpha", "x"])).is_ok());
    }
}
