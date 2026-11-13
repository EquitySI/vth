//! Architecture checks for `vt-frame` (Spec 02, section 1.1; Spec 25, section 5.1): the crate is
//! pure (no disk, network, process, environment, clock, printing, PyO3, `unsafe`), spells no
//! panel column name as a string literal (they come from `vt-core::schema`, Spec 03, section 11)
//! and depends only on `vt-core` below it.

use std::fs;
use std::path::{Path, PathBuf};

const FORBIDDEN: [&str; 17] = [
    "std::fs",
    "std::env",
    "std::net",
    "std::process",
    "std::io::stdin",
    "SystemTime",
    "Instant::now",
    "println!",
    "eprintln!",
    "dbg!",
    "pyo3",
    "rusqlite",
    "reqwest",
    "tokio",
    "unsafe {",
    "unsafe fn",
    "std::thread::sleep",
];

const COLUMN_LITERALS: [&str; 9] = [
    "\"datetime\"",
    "\"symbol\"",
    "\"open\"",
    "\"high\"",
    "\"low\"",
    "\"close\"",
    "\"volume\"",
    "\"adj_factor\"",
    "\"raw_close\"",
];

fn rust_files(dir: &Path, out: &mut Vec<PathBuf>) {
    let Ok(entries) = fs::read_dir(dir) else {
        return;
    };
    for entry in entries.flatten() {
        let path = entry.path();
        if path.is_dir() {
            rust_files(&path, out);
        } else if path.extension().is_some_and(|e| e == "rs") {
            out.push(path);
        }
    }
    out.sort();
}

/// Source text before the first `#[cfg(test)]`, with comment lines removed.
fn production_code(path: &Path) -> String {
    let text = fs::read_to_string(path).unwrap_or_default();
    let code = text.split("#[cfg(test)]").next().unwrap_or("");
    code.lines()
        .filter(|line| !line.trim_start().starts_with("//"))
        .collect::<Vec<_>>()
        .join("\n")
}

fn sources() -> Vec<PathBuf> {
    let mut files = Vec::new();
    rust_files(
        &Path::new(env!("CARGO_MANIFEST_DIR")).join("src"),
        &mut files,
    );
    files
}

#[test]
fn the_crate_is_pure() {
    let mut problems = Vec::new();
    for file in sources() {
        let code = production_code(&file);
        for pattern in FORBIDDEN {
            if code.contains(pattern) {
                problems.push(format!("{} uses `{pattern}`", file.display()));
            }
        }
    }
    assert!(
        problems.is_empty(),
        "purity violations:\n{}",
        problems.join("\n")
    );
}

#[test]
fn no_module_spells_panel_column_names() {
    let mut problems = Vec::new();
    for file in sources() {
        // The operator table names the *arguments* of the public operators (`ts_atr(high, low,
        // close, ...)`); those are API parameter names, not references to panel columns.
        if file.ends_with("ta/dispatch.rs") {
            continue;
        }
        let code = production_code(&file);
        for literal in COLUMN_LITERALS {
            if code.contains(literal) {
                problems.push(format!(
                    "{} spells {literal}; use the constant from schema.rs",
                    file.display()
                ));
            }
        }
    }
    assert!(
        problems.is_empty(),
        "column literals:\n{}",
        problems.join("\n")
    );
}

#[test]
fn the_manifest_has_no_forbidden_dependencies() {
    let manifest = fs::read_to_string(Path::new(env!("CARGO_MANIFEST_DIR")).join("Cargo.toml"))
        .unwrap_or_default();
    for forbidden in [
        "pyo3",
        "rusqlite",
        "reqwest",
        "tungstenite",
        "tokio",
        "clap",
        "vt-io",
        "vt-app",
        "vt-cli",
        "vt-py",
    ] {
        assert!(
            !manifest.contains(forbidden),
            "Cargo.toml mentions {forbidden}"
        );
    }
}
