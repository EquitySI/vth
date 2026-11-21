"""The terminal UI is validated on every system; it is only built by the release workflow."""

from pathlib import Path

import yaml

WORKFLOWS = Path(__file__).resolve().parents[2] / ".github" / "workflows"


def test_the_tui_workflow_checks_all_three_systems_without_a_release_build() -> None:
    text = (WORKFLOWS / "apps-tui.yml").read_text()
    data = yaml.safe_load(text)
    assert set(data["jobs"]["tui"]["strategy"]["matrix"]["os"]) == {
        "ubuntu-latest",
        "macos-latest",
        "windows-latest",
    }
    assert "cargo build --release" not in text
