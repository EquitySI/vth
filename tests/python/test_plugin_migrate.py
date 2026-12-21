"""``vth plugins migrate``: the install records and ``pins.json`` move to the five kind names, a
second run changes nothing, and a record written before the move still loads (Spec 37 section 3,
Spec 41 section 4)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from vector_trading.cli import runner
from vector_trading.cli.main import app
from vector_trading.services import (
    plugin_datasets,
    plugin_install,
    plugin_manager,
    plugin_pins,
    plugin_profiles,
)
from vector_trading.services.plugin_sources import registry

COMMIT = "c" * 40
REPO = "https://github.com/test/community"
CONNECTORS = "vector-trading-connectors"


def _profile_record(**change: Any) -> dict[str, Any]:
    return {
        "schema": plugin_profiles.RECORD_SCHEMA, "id": "equitysi/vn-stocks", "version": "1.0.0",
        "commit": COMMIT, "source": {"id": "github", "url": REPO}, "market_id": "vn_stocks",
        "file": "vn_stocks.yaml", "sha256": "a" * 64, "pinned": False,
        "installed_at": "2026-12-18T09:00:00Z", **change,
    }  # fmt: skip


def _dataset_record(**change: Any) -> dict[str, Any]:
    return {
        "schema": plugin_datasets.RECORD_SCHEMA, "id": "kimnt93/vn30-1d", "version": "1.0.0",
        "commit": COMMIT, "source": {"id": "github", "url": REPO}, "dataset_id": "vn30_1d",
        "pinned": True, "installed_at": "2026-12-18T09:00:00Z", **change,
    }  # fmt: skip


def _plugins(home: Path) -> Path:
    return home / ".vector-trading" / "plugins"


def _write(path: Path, document: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document, indent=1), encoding="utf-8")


def _v1_home(home: Path) -> None:
    """What a machine holds before the five kinds: records under ``profiles/`` and ``datasets/``,
    and a v1 ``pins.json`` with a ``python`` table."""
    plugins = _plugins(home)
    _write(plugins / "profiles" / "vn_stocks.json", _profile_record())
    _write(plugins / "datasets" / "vn30_1d.json", _dataset_record())
    _write(
        plugins / "pins.json",
        {
            "schema": "vt.plugins.pins.v1",
            "python": {"equitysi.connectors": "0.9.0", "kimnt93.gone": "2.0.0"},
            "js": {"kimnt93/chart": "1.1.0"},
        },
    )


def _files(home: Path) -> dict[str, bytes]:
    root = _plugins(home)
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file() and not path.name.endswith(".lock")
    }


class _Dist:
    """The installed broker package: a version, no ``direct_url.json``."""

    version = "0.9.0"

    @property
    def metadata(self) -> dict[str, str]:
        return {"Name": CONNECTORS}

    def read_text(self, name: str) -> str | None:
        return None


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A throwaway HOME with the broker package installed (no check child: its check is faked),
    no catalog source, and every change typed by a person on this terminal."""
    folder = tmp_path / "home"
    folder.mkdir()
    monkeypatch.setenv("HOME", str(folder))
    monkeypatch.delenv("VT_HOME", raising=False)
    monkeypatch.setattr(registry, "sources", lambda: ())
    monkeypatch.setattr(plugin_manager, "_install_mode", lambda: "pip_wheel")
    installed = {CONNECTORS: _Dist()}
    monkeypatch.setattr(plugin_manager, "_distribution", installed.get)
    monkeypatch.setattr(plugin_manager, "_distributions", lambda: [])

    def check(_name: Any, **_kw: Any) -> dict[str, dict[str, Any]]:
        return {CONNECTORS: {"status": "ok", "error": None, "provides": ["okx"]}}

    monkeypatch.setattr(plugin_manager, "_check", check)
    monkeypatch.setattr(runner, "_typed_local", lambda _forms: True)
    return folder


def _say(_line: str) -> None:
    return None


# ------------------------------------------------------------------------------- the service


def test_migrate_moves_the_records_and_writes_pins_v2(home: Path) -> None:
    _v1_home(home)
    done = plugin_install.migrate(notice=_say)
    assert done["status"] == "changed"
    assert [(row["kind"], row["file"]) for row in done["moved"]] == [
        ("profile", "vn_stocks.json"),
        ("dataset", "vn30_1d.json"),
    ]
    assert done["kept"] == []
    assert done["pins"] == {
        "schema": "vt.plugins.pins.v2",
        "sorted": ["equitysi.connectors"],
        "unplaced": ["kimnt93.gone"],
    }
    files = _files(home)
    assert sorted(files) == ["dataset/vn30_1d.json", "pins.json", "profile/vn_stocks.json"]
    assert json.loads(files["profile/vn_stocks.json"]) == _profile_record()
    assert json.loads(files["pins.json"]) == {
        "schema": "vt.plugins.pins.v2",
        "connector": {"equitysi.connectors": "0.9.0"},
        "dataset": {},
        "execution": {},
        "page": {"kimnt93/chart": "1.1.0"},
        "python": {"kimnt93.gone": "2.0.0"},
    }
    assert not (_plugins(home) / "profiles").exists() and not (_plugins(home) / "datasets").exists()


def test_migrate_twice_gives_the_same_result(home: Path) -> None:
    _v1_home(home)
    plugin_install.migrate(notice=_say)
    first = _files(home)
    again = plugin_install.migrate(notice=_say)
    assert again == {
        "status": "unchanged",
        "moved": [],
        "kept": [],
        "pins": {"schema": "vt.plugins.pins.v2", "sorted": [], "unplaced": ["kimnt93.gone"]},
    }
    assert _files(home) == first


def test_migrate_on_a_new_machine_changes_nothing(home: Path) -> None:
    done = plugin_install.migrate(notice=_say)
    assert (done["status"], done["moved"], done["kept"]) == ("unchanged", [], [])
    assert not _plugins(home).exists() or _files(home) == {}


def test_a_record_already_in_the_new_folder_wins_and_the_former_one_is_kept(home: Path) -> None:
    plugins = _plugins(home)
    _write(plugins / "profiles" / "vn_stocks.json", _profile_record(version="1.0.0"))
    _write(plugins / "profile" / "vn_stocks.json", _profile_record(version="1.1.0"))
    _write(plugins / "datasets" / "vn30_1d.json", _dataset_record())
    _write(plugins / "dataset" / "vn30_1d.json", _dataset_record())
    lines: list[str] = []
    done = plugin_install.migrate(notice=lines.append)
    assert [(row["kind"], row["file"]) for row in done["kept"]] == [("profile", "vn_stocks.json")]
    assert [(row["kind"], row["file"]) for row in done["moved"]] == [("dataset", "vn30_1d.json")]
    assert any("kept in" in line for line in lines)
    assert plugin_profiles.record_of("equitysi/vn-stocks")["version"] == "1.1.0"  # type: ignore[index]
    assert not (plugins / "datasets").exists(), "an identical former copy is dropped"
    assert plugin_install.migrate(notice=_say)["kept"] == done["kept"]


def test_a_v1_pin_reads_until_migrate_sorts_it(home: Path) -> None:
    _v1_home(home)
    assert plugin_pins.pinned("equitysi.connectors") == "0.9.0"
    assert plugin_pins.pinned("kimnt93/chart") == "1.1.0"
    assert plugin_pins.unpin("kimnt93.gone") is True
    document = json.loads(plugin_pins.pins_path().read_text())
    assert document["schema"] == "vt.plugins.pins.v2"
    assert document["python"] == {"equitysi.connectors": "0.9.0"}, "an unsorted row stays read"
    plugin_install.migrate(notice=_say)
    assert plugin_pins.pinned("equitysi.connectors") == "0.9.0"
    assert "python" not in json.loads(plugin_pins.pins_path().read_text())


def test_a_pin_moves_between_tables_and_stays_unique(home: Path) -> None:
    assert plugin_pins.pin("execution", "kimnt93.ppo", "1.0.0") is True
    assert plugin_pins.pin("execution", "kimnt93.ppo", "1.0.0") is False
    assert plugin_pins.pin("connector", "kimnt93.ppo", "1.0.0") is True
    document = json.loads(plugin_pins.pins_path().read_text())
    assert document["connector"] == {"kimnt93.ppo": "1.0.0"} and document["execution"] == {}
    with pytest.raises(ValueError, match="not a pin kind"):
        plugin_pins.pin("profile", "kimnt93.ppo", "1.0.0")


def test_an_old_record_still_loads_before_migrate(home: Path) -> None:
    _v1_home(home)
    assert plugin_profiles.record_of("equitysi/vn-stocks") == _profile_record()
    assert plugin_datasets.record_of("kimnt93/vn30-1d") == _dataset_record()
    assert plugin_profiles.origin_of(Path("vn_stocks.yaml")) == "community:equitysi/vn-stocks"
    plugin_profiles.pin_record("equitysi/vn-stocks", None, pinned=True, notice=_say)
    assert not (_plugins(home) / "profiles" / "vn_stocks.json").exists()
    assert json.loads((_plugins(home) / "profile" / "vn_stocks.json").read_text())["pinned"]


# ----------------------------------------------------------------------- the command line


def _cli(*args: str) -> dict[str, Any]:
    result = CliRunner().invoke(app, ["plugins", *args, "--json"])
    assert result.exit_code == 0, result.output
    data: dict[str, Any] = json.loads(result.stdout)["data"]
    return data


def _ids(data: dict[str, Any]) -> list[tuple[str, str, bool]]:
    return [(item["name"], item["kind"], item["pinned"]) for item in data["items"]]


def test_migrate_then_list_shows_the_same_ids_under_the_new_kinds(home: Path) -> None:
    _v1_home(home)
    before = _cli("list")
    expected = [
        (CONNECTORS, "connector", True),
        ("vector-trading-exec", "execution", False),
        ("equitysi/vn-stocks", "profile", False),
        ("kimnt93/vn30-1d", "dataset", True),
    ]
    assert _ids(before) == expected, "an old record and a v1 pin load before the move"
    migrated = _cli("migrate")
    assert migrated["status"] == "changed"
    after = _cli("list")
    assert _ids(after) == expected
    assert after["items"][0]["provides"] == ["okx"]
    assert {item["kind"] for item in after["items"]} <= {
        "profile", "connector", "dataset", "execution", "page",
    }  # fmt: skip
    assert _cli("migrate")["status"] == "unchanged"
    assert _ids(_cli("list")) == expected


def test_the_migrate_text_names_what_moved(home: Path) -> None:
    _v1_home(home)
    result = CliRunner().invoke(app, ["plugins", "migrate"])
    assert result.exit_code == 0, result.output
    assert "vn_stocks.json" in result.stdout and "moved" in result.stdout
    assert "vt.plugins.pins.v2" in result.stdout and "{" not in result.stdout


def test_migrate_is_typed_on_a_terminal_only(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(runner, "_typed_local", lambda _forms: False)
    _v1_home(home)
    result = CliRunner().invoke(app, ["plugins", "migrate"])
    assert result.exit_code != 0
    assert "runs only when a person types it on their own terminal" in result.output
    assert (_plugins(home) / "profiles" / "vn_stocks.json").exists(), "nothing moved"
