"""The desktop app's command allow-list is generated from the CLI registry."""

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_the_allowlist_file_matches_the_registry() -> None:
    spec = importlib.util.spec_from_file_location(
        "export_cli", ROOT / "scripts" / "export_cli_commands.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    committed = (ROOT / "apps" / "desktop" / "src-tauri" / "allowlist.json").read_text()
    assert committed == module.build(), "run: python scripts/export_cli_commands.py"


def test_the_clients_cannot_start_servers() -> None:
    text = (ROOT / "apps" / "desktop" / "src-tauri" / "allowlist.json").read_text()
    for forbidden in ('"serve"', '"ui"', '"tui"'):
        assert forbidden not in text


def test_the_desktop_workflow_validates_without_bundling() -> None:
    import yaml

    text = (ROOT / ".github" / "workflows" / "apps-desktop.yml").read_text()
    assert "desktop" in yaml.safe_load(text)["jobs"]
    # validation never bundles: installers are built by release.yml
    assert "tauri build" not in text
