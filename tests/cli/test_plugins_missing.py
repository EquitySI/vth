"""``vth plugins install --starter [group]`` and ``--missing``, and what a command says when the
plugin it needs is not installed (Spec 37 section 16).

The catalog is a real ``file://`` repository in a throwaway home and pip is a fake
(``test_plugin_versions_python``); the list of the core is replaced by one of a small
connector package, two algorithm packages and one plugin the catalog does not list. Nothing opens a socket.
"""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from importlib import metadata
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from python.order_double import Recording, no_sockets, order_double, stored_account
from typer.testing import CliRunner

from vector_trading.cli import runner
from vector_trading.cli.commands import connectors as connectors_cli
from vector_trading.cli.main import app
from vector_trading.connectors import registry
from vector_trading.connectors.credentials import AccountDocument, FileStore
from vector_trading.connectors.models import Environment
from vector_trading.errors import ConfigError
from vector_trading.server.app import create_app
from vector_trading.services import plugin_starter
from vector_trading.services.bots.command_runner import CommandRunner
from vector_trading.services.bots.commands import CommandRegistry
from vector_trading.services.bots.paths import bots_root, run_log_file
from vector_trading.services.bots.schedule_model import RunRequest
from vector_trading.services.bots.schedule_runner import Runner
from vector_trading.services.bots.schedule_store import ScheduleStore
from vector_trading.services.bots.store import BotStore
from vector_trading.services.bots.triggers import TriggerInput
from vector_trading.services.settings import load_settings

sys.path.append(str(Path(__file__).parents[1] / "python"))

import test_plugin_versions_python as packages
from test_plugin_manager import CONNECTOR, git_home  # noqa: F401
from test_plugin_versions_python import world  # noqa: F401

NOW = datetime(2026, 12, 28, tzinfo=UTC)
VTH = str(Path(sys.executable).parent / "vth")
HOST = "one.example.com"
SENDS = "The orders of the account that runs it."
Vth = Callable[..., tuple[int, dict[str, Any], str]]


def _row(name: str, group: str | None, kind: str = "execution") -> dict[str, Any]:
    provides = ["pkgfixture", "binance-demo"] if kind == "connector" else [f"pkgfix-{name}"]
    return {
        "plugin": f"equitysi/{name}", "kind": kind, "provides": provides, "group": group,
        "line": f"The plugin {name}.",
    }  # fmt: skip


LIST = {
    "schema": plugin_starter.SCHEMA,
    "items": [
        _row("one", "crypto", "connector"), _row("two", "execution"), _row("three", "execution"),
        _row("later", "vietnam"), _row("spare", None),
    ],
}  # fmt: skip


def _connector_files(folder: str, files: dict[str, str]) -> dict[str, str]:
    """The files of ``one``: a connector package in the shape of the algorithm packages."""
    from vector_trading.extensions import contracts

    project = (
        files[f"{folder}/pyproject.toml"]
        .replace("vector_trading.execution", "vector_trading.connectors")
        .replace(":algorithms", ":PkgFixtureLive")
        .replace('kind = "execution"', 'kind = "connector"')
        .replace(
            f"contract_revision = {contracts.EXECUTION_CONTRACT_REVISION}",
            f"contract_revision = {contracts.CONNECTOR_CONTRACT_REVISION}",
        )
    )
    return {
        f"{folder}/pyproject.toml": f'{project}hosts = ["{HOST}"]\nsends = "{SENDS}"\n',
        f"{folder}/src/vth/community_equitysi/one/__init__.py": CONNECTOR.format(extra=""),
    }


@pytest.fixture
def shelf(
    world: packages.World,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[packages.World]:
    """The catalog with ``one``, ``two`` and ``three`` 1.0.0, and the list that names them."""
    entries = []
    for name, kind in (("one", "connector"), ("two", "execution"), ("three", "execution")):
        folder = f"{kind}/equitysi/{name}/1.0.0"
        files = packages._exec_files(
            "1.0.0", name=f"equitysi.{name}", folder=folder, module=f"vth.community_equitysi.{name}",
            algo=f"pkgfix-{name}",
        )  # fmt: skip
        if kind == "connector":
            files = _connector_files(folder, files)
        commit = packages._commit(world.repo, files)
        entries.append(
            {
                "owner": "equitysi", "name": name, "title": name, "kind": kind,
                "package": f"equitysi.{name}", "latest": "1.0.0",
                "versions": [{"version": "1.0.0", "folder": folder, "commit": commit}],
            }
        )  # fmt: skip
    world.raw.index = json.dumps(
        {"schema": "vth.plugin.catalog.v3", "revision": 1, "generated_at": packages.STAMP,
         "entries": entries}
    )  # fmt: skip
    file = tmp_path / "starter.json"
    file.write_text(json.dumps(LIST))
    monkeypatch.setattr(plugin_starter, "LIST", file)
    plugin_starter.rows.cache_clear()
    no_sockets(monkeypatch)
    monkeypatch.setattr(runner, "_leads_terminal", lambda: True)
    monkeypatch.setattr(connectors_cli, "_can_prompt", lambda env: True)
    (tmp_path / "home").mkdir(exist_ok=True)
    yield world
    plugin_starter.rows.cache_clear()


@pytest.fixture
def vth(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Vth:
    """``vth <argv> --json`` typed on a terminal; ``typed=False``: started by a program."""
    monkeypatch.setenv("VT_HOME", str(tmp_path / "home"))

    def run(*argv: str, input: str | None = None, typed: bool = True, text: bool = False) -> Any:
        words = [*argv, *([] if text else ["--json"]), "--home", str(tmp_path / "home")]
        with monkeypatch.context() as patch:
            patch.setattr(sys, "argv", ["vth", *words] if typed else ["vth"])
            done = CliRunner().invoke(app, words, input=input)
        if text:
            return done.exit_code, done.stdout, done.stderr
        return done.exit_code, json.loads(done.stdout.splitlines()[-1]), done.stderr

    return run


def _asks(home: Path, *algos: str) -> None:
    """A bot with one schedule for each algorithm."""
    settings = load_settings({"VT_HOME": str(home)}).ensure()
    BotStore(settings.home, lambda: NOW).create("analyst", name="Analyst")
    store = ScheduleStore(settings.home, lambda: NOW)
    for algo in algos:
        store.add(
            "analyst", f"run-{algo}", trigger=TriggerInput(cron="0 1 * * *"),
            prompt=f"Run `vth exec run --algo {algo}`.",
        )  # fmt: skip


def _states(data: dict[str, Any]) -> dict[str, str]:
    return {item["plugin"].partition("/")[2]: item["status"] for item in data["items"]}


# --------------------------------------------------------------------------- the two options


def test_missing_asks_once_and_installs_only_what_the_home_uses(
    shelf: packages.World, vth: Vth, tmp_path: Path
) -> None:
    _asks(tmp_path / "home", "pkgfix-three", "pkgfix-nowhere", "market")
    _account(tmp_path / "home", "pkgfixture", Environment.LIVE)
    code, document, shown = vth("plugins", "install", "--missing", input="y\n")
    assert code == 0, [i["error"] for i in document["data"]["items"]]
    data = document["data"]
    assert document["schema"] == "vt.plugins.install.set.v1" and data["set"] == "missing"
    assert _states(data) == {"one": "changed", "three": "changed"}
    assert data["items"][0]["used_by"] == ["account pkgfixture:desk"]
    assert data["unknown"] == [
        {"kind": "execution", "id": "pkgfix-nowhere",
         "used_by": ["schedule analyst/run-pkgfix-nowhere"]}
    ]  # fmt: skip
    assert data["restart_required"] is True
    assert shown.count("Install these 2 plugins?") == 1
    for text in ("equitysi/one 1.0.0", HOST, SENDS):
        assert text in shown and shown.index(text) < shown.index("Install these")
    held = {dist.name for dist in metadata.distributions(path=[str(shelf.site)])}
    assert held == {"equitysi.one", "equitysi.three"}


def test_a_no_installs_nothing(shelf: packages.World, vth: Vth) -> None:
    code, document, _shown = vth("plugins", "install", "--starter", "execution", input="n\n")
    assert code != 0 and document["error"]["code"] == "CANCELLED"
    assert document["error"]["message"] == "Cancelled. Nothing was changed."
    assert list(shelf.site.iterdir()) == [] and "install" not in shelf.pip.calls


def test_a_dry_run_shows_the_list_and_asks_nothing(shelf: packages.World, vth: Vth) -> None:
    code, document, shown = vth("plugins", "install", "--starter", "--dry-run")
    assert code == 0 and "Install these" not in shown, [
        i["error"] for i in document["data"]["items"]
    ]
    assert _states(document["data"]) == {
        "one": "ready", "later": "not_in_catalog", "two": "ready", "three": "ready",
    }  # fmt: skip
    one = document["data"]["items"][0]
    assert (one["version"], one["hosts"], one["sends"]) == (
        "1.0.0", [HOST], SENDS,
    )  # fmt: skip
    assert "install" not in shelf.pip.calls
    code, text, _ = vth("plugins", "install", "--starter", "--dry-run", text=True)
    assert code == 0 and "not in the catalog yet" in text and "{" not in text
    assert text.rstrip().endswith("Dry run: nothing was installed.")


def test_one_failure_stops_no_other_and_the_command_ends_with_an_error(
    shelf: packages.World, vth: Vth, monkeypatch: pytest.MonkeyPatch
) -> None:
    build = shelf.pip.build

    def broken(requirement: str, into: Path) -> None:
        build(requirement, into)
        code = into / "vth" / "community_equitysi" / "two" / "__init__.py"
        if code.is_file():
            code.write_text(code.read_text().replace("= EXEC_CONTRACT_REVISION", "= 99"))

    monkeypatch.setattr(shelf.pip, "build", broken)
    code, document, _ = vth("plugins", "install", "--starter", "--yes")
    assert code == 1 and document["ok"] is True
    assert _states(document["data"]) == {
        "one": "changed", "later": "not_in_catalog", "two": "failed", "three": "changed",
    }  # fmt: skip
    failed = document["data"]["items"][2]
    assert "contract_revision 99" in failed["error"] and failed["restart_required"] is False
    # a second run leaves the installed ones as they are and tries the other again
    monkeypatch.setattr(shelf.pip, "build", build)
    code, document, _ = vth("plugins", "install", "--starter", "--yes")
    assert code == 0 and _states(document["data"]) == {
        "one": "installed", "later": "not_in_catalog", "two": "changed", "three": "installed",
    }  # fmt: skip


def test_a_home_that_misses_nothing_reads_no_catalog(shelf: packages.World, vth: Vth) -> None:
    code, document, shown = vth("plugins", "install", "--missing")
    assert code == 0 and document["data"]["items"] == [] and "Install" not in shown
    assert shelf.raw.requests == 0 and shelf.pip.calls == []
    assert vth("plugins", "install", "--missing", text=True)[1].strip() == (
        "This home misses no plugin."
    )


def test_a_question_needs_a_person_or_yes(
    shelf: packages.World, vth: Vth, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(connectors_cli, "_can_prompt", lambda env: False)
    code, document, _ = vth("plugins", "install", "--starter", "crypto")
    assert code != 0 and "--yes" in document["error"]["message"]
    assert "install" not in shelf.pip.calls


@pytest.mark.parametrize("option", ["--starter", "--missing"])
def test_only_a_person_at_the_terminal_installs_a_set(
    option: str, shelf: packages.World, vth: Vth, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    argv = ["plugins", "install", option, "--yes"]
    refused = [vth(*argv, typed=False)]
    with monkeypatch.context() as patch:
        patch.setenv("VT_BOT_ID", "analyst")
        refused.append(vth(*argv))
    with monkeypatch.context() as patch:
        patch.setattr(runner, "_leads_terminal", lambda: False)
        refused.append(vth(*argv))
    for code, document, _ in refused:
        assert code != 0 and document["ok"] is False
    settings = load_settings({"VT_HOME": str(tmp_path / "home")}).ensure()
    with TestClient(create_app(settings, web_dist=None, scheduler=False)) as client:
        answer = client.post("/api/v1/cli", json={"argv": argv})
        assert answer.json()["ok"] is False, answer.text
    assert shelf.pip.calls == [] and shelf.raw.requests == 0


@pytest.mark.parametrize(
    ("argv", "says"),
    [
        (["--starter", "--missing"], "not both"),
        (["--starter", "stocks"], "no starter group is called 'stocks'"),
        (["--missing", "one"], "--missing chooses the plugins itself"),
        (["--starter", "--version", "1.0.0"], "leave out --version"),
        (["--missing", "--allow-yanked"], "leave out --allow-yanked"),
        (["equitysi/one", "--yes"], "--yes works with --starter or --missing"),
    ],
)
def test_words_that_do_not_go_together_are_refused(
    argv: list[str], says: str, shelf: packages.World, vth: Vth
) -> None:
    code, document, _ = vth("plugins", "install", *argv)
    assert code != 0 and says in document["error"]["message"], document
    assert "install" not in shelf.pip.calls


# --------------------------------------------------------------------------- examples setup


@pytest.fixture
def example(shelf: packages.World, monkeypatch: pytest.MonkeyPatch) -> list[bool]:
    """``vth examples setup`` on a core without ``binance-demo``. The setup itself is a stand-in
    that notes whether the plugin was there when it began."""
    from vector_trading.services import examples_fund, examples_state

    _no_plugins(monkeypatch)
    began: list[bool] = []

    def setup(settings: Any, _store: Any, **_options: Any) -> dict[str, Any]:
        began.append(shelf.pip.installed("equitysi.one") is not None)
        return {**examples_state.status(settings.home), "job": {"id": "j"}}

    monkeypatch.setattr(examples_fund, "setup", setup)
    return began


@pytest.mark.parametrize(
    ("argv", "answer", "installed"),
    [([], "y\n", True), ([], "n\n", False), (["--yes"], None, True)],
)
def test_an_example_setup_offers_the_plugins_of_its_accounts_and_goes_on(
    argv: list[str], answer: str | None, installed: bool, example: list[bool], vth: Vth
) -> None:
    code, document, shown = vth("examples", "setup", *argv, input=answer)
    assert code == 0 and document["schema"] == "vt.examples.setup.v1", document
    assert example == [installed]
    assert HOST in shown and shown.count("Install this plugin?") == (0 if argv else 1)
    assert ("goes on without these accounts" in shown) is not installed


def test_an_example_setup_nobody_typed_installs_nothing_and_goes_on(
    example: list[bool], shelf: packages.World, vth: Vth, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert vth("examples", "setup", "--yes", typed=False)[0] == 0
    monkeypatch.setattr(connectors_cli, "_can_prompt", lambda env: False)
    assert vth("examples", "setup")[0] == 0
    assert example == [False, False]
    assert shelf.pip.calls == [] and shelf.raw.requests == 0


def _harness(name: str) -> dict[str, Any]:
    return {
        "plugin": f"equitysi/{name}", "kind": "harness", "provides": [f"made-{name}"],
        "group": "chat", "line": f"The plugin {name}.", "programs": [f"made-{name}-program"],
    }  # fmt: skip


@pytest.mark.parametrize(
    ("found", "installed", "offered"),
    [
        (["made-two-program"], [], ["one", "two"]),
        (["made-two-program", "made-three-program"], ["made-two"], ["one", "three"]),
        ([], [], ["one", "two", "three"]),
        (["made-two-program"], ["made-two"], ["one"]),
    ],
)
def test_an_example_setup_offers_the_chat_harnesses_in_the_same_question(
    found: list[str],
    installed: list[str],
    offered: list[str],
    example: list[bool],
    vth: Vth,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Those whose program is on this computer, without the ones that are installed."""
    from vector_trading.services.chat import harness_find, harness_registry

    rows = [_row("one", "crypto", "connector"), _harness("two"), _harness("three")]
    (tmp_path / "starter.json").write_text(json.dumps({**LIST, "items": rows}))
    plugin_starter.rows.cache_clear()
    monkeypatch.setattr(harness_find, "program_named", lambda names: bool(set(names) & set(found)))
    monkeypatch.setattr(harness_registry, "installed_names", lambda: tuple(installed))
    code, _, shown = vth("examples", "setup", input="n\n")
    assert code == 0 and example == [False]
    assert shown.count("Install ") == 1, "one question for all"
    for name in ("one", "two", "three"):
        assert (f"equitysi/{name}" in shown) is (name in offered), shown
    chat = len(offered) > 1
    assert ("The accounts and the chat of the example need" in shown) is chat
    assert ("goes on without these accounts and a chat." in shown) is chat


@pytest.mark.parametrize("updated", [True, False])
def test_an_update_ends_with_the_line_that_says_who_names_what_is_missing(
    updated: bool, vth: Vth, monkeypatch: pytest.MonkeyPatch
) -> None:
    """It installs no plugin itself. The line is there only when something was installed."""
    from vector_trading.services import updater

    done = {"updated": updated, "restart_required": updated, "message": "Installed vth 9.9.9."}
    monkeypatch.setattr(updater, "install_update", lambda *_a, **_k: dict(done))
    line = "After the restart, vth doctor names the plugins that this home misses."
    _, shown, _ = vth("update", "install", text=True)
    assert (shown.splitlines()[-1] == line) is updated
    _, document, _ = vth("update", "install")
    assert (document["data"]["message"].splitlines()[-1] == line) is updated


# --------------------------------------------------------------------------- the message


def _no_plugins(monkeypatch: pytest.MonkeyPatch) -> None:
    """No connector package of this machine is installed."""
    monkeypatch.setattr(registry, "_entry_points", list)
    monkeypatch.setattr(registry, "_REGISTRY", {})


def _account(home: Path, connector: str, environment: Environment) -> None:
    FileStore(home / "connectors").save(
        AccountDocument(connector, "desk", environment, created_at=NOW, updated_at=NOW, fields={})
    )


def test_the_command_line_and_the_api_name_the_plugin_of_a_connector(
    vth: Vth, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _no_plugins(monkeypatch)
    no_sockets(monkeypatch)
    home = tmp_path / "home"
    settings = load_settings({"VT_HOME": str(home)}).ensure()
    _account(home, "dnse-sandbox", Environment.SANDBOX)
    says = (
        "The connector 'dnse-sandbox' is in the plugin 'equitysi/dnse-sandbox'. "
        "Run: vth plugins install equitysi/dnse-sandbox"
    )
    code, document, _ = vth("connectors", "account", "dnse-sandbox:desk")
    assert code != 0 and document["error"]["message"] == says
    assert document["error"]["details"]["plugin"] == "equitysi/dnse-sandbox"
    with TestClient(create_app(settings, web_dist=None, scheduler=False)) as client:
        answer = client.get("/api/v1/connectors/accounts/dnse-sandbox/desk/account")
    assert answer.status_code >= 400 and says in answer.text, answer.text


def test_another_error_gives_the_bytes_it_gave_before(monkeypatch: pytest.MonkeyPatch) -> None:
    from vector_trading.connectors.errors import ConnectorConfigError, RateLimited
    from vector_trading.server import errors as server_errors

    others: list[Callable[[], Exception]] = [
        lambda: ConfigError("the start is after the end"),
        lambda: ConnectorConfigError("the cap is not a number"),
        lambda: RateLimited("slow down", retry_after=3),
        lambda: ValueError("no such column"),
    ]

    def both() -> list[Any]:
        out: list[Any] = [runner.error_info(make()) for make in others]
        from fastapi import FastAPI

        api = FastAPI()
        server_errors.install(api)
        for number, make in enumerate(others[:3]):

            def fail(make: Callable[[], Exception] = make) -> None:
                raise make()

            api.get(f"/{number}")(fail)
        monkeypatch.setattr(server_errors.uuid, "uuid4", lambda: type("U", (), {"hex": "0" * 32})())
        client = TestClient(api)
        for number in range(3):
            answer = client.get(f"/{number}")
            out.append((answer.status_code, answer.content))
        return out

    with monkeypatch.context() as patch:  # the code before the message: the error as it is
        patch.setattr(plugin_starter, "connector_error", lambda error: error)
        patch.setattr(server_errors, "connector_error", lambda error: error)
        before = both()
    assert both() == before


def test_doctor_names_the_missing_plugins_and_changes_nothing(
    vth: Vth, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    home = tmp_path / "home"
    load_settings({"VT_HOME": str(home)}).ensure()

    def check() -> dict[str, str]:
        code, document, _ = vth("doctor")
        assert code == 0 and document["data"]["ok"] is True
        [row] = [row for row in document["data"]["checks"] if row["check"] == "plugins"]
        return row

    assert check()["status"] == "ok"
    _no_plugins(monkeypatch)
    no_sockets(monkeypatch)
    _account(home, "dnse-sandbox", Environment.SANDBOX)
    _account(home, "ssi", Environment.LIVE)
    files = {path: path.read_bytes() for path in home.rglob("*.enc")}
    found = check()
    assert found["status"] == "warn"
    assert found["detail"] == (
        "missing equitysi/dnse-sandbox (account dnse-sandbox:desk); "
        "missing equitysi/connectors (account ssi:desk). Run: vth plugins install --missing"
    )
    assert {path: path.read_bytes() for path in home.rglob("*.enc")} == files


# --------------------------------------------------------------------------- a run without it


def test_a_run_with_a_missing_algorithm_sends_nothing(
    vth: Vth, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    network = Recording()
    double = order_double("double", Environment.SANDBOX, host="demo.example.com", network=network)
    _no_plugins(monkeypatch)
    monkeypatch.setitem(registry._REGISTRY, "double", double)
    monkeypatch.setattr(plugin_starter, "listed", lambda plugin: True)
    from vector_trading.services.execution.algos import BUILTIN_ALGOS

    monkeypatch.delitem(BUILTIN_ALGOS, "twap", raising=False)
    home = tmp_path / "home"
    load_settings({"VT_HOME": str(home)}).ensure()
    FileStore(home / "connectors").save(stored_account("double", Environment.SANDBOX))
    code, document, _ = vth(
        "exec", "run", "--account", "double:main", "--symbol", "BTCUSDT", "--side", "buy",
        "--qty", "0.001", "--algo", "twap", "--window", "2026-12-28T00:00:00Z/2026-12-28T01:00:00Z",
        "--live",
    )  # fmt: skip
    assert code != 0 and document["error"]["message"] == (
        "The algorithm 'twap' is in the plugin 'equitysi/twap'. Run: vth plugins install equitysi/twap"
    ), document
    assert document["error"]["details"]["plugin"] == "equitysi/twap"
    assert network.requests == []


@pytest.mark.skipif(os.name != "posix", reason="a command of a schedule runs as a POSIX program")
def test_a_schedule_with_a_missing_connector_fails_and_sends_nothing(tmp_path: Path) -> None:
    """A real program started by a real schedule: the core has no connector ``ssi``."""
    home = tmp_path / "home"
    settings = load_settings({"VT_HOME": str(home)}).ensure()
    _account(home, "ssi", Environment.LIVE)
    BotStore(settings.home, lambda: NOW).ensure_father()
    CommandRegistry(settings.home, lambda: NOW).register(
        "father", "read", program=VTH,
        args=["connectors", "account", "ssi:desk", "--json"], env=["VT_HOME"],
    )  # fmt: skip
    store = ScheduleStore(settings.home, lambda: NOW)
    store.add("father", "daily", kind="command", command="read",
              trigger=TriggerInput(cron="0 1 * * *"))  # fmt: skip
    environ = {"PATH": os.environ["PATH"], "HOME": str(tmp_path), "VT_HOME": str(home)}
    commands = CommandRunner(settings.home, lambda: NOW, environ=environ)
    run = Runner(settings.home, lambda: NOW, commands=commands)
    request = RunRequest(home=settings.home, bot_id="father", schedule_id="daily",
                         trigger="manual", actor="user", due_at=None)  # fmt: skip
    claim = run.claim("father", 1)
    final = run.finish(request, claim, run.start(request, claim))
    assert final["status"] != "ok" and final["exit_code"] != 0
    log = run_log_file(bots_root(settings.home), "father", final["run_id"]).read_text()
    assert "The connector 'ssi' is in the plugin 'equitysi/connectors'" in log
    assert "vth plugins install equitysi/connectors" in log
