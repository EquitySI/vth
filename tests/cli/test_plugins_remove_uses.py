"""``vth plugins remove``: it names what uses the plugin, asks once, and changes nothing without a
yes (Spec 37 section 6, FINAL-7403).

The home is a throwaway folder, the catalog a ``file://`` repository, and the packages are folders
whose module raises when it is imported. Nothing opens a socket and no pip runs.
"""

from __future__ import annotations

import json
import sqlite3
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from vector_trading.cli import runner
from vector_trading.cli.commands import connectors as connectors_cli
from vector_trading.cli.commands.plugins_cancel import BEGUN, CANCELLED
from vector_trading.cli.main import app
from vector_trading.connectors.models import Environment
from vector_trading.errors import DataError
from vector_trading.services import follows, plugin_install, plugin_needs, plugin_profiles
from vector_trading.services.bots.triggers import TriggerInput
from vector_trading.services.settings import Settings

sys.path.append(str(Path(__file__).parents[1] / "python"))

import test_plugin_datasets as recipes
import test_plugin_starter as homes
from test_plugin_datasets import vendor  # noqa: F401
from test_plugin_manager import git_home  # noqa: F401
from test_plugin_profiles import BODY, SPOT, Shelf, shelf  # noqa: F401
from test_plugin_review_stops import PACKAGE, package  # noqa: F401

PROFILE = "equitysi/simple-spot"
EXTENDS = f"market_id: tight\nextends: my_spot\n{BODY}"


class Vth:
    """``vth <argv>`` typed on a terminal, with somebody there to answer when ``person``."""

    def __init__(self, settings: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
        self.settings = settings
        self.person = True
        monkeypatch.setattr(runner, "_typed_local", lambda _forms: True)
        monkeypatch.setattr(connectors_cli, "_can_prompt", lambda _env: self.person)

    def __call__(self, *argv: str, answer: str | None = None) -> tuple[int, dict[str, Any], str]:
        words = [*argv, "--json", "--home", str(self.settings.home)]
        done = CliRunner().invoke(app, words, input=answer)
        # The runner writes the typed answer before the document; a terminal shows it itself.
        return done.exit_code, json.loads(done.stdout[done.stdout.index("{") :]), done.stderr


@pytest.fixture
def vth(shelf: Shelf, monkeypatch: pytest.MonkeyPatch) -> Vth:  # noqa: F811
    return Vth(shelf.settings, monkeypatch)


@pytest.fixture
def profile(shelf: Shelf, vth: Vth) -> Path:  # noqa: F811
    """The profile ``my_spot``, installed from the catalog."""
    shelf.release("profile", "simple-spot", "1.0.0", {"profile.yaml": SPOT})
    assert vth("plugins", "install", PROFILE)[0] == 0
    return shelf.settings.profiles_dir / "my_spot.yaml"


@pytest.fixture
def uninstalled(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The packages that a removal would have taken out: no pip runs."""
    done: list[str] = []

    def remove(text: str, **_how: Any) -> dict[str, Any]:
        done.append(text)
        return {
            "action": "remove", "name": text, "status": "changed", "before": None, "after": None,
            "error": None, "restart_required": True, "manifest": None,
        }  # fmt: skip

    monkeypatch.setattr(plugin_install, "remove", remove)
    return done


# ---------------------------------------------------------------------- the question


def test_a_profile_that_another_extends_is_not_removed_without_a_yes(
    vth: Vth, profile: Path
) -> None:
    (vth.settings.profiles_dir / "mine.yaml").write_text(EXTENDS)
    code, said, err = vth("plugins", "remove", PROFILE, answer="n\n")
    assert (code, said["error"]["code"]) == (4, "CANCELLED")
    assert said["error"]["message"] == CANCELLED == "Cancelled. Nothing was changed."
    assert f"These use {PROFILE} and stop working without it:" in err
    assert "market profiles that extend it: tight" in err
    assert err.count("Remove equitysi/simple-spot?") == 1
    assert profile.is_file() and plugin_profiles.record_of(PROFILE) is not None

    vth.person = False
    code, said, err = vth("plugins", "remove", PROFILE)
    assert (code, said["error"]["code"]) == (1, "CONFIG_ERROR")
    assert said["error"]["message"] == f"pass --yes to remove {PROFILE} without a prompt"
    assert "tight" in err and profile.is_file()

    code, said, err = vth("plugins", "remove", PROFILE, "--yes")
    assert (code, said["data"]["status"]) == (0, "changed")
    assert "market profiles that extend it: tight" in err, "--yes goes on after the list"
    assert not profile.exists()


def test_a_yes_removes_it(vth: Vth, profile: Path) -> None:
    (vth.settings.profiles_dir / "mine.yaml").write_text(EXTENDS)
    code, said, _err = vth("plugins", "remove", PROFILE, answer="y\n")
    assert (code, said["data"]["status"]) == (0, "changed")
    assert not profile.exists()


def test_a_plugin_that_nothing_uses_is_removed_without_a_question(vth: Vth, profile: Path) -> None:
    vth.person = False
    code, said, err = vth("plugins", "remove", PROFILE)
    assert (code, said["data"]["status"]) == (0, "changed")
    assert "These use" not in err and "Remove " not in err
    assert not profile.exists()


def test_quiet_shows_the_list_all_the_same(vth: Vth, profile: Path) -> None:
    (vth.settings.profiles_dir / "mine.yaml").write_text(EXTENDS)
    code, _said, err = vth("plugins", "remove", PROFILE, "--yes", "--quiet")
    assert code == 0 and "market profiles that extend it: tight" in err


# ---------------------------------------------------------------------- each kind of use


def _removes(vth: Vth, name: str, *lines: str) -> None:
    """A no changes nothing, and the list has these ``lines``."""
    code, said, err = vth("plugins", "remove", name, answer="n\n")
    assert (code, said["error"]["message"]) == (4, CANCELLED), err
    shown = [line.strip() for line in err.splitlines() if line.startswith("  ")]
    assert [line for line in shown if not line.startswith("The stored")] == list(lines)


def test_a_connector_names_its_accounts_and_the_bots_that_use_them(
    vth: Vth,
    package: Callable[..., None],  # noqa: F811
    uninstalled: list[str],
    tmp_path: Path,
) -> None:
    package({"vector_trading.connectors": ["desk-venue"]})
    settings = vth.settings
    homes._account(settings, "desk-venue", Environment.LIVE)
    homes._account(settings, "fake", Environment.SANDBOX)
    store = homes._bot(settings)
    homes._command(settings, tmp_path, "pos", "connectors", "account", "desk-venue:desk")
    homes._command(settings, tmp_path, "other", "connectors", "account", "fake:desk")
    store.add("analyst", "daily", trigger=TriggerInput(cron="0 1 * * *"), kind="command",
              command="pos")  # fmt: skip
    _removes(
        vth, PACKAGE, "accounts: desk-venue:desk", "commands of agents: analyst/pos",
        "schedules: analyst/daily",
    )  # fmt: skip
    assert uninstalled == [] and "kimnt93_desk" not in sys.modules
    assert vth("plugins", "remove", PACKAGE, "--yes")[0] == 0
    assert uninstalled == [PACKAGE] and "kimnt93_desk" not in sys.modules


def test_a_connector_whose_id_is_not_its_entry_point_names_its_accounts(
    vth: Vth,
    package: Callable[..., None],  # noqa: F811
    uninstalled: list[str],
) -> None:
    """The names vth kept when the account was added say which package serves it."""
    package({"vector_trading.connectors": ["entry"]})
    homes._account(vth.settings, "desk-venue", Environment.LIVE)
    homes._account(vth.settings, "entry", Environment.LIVE)
    kept = {"desk-venue": "Kimnt93-Desk", "entry": "another.package"}
    (vth.settings.home / "connectors" / "plugins.json").write_text(json.dumps(kept))
    _removes(vth, PACKAGE, "accounts: desk-venue:desk")


def test_a_data_source_names_its_datasets_follows_and_download_schedules(
    vth: Vth,
    package: Callable[..., None],  # noqa: F811
    uninstalled: list[str],
    tmp_path: Path,
) -> None:
    package({"vector_trading.sources": ["desk"]})
    settings = vth.settings
    homes._dataset(settings, "one", "desk")
    homes._dataset(settings, "both", "synthetic", "desk")
    homes._dataset(settings, "other", "synthetic")
    _follow(settings, "one", "other")
    store = homes._bot(settings)
    store.add("analyst", "ask", trigger=TriggerInput(cron="0 2 * * *"),
              prompt="Run `vth data download --id x -s desk`.")  # fmt: skip
    _removes(
        vth, PACKAGE, "datasets downloaded from it: both, one", "followed datasets: one",
        "schedules: analyst/ask",
    )  # fmt: skip


def test_algorithms_name_the_schedules_that_run_them(
    vth: Vth,
    package: Callable[..., None],  # noqa: F811
    uninstalled: list[str],
    tmp_path: Path,
) -> None:
    package({"vector_trading.execution": ["slicer"]})
    store = homes._bot(vth.settings)
    homes._command(vth.settings, tmp_path, "slice", "exec", "run", "--algo", "slicer")
    store.add("analyst", "slice", trigger=TriggerInput(cron="0 1 * * *"), kind="command",
              command="slice")  # fmt: skip
    _removes(vth, PACKAGE, "commands of agents: analyst/slice", "schedules: analyst/slice")


def test_a_profile_names_the_alphas_and_the_strategies(vth: Vth, profile: Path) -> None:
    homes._alpha(vth.settings, "my_spot")
    homes._strategy(vth.settings, "binance_spot", "my_spot")
    _removes(vth, PROFILE, "alphas: pair", "saved strategies: blend version 2")
    assert profile.is_file()


def test_a_dataset_names_the_strategies_follows_and_schedules_that_read_it(
    vth: Vth,
    shelf: Shelf,  # noqa: F811
    vendor: recipes.Vendor,  # noqa: F811
) -> None:
    settings = vth.settings
    shelf.release("dataset", recipes.DATASET, "1.0.0", {"dataset.json": recipes._recipe()})
    assert vth("plugins", "install", recipes.ITEM)[0] == 0
    homes._strategy(settings, "binance_spot")
    pins = {"profile": {"id": "binance_spot"}, "data": {"dataset": recipes.DATASET}}
    with sqlite3.connect(settings.db_path) as conn:
        conn.execute(
            "INSERT INTO strategy_versions (strategy, version, created, created_by, note, fit_run,"
            " pins_json) VALUES ('blend', 2, '2026-12-01T00:00:00Z', 't', '', 'r', ?)",
            (json.dumps(pins),),
        )
    _follow(settings, recipes.DATASET)
    homes._bot(settings).add(
        "analyst", "ask", trigger=TriggerInput(cron="0 2 * * *"),
        prompt=f"vth alphas backtest pair --dataset {recipes.DATASET}",
    )  # fmt: skip
    _removes(
        vth, recipes.ITEM, f"followed datasets: {recipes.DATASET}",
        "saved strategies: blend version 2", "schedules: analyst/ask",
    )  # fmt: skip
    assert recipes._parquet(shelf).is_file()
    assert vth("plugins", "remove", recipes.ITEM, "--yes")[0] == 0
    assert not recipes._parquet(shelf).exists()


def _follow(settings: Settings, *datasets: str) -> None:
    folder = settings.data_dir / follows.FOLDER
    folder.mkdir()
    items = [{"dataset": name, "since": "2026-12-01T00:00:00Z"} for name in datasets]
    (folder / "list.json").write_text(json.dumps({"schema": follows.SCHEMA, "items": items}))


def test_a_store_that_cannot_be_read_is_said_and_asked_about(vth: Vth, profile: Path) -> None:
    (vth.settings.alphas_dir / "half.py").write_text("def (")
    code, said, err = vth("plugins", "remove", PROFILE, answer="n\n")
    assert (code, said["error"]["message"]) == (4, CANCELLED)
    assert f"Before {PROFILE} is removed:\n  could not be checked: the alpha file half.py" in err
    assert str(vth.settings.home) not in err
    assert vth("plugins", "remove", PROFILE, "--yes")[0] == 0, "the removal is the way out"
    assert not profile.exists()


# ---------------------------------------------------------------------- not installed


@pytest.mark.parametrize(
    ("typed", "name"),
    [
        ("kimnt93/none", "kimnt93/none"),
        ("kimnt93.none", "kimnt93/none"),
        ("equitysi/exec", "vector-trading-exec"),
        ("vth/yahoo-chart", "equitysi/yahoo-chart"),
        ("equitysi/connectors", "vector-trading-connectors"),
    ],
)
def test_a_plugin_that_is_not_installed_is_unchanged(vth: Vth, typed: str, name: str) -> None:
    vth.person = False
    code, said, _err = vth("plugins", "remove", typed)
    assert code == 0, said
    data = said["data"]
    assert (data["action"], data["name"], data["status"]) == ("remove", name, "unchanged")
    assert (data["before"], data["after"], data["error"]) == (None, None, None)
    assert data["restart_required"] is False


@pytest.mark.parametrize("kind", ["profile", "dataset", "package", "page"])
def test_a_second_removal_of_each_kind_is_unchanged(
    vth: Vth,
    shelf: Shelf,  # noqa: F811
    vendor: recipes.Vendor,  # noqa: F811
    kind: str,
) -> None:
    name = {"profile": PROFILE, "dataset": recipes.ITEM}.get(kind, f"kimnt93/a-{kind}")
    if kind == "profile":
        shelf.release("profile", "simple-spot", "1.0.0", {"profile.yaml": SPOT})
    if kind == "dataset":
        shelf.release("dataset", recipes.DATASET, "1.0.0", {"dataset.json": recipes._recipe()})
    if kind in ("profile", "dataset"):
        assert vth("plugins", "install", name)[0] == 0
        assert vth("plugins", "remove", name)[1]["data"]["status"] == "changed"
    code, said, err = vth("plugins", "remove", name)
    assert (code, said["data"]["status"]) == (0, "unchanged")
    assert f"{name} is not installed: nothing was changed" in err


@pytest.mark.parametrize("text", ["nothing", "Kim/None", "a/b/c", "../etc", "kimnt93/", "/none"])
def test_a_text_that_is_no_plugin_id_stays_an_error(vth: Vth, text: str) -> None:
    code, said, _err = vth("plugins", "remove", text)
    assert (code, said["error"]["code"]) == (1, "CONFIG_ERROR")


# ---------------------------------------------------------------------- Ctrl-C


@pytest.fixture
def stop(monkeypatch: pytest.MonkeyPatch) -> Callable[[], None]:
    """What the first Ctrl-C does outside a question: it cancels the command that runs."""
    monkeypatch.setattr(runner, "_cancel_requested", False)
    return runner.cancel_current


@pytest.mark.parametrize(
    ("stage", "words"),
    [("resolve", CANCELLED), ("inspect", CANCELLED), ("stage", CANCELLED), ("check", CANCELLED),
     ("install", BEGUN), ("verify", BEGUN)],
)  # fmt: skip
@pytest.mark.parametrize("command", ["install", "update", "remove"])
@pytest.mark.parametrize("ends", ["raises", "reports"])
def test_a_ctrl_c_at_each_step_is_said_as_a_cancel(
    vth: Vth,
    profile: Path,
    stop: Callable[[], None],
    monkeypatch: pytest.MonkeyPatch,
    stage: str,
    words: str,
    command: str,
    ends: str,
) -> None:
    """The git or pip that runs dies of the same Ctrl-C: what it says is not the reason."""

    def work(*_args: Any, progress: Callable[..., None], **_how: Any) -> dict[str, Any]:
        progress(stage, 50.0, "working")
        stop()
        if ends == "raises":
            raise DataError("git could not read it. Check the URL and your git sign-in")
        return {"action": command, "status": "check_failed", "error": "pip failed"}

    monkeypatch.setattr(plugin_install, command, work)
    code, said, _err = vth("plugins", command, PROFILE)
    assert (code, said["error"]["code"]) == (4, "CANCELLED")
    assert said["error"]["message"] == words


def test_a_ctrl_c_between_two_steps_stops_before_the_change(
    vth: Vth, profile: Path, stop: Callable[[], None], monkeypatch: pytest.MonkeyPatch
) -> None:
    went_on: list[str] = []

    def work(*_args: Any, progress: Callable[..., None], **_how: Any) -> dict[str, Any]:
        progress("resolve", 5.0, "reading")
        stop()
        progress("inspect", 20.0, "reading")
        went_on.append("inspect")
        return {}

    monkeypatch.setattr(plugin_install, "install", work)
    code, said, _err = vth("plugins", "install", PROFILE)
    assert (code, said["error"]["message"], went_on) == (4, CANCELLED, [])


def test_doctor_still_reads_the_same_uses(vth: Vth, profile: Path) -> None:
    """``vth doctor`` names a use only when nothing serves the id; the same reader names it here."""
    homes._alpha(vth.settings, "my_spot")
    assert plugin_needs.needs(vth.settings).needs == ()
    assert plugin_needs.uses(vth.settings, {"profile": ["my_spot"]}) == ((("alpha", "pair"),), ())
