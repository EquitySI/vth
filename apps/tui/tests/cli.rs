//! The built `vth-tui` program, run as a user runs it.

use std::process::{Command, Output};

fn vth_tui(args: &[&str]) -> Output {
    Command::new(env!("CARGO_BIN_EXE_vth-tui"))
        .args(args)
        .env_remove("VT_CLI")
        .env_remove("VT_PBT") // legacy name until 0.3.0
        .output()
        .expect("vth-tui starts")
}

#[test]
fn help_prints_the_usage_on_stderr_and_exits_2() {
    let output = vth_tui(&["--help"]);
    assert_eq!(output.status.code(), Some(2));
    assert!(output.stdout.is_empty(), "stdout stays empty");
    let stderr = String::from_utf8_lossy(&output.stderr);
    let lines: Vec<&str> = stderr.lines().collect();
    assert_eq!(
        lines.first(),
        Some(&"usage: vth-tui [--cli PATH] [--home DIR]")
    );
    let legacy = "--pbt PATH and VT_PBT still work until 0.3.0."; // legacy name until 0.3.0
    assert_eq!(lines.get(1), Some(&legacy));
    assert!(stderr.contains("Vector Trading Harness"), "{stderr}");
}

#[test]
fn an_unknown_argument_exits_2() {
    let output = vth_tui(&["--bogus"]);
    assert_eq!(output.status.code(), Some(2));
    let stderr = String::from_utf8_lossy(&output.stderr);
    assert_eq!(stderr.trim_end(), "unknown argument '--bogus'. Try --help.");
}

#[test]
fn a_flag_without_its_value_exits_2() {
    let flags = ["--cli", "--pbt"]; // legacy name until 0.3.0
    for flag in flags {
        let output = vth_tui(&[flag]);
        assert_eq!(output.status.code(), Some(2), "{flag}");
        let stderr = String::from_utf8_lossy(&output.stderr);
        assert_eq!(
            stderr.trim_end(),
            format!("{flag} needs a value. Try --help.")
        );
    }
}
