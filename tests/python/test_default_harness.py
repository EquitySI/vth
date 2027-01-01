"""The harness of a turn that names none (Spec 29 section 3.2, Spec 31 section 6.3).

The plugins are the made-up ones of ``fake_harness_plugin`` and every program is a small script in
the test's folder; the ones a test does not install are pointed at a missing file, so no agent CLI
of this computer is ever found or run.
"""

import json
import os
import stat
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from tests.python.fake_harness_plugin import NAMES, install, made_harnesses, own_path, removed
from tests.python.test_exec_plugins_namespace import Site
from tests.python.test_harness_registry import demo_package, site
from vector_trading.cli.main import app
from vector_trading.errors import ConfigError
from vector_trading.services.bots.schedule_store import ScheduleStore
from vector_trading.services.bots.store import BotStore
from vector_trading.services.chat import harness_registry
from vector_trading.services.chat.default_harness import (
    NONE_INSTALLED,
    chat_default,
    default_harness,
    reported,
)
from vector_trading.services.chat.harnesses import (
    ChatConfig,
    HarnessConfig,
    get_config_path,
    load_config,
    save_config,
    update_harness_config,
)

__all__ = ["made_harnesses", "site"]
pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="the fake harness is a script")

ORDER = ("claude", "codex", "agy", "devin", "grok", "omp", "opencode", "pi", "qwen")
SET_UP = (
    "Harness '{0}' is not installed or detected. "
    "Set path with: vth chat harnesses set {0} --path <PATH>"
)
REPLY = "OK from the fake harness"
_FAKE = """\
#!{python}
import json, sys
if "--version" in sys.argv:
    print("1.0.0")
    raise SystemExit(0)
with open({log!r}, "a", encoding="utf-8") as handle:
    handle.write(json.dumps(sys.argv[1:]) + "\\n")
print(json.dumps({{"type": "result", "session_id": "conv-1", "result": {reply!r}}}))
"""


class Fund:
    """A temporary home whose programs are the ones the test installed, and no others."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.home = root / "home"
        self.home.mkdir()
        self.log = root / "calls.jsonl"
        missing = {name: HarnessConfig(path=str(root / "missing" / name)) for name in ORDER}
        save_config(self.config_path, ChatConfig(harnesses=missing))

    @property
    def config_path(self) -> Path:
        return get_config_path(self.home)

    def install(self, *names: str) -> None:
        for name in names:
            script = self.root / f"fake-{name}"
            script.write_text(
                _FAKE.format(python=sys.executable, log=str(self.log), reply=REPLY),
                encoding="utf-8",
            )
            script.chmod(script.stat().st_mode | stat.S_IEXEC)
            self._set(name, path=str(script))

    def disable(self, name: str) -> None:
        self._set(name, enabled=False)

    def _set(self, name: str, **change: Any) -> None:
        """In the file itself: a home also keeps the settings of a harness that is not installed."""
        config = load_config(self.config_path)
        old = config.harnesses.get(name, HarnessConfig())
        config.harnesses[name] = replace(old, **change)
        save_config(self.config_path, config)

    def save_default(self, name: str | None) -> None:
        config = load_config(self.config_path)
        config.default_harness = name
        save_config(self.config_path, config)

    def chosen(self) -> str:
        """The default, which a list of the harnesses found before also gives."""
        config = load_config(self.config_path)
        name = default_harness(config)
        there = [
            n for n, h in config.harnesses.items()
            if h.path and Path(h.path).exists() and harness_registry.serving(n)
        ]  # fmt: skip
        assert reported(config, there) == (name, None)
        return name

    def send_fails(self, *argv: str) -> str:
        """The message of a turn that names no harness and reaches no program."""
        before = self.calls()
        sent = self.vth("chat", "send", "--new", *argv, "--", "new", "hello")
        assert (sent["ok"], sent["error"]["code"]) == (False, "CONFIG_ERROR"), sent
        assert self.calls() == before, "another harness got the turn"
        return str(sent["error"]["message"])

    def bot(self, **harness: Any) -> None:
        BotStore(self.home, lambda: datetime.now(UTC), departments=None).create(
            "analyst", name="Analyst", **harness
        )

    def vth(self, *argv: str) -> dict[str, Any]:
        out = CliRunner().invoke(app, [*argv[:2], "--home", str(self.home), "--json", *argv[2:]])
        document = json.loads(out.stdout)
        assert isinstance(document, dict)
        return document

    def calls(self) -> list[list[str]]:
        if not self.log.exists():
            return []
        return [json.loads(line) for line in self.log.read_text(encoding="utf-8").splitlines()]


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Fund:
    """A home without any harness plugin."""
    monkeypatch.setenv("PATH", own_path(os.environ.get("PATH", os.defpath)))
    for name in ("VT_BOT_ID", "VT_BOT_DIR", "VT_BOT_ORIGIN", "VT_CANCEL_FILE"):
        monkeypatch.delenv(name, raising=False)
    return Fund(tmp_path)


@pytest.fixture
def fund(made_harnesses: Path, home: Fund) -> Fund:
    """A home with the plugins of all nine harnesses."""
    return home


def session_of(document: dict[str, Any]) -> dict[str, Any]:
    assert document["ok"], document
    session = document["data"]["session"]
    assert isinstance(session, dict)
    return session


# ----- the order -----


def test_the_order_is_the_one_of_the_list_of_the_core(fund: Fund) -> None:
    assert NAMES == harness_registry.listed_names() == harness_registry.installed_names() == ORDER


def test_the_saved_default_is_used_when_it_is_ready(fund: Fund) -> None:
    fund.install("agy", "claude", "codex")
    fund.save_default("codex")

    assert fund.chosen() == "codex"


@pytest.mark.parametrize("first", range(len(ORDER)))
def test_with_no_saved_default_the_first_ready_one_of_the_order_is_used(
    fund: Fund, first: int
) -> None:
    fund.install(*reversed(ORDER[first:]))

    assert fund.chosen() == ORDER[first]


def test_a_harness_that_is_turned_off_is_skipped_in_the_order(fund: Fund) -> None:
    fund.install("agy", "claude", "codex")
    fund.disable("claude")
    assert fund.chosen() == "codex"
    fund.disable("codex")
    assert fund.chosen() == "agy"


def test_a_harness_whose_plugin_is_missing_is_skipped_in_the_order(site: Site, home: Fund) -> None:
    """The program of ``claude`` is here, and nothing installed speaks to it."""
    install(site.folder, "codex", "pi")
    home.install("claude", "pi")
    assert home.chosen() == "pi"
    home.install("codex")
    assert home.chosen() == "codex"


def test_an_installed_plugin_comes_after_those_of_the_list(site: Site, home: Fund) -> None:
    demo_package(site)
    install(site.folder, "qwen")
    home.install("demo-harness")
    assert home.chosen() == "demo-harness"
    home.install("qwen")
    assert home.chosen() == "qwen"


def test_a_plugin_that_does_not_run_is_skipped(site: Site, home: Fund) -> None:
    demo_package(site, "claude", "equitysi.claude-code", source="raise RuntimeError\n")
    install(site.folder, "pi")
    home.install("claude", "pi")
    assert home.chosen() == "pi"


# ----- a saved default that cannot run has no stand-in -----


def test_a_saved_default_without_its_program_fails_for_itself(fund: Fund) -> None:
    fund.install("claude")
    fund.save_default("grok")
    assert fund.chosen() == "grok"
    assert fund.send_fails() == SET_UP.format("grok")


def test_a_saved_default_that_is_turned_off_fails_for_itself(fund: Fund) -> None:
    fund.install("claude", "codex")
    fund.save_default("codex")
    fund.disable("codex")
    assert fund.chosen() == "codex"
    assert "Harness 'codex' is disabled" in fund.send_fails()


@pytest.mark.parametrize("turned_off", [False, True])
def test_a_saved_default_whose_plugin_is_missing_names_the_plugin(
    site: Site, home: Fund, turned_off: bool
) -> None:
    install(site.folder, "claude")
    home.install("claude", "codex")
    home.save_default("codex")
    if turned_off:
        home.disable("codex")
    assert home.chosen() == "codex"
    assert home.send_fails() == (
        "The harness 'codex' is in the plugin 'equitysi/codex'. "
        "Run: vth plugins install equitysi/codex"
    )


def test_a_saved_default_that_no_list_knows_has_no_stand_in(fund: Fund) -> None:
    fund.install("claude")
    fund.save_default("demo-harness")
    assert "No harness 'demo-harness' is installed" in fund.send_fails()


# ----- nothing is installed, or nothing is found -----


@pytest.mark.parametrize("bot", [(), ("--bot", "analyst")], ids=["plain chat", "bot"])
def test_without_any_plugin_a_turn_says_what_to_install(home: Fund, bot: Sequence[str]) -> None:
    home.install("claude")
    home.bot()
    config = load_config(home.config_path)
    assert NONE_INSTALLED == (
        "No chat harness is installed. Run: vth plugins install --starter chat"
    )
    assert home.send_fails(*bot) == NONE_INSTALLED
    assert reported(config, ["claude"]) == (None, NONE_INSTALLED)
    assert chat_default(config) is None


def test_the_list_of_the_harnesses_says_the_default_or_what_to_install(
    site: Site, home: Fund
) -> None:
    shown = home.vth("chat", "harnesses")["data"]
    assert (shown["default_harness"], shown["default_hint"]) == (None, NONE_INSTALLED)
    install(site.folder, "codex", "pi")
    home.install("pi")
    shown = home.vth("chat", "harnesses")["data"]
    assert (shown["default_harness"], shown["default_hint"]) == ("pi", None)
    removed(site.folder, "pi")
    shown = home.vth("chat", "harnesses")["data"]
    assert (shown["default_harness"], shown["default_hint"]) == ("codex", None)


@pytest.mark.parametrize(
    ("installed", "off", "message"),
    [
        (ORDER, (), SET_UP.format("claude")),
        (("qwen", "pi"), (), SET_UP.format("pi")),
        (("claude",), ("claude",), "Harness 'claude' is disabled"),
    ],
)
def test_with_none_that_can_run_the_turn_fails_for_the_first_of_the_order(
    site: Site, home: Fund, installed: Sequence[str], off: Sequence[str], message: str
) -> None:
    install(site.folder, *installed)
    home.install(*off)
    for name in off:
        home.disable(name)
    assert home.chosen() == min(installed, key=ORDER.index)
    assert message in home.send_fails()


def test_a_change_of_a_harness_keeps_the_saved_default_and_a_file_without_one_its_shape(
    fund: Fund,
) -> None:
    fund.install("claude")
    assert set(json.loads(fund.config_path.read_text(encoding="utf-8"))) == {"harnesses"}

    fund.save_default("claude")
    fund.disable("codex")

    assert load_config(fund.config_path).default_harness == "claude"


def test_a_saved_default_that_is_not_text_is_refused(fund: Fund) -> None:
    fund.config_path.write_text('{"harnesses": {}, "default_harness": 3}', encoding="utf-8")

    with pytest.raises(ConfigError, match="'default_harness' must be a harness name or null"):
        load_config(fund.config_path)


# ----- a turn that names no harness -----


@pytest.mark.parametrize("bot", [(), ("--bot", "analyst")], ids=["plain chat", "bot"])
def test_a_turn_without_a_harness_runs_on_the_one_that_is_ready(
    fund: Fund, bot: Sequence[str]
) -> None:
    fund.install("claude")
    fund.bot()

    document = fund.vth("chat", "send", "--new", *bot, "--", "new", "hello")

    assert session_of(document)["harness"] == "claude"
    assert document["data"]["message"]["content"] == REPLY
    assert len(fund.calls()) == 1


def test_a_later_turn_keeps_the_harness_of_its_session_when_the_default_changes(
    fund: Fund,
) -> None:
    fund.install("claude")
    fund.bot()
    first = session_of(fund.vth("chat", "send", "--new", "--bot", "analyst", "--", "new", "one"))
    fund.install("agy", "codex")
    fund.save_default("codex")

    later = session_of(fund.vth("chat", "send", "--", first["id"], "two"))

    assert (later["id"], later["harness"]) == (first["id"], "claude")
    assert [call[1] for call in fund.calls()] == ["one", "two"]


def test_a_later_turn_fails_when_the_harness_of_its_session_is_gone(fund: Fund) -> None:
    """The stored choice is as strict as a named one: the session never moves by itself."""
    fund.install("claude")
    first = session_of(fund.vth("chat", "send", "--new", "--", "new", "one"))
    fund.disable("claude")
    fund.install("codex")

    document = fund.vth("chat", "send", "--", first["id"], "two")

    assert document["error"]["code"] == "CONFIG_ERROR"
    assert "Harness 'claude' is disabled" in document["error"]["message"]


@pytest.mark.parametrize("command", ["new", "home", "renew"])
def test_a_session_made_without_a_turn_stores_the_harness_that_is_ready(
    fund: Fund, command: str
) -> None:
    fund.install("claude")
    fund.bot()

    out = CliRunner().invoke(
        app,
        ["chat", "sessions", command, "--home", str(fund.home), "--json", "--bot", "analyst"],
    )

    data = json.loads(out.stdout)["data"]
    session = data if command == "new" else data["session" if command == "home" else "home"]
    assert session["harness"] == "claude"


# ----- a harness or a model that is named -----


def test_a_harness_the_bot_names_never_falls_back(fund: Fund) -> None:
    fund.install("claude")
    fund.save_default("claude")
    fund.bot(harness="codex")

    document = fund.vth("chat", "send", "--new", "--bot", "analyst", "--", "new", "hello")

    assert document["error"]["code"] == "CONFIG_ERROR"
    assert "Harness 'codex' is not installed" in document["error"]["message"]
    assert fund.calls() == []


def test_a_harness_the_person_names_never_falls_back(fund: Fund) -> None:
    fund.install("claude", "codex")
    fund.disable("codex")
    fund.bot()

    document = fund.vth(
        "chat", "send", "--new", "--bot", "analyst", "--harness", "codex", "--", "new", "hello"
    )

    assert "Harness 'codex' is disabled" in document["error"]["message"]
    assert fund.calls() == []


def test_a_named_model_goes_to_the_chosen_harness_as_it_is(fund: Fund) -> None:
    """A model of another harness is not replaced by one of the harness that is ready."""
    fund.install("claude")
    fund.bot(model="gemini-4-hydrogen-low")

    session = session_of(fund.vth("chat", "send", "--new", "--bot", "analyst", "--", "new", "x"))

    assert (session["harness"], session["model"]) == ("claude", "gemini-4-hydrogen-low")
    call = fund.calls()[0]
    assert call[call.index("--model") + 1] == "gemini-4-hydrogen-low"


def test_a_model_the_harness_does_not_offer_fails_and_is_not_replaced(fund: Fund) -> None:
    listed = fund.root / "fake-opencode"
    listed.write_text(
        f"#!{sys.executable}\nimport sys\n"
        "print('1.0.0' if '--version' in sys.argv else 'opencode/big-pickle')\n",
        encoding="utf-8",
    )
    listed.chmod(0o755)
    update_harness_config(fund.config_path, "opencode", path=str(listed))

    document = fund.vth("chat", "send", "--new", "--model", "opus", "--", "new", "hello")

    assert document["error"]["code"] == "MODEL_NOT_OFFERED"


@pytest.mark.parametrize("ready", [("qwen",), ("agy", "qwen"), ()])
def test_what_a_named_harness_does_never_depends_on_which_default_is_ready(
    fund: Fund, ready: tuple[str, ...]
) -> None:
    """The model of a bot without a harness goes with the chat default, not with the named one."""
    fund.install(*ready)
    fund.bot(model="gemini-4-hydrogen-low")

    out = CliRunner().invoke(
        app,
        ["chat", "sessions", "new", "--home", str(fund.home), "--json", "--bot", "analyst",
         "--harness", "qwen"],
    )  # fmt: skip

    session = json.loads(out.stdout)["data"]
    assert (session["harness"], session["model"]) == ("qwen", "coder-model")


# ----- the example fund: a scheduled run -----


def test_an_example_schedule_runs_on_a_computer_with_only_claude(fund: Fund) -> None:
    """``vth examples setup``, then one of its schedules: the run and its session name claude."""
    fund.install("claude")
    env = {k: v for k, v in os.environ.items() if not k.startswith("VT_")}
    env |= {"VT_HOME": str(fund.home), "HOME": str(fund.root)}

    def vth(*argv: str) -> dict[str, Any]:
        out = subprocess.run(
            [sys.executable, "-m", "vector_trading.cli.main", *argv, "--json"],
            env=env, cwd=fund.root, capture_output=True, text=True, timeout=600, check=False,
        )  # fmt: skip
        assert out.returncode == 0, out.stdout + out.stderr
        document = json.loads(out.stdout)
        assert isinstance(document, dict)
        return document

    vth("examples", "setup")
    run = vth("bots", "schedules", "run", "demo-cio", "morning-brief")["data"]

    assert (run["status"], run["error"], run["harness"]) == ("ok", None, "claude")
    stored = ScheduleStore(fund.home, lambda: datetime.now(UTC)).runs("demo-cio")[0]
    assert (stored["run_id"], stored["harness"]) == (run["run_id"], "claude")
    shown = vth("chat", "sessions", "show", run["session_id"])["data"]["session"]
    assert (shown["harness"], shown["bot_id"]) == ("claude", "demo-cio")
    assert len(fund.calls()) == 1
