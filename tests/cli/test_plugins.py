"""``vth plugins`` on the command line (Spec 37): install, update, list and remove through the
real CLI and the real check child, and every refusal of who may change plugins.

The fake ``_run`` answers git and pip from a fixture tree: the stage and the install copy the
tree into a folder, and the check child is the real ``python -P -m
vector_trading.services.plugin_manager --check`` with that folder on ``PYTHONPATH``. No pip or git
process runs, and nothing is installed into an environment.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from datetime import UTC, datetime
from importlib import metadata
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from vector_trading.cli import runner
from vector_trading.cli.main import app
from vector_trading.errors import ConfigError
from vector_trading.extensions.manifest import parse_package_manifest
from vector_trading.services import plugin_manager as pm
from vector_trading.services import plugin_review_facts
from vector_trading.services.bots._lock import FileLock

sys.path.append(str(Path(__file__).parents[1] / "python"))

import test_plugin_harness_kind as harness
import test_plugin_versions_python as packages
from test_plugin_harness_kind import shelf  # noqa: F401
from test_plugin_manager import git_home  # noqa: F401
from test_plugin_versions_python import World, world  # noqa: F401

SHA = "c" * 40
URL = "https://git.example.test/owner/vector-trading-exec"
PYPROJECT = """\
[build-system]
requires = ["setuptools>=77"]
build-backend = "setuptools.build_meta"

[project]
name = "vector-trading-exec"
version = "0.4.0"
"""
ALGO = """\
from collections.abc import Mapping
from typing import Any

from vector_trading.services.execution import EXEC_CONTRACT_REVISION, Finish


class Halves:
    name = "pkgfix-halves"
    version = "1.0.0"
    options_schema: Mapping[str, str] = {{}}
    contract_revision = {revision}
    plan_with_history = None

    def validate(self, parent: Any, constraints: Any) -> None:
        del parent, constraints

    def plan(self, parent: Any, constraints: Any) -> tuple[Any, ...]:
        return ()

    def decide(self, snapshot: Any, state: Any) -> Any:
        return Finish("done")


def algorithms() -> list[Halves]:
    return [Halves()]
"""
CHANGE_ARGV = {
    "install": ["plugins", "install", "vector-trading-exec", "--url", URL, "--commit", SHA],
    "update": ["plugins", "update", "vector-trading-exec"],
    "remove": ["plugins", "remove", "vector-trading-exec"],
}


def _lay_out(target: Path, *, revision: str, commit: str | None) -> None:
    """The fixture package as ``pip --target`` lays it out."""
    package = target / "vector_trading_exec"
    package.mkdir(parents=True, exist_ok=True)
    (package / "__init__.py").write_text(ALGO.format(revision=revision))
    info = target / "vector_trading_exec-0.4.0.dist-info"
    info.mkdir(exist_ok=True)
    (info / "METADATA").write_text(
        "Metadata-Version: 2.1\nName: vector-trading-exec\nVersion: 0.4.0\n"
    )
    (info / "RECORD").write_text("vector_trading_exec/__init__.py,,\n")
    (info / "entry_points.txt").write_text(
        "[vector_trading.execution]\nxa = vector_trading_exec:algorithms\n"
    )
    if commit:
        direct = {"url": URL, "vcs_info": {"vcs": "git", "commit_id": commit}}
        (info / "direct_url.json").write_text(json.dumps(direct))


class Fake:
    """The fake ``_run``: git and pip answered from the fixture, the check child real."""

    def __init__(self, tmp: Path) -> None:
        self.site = tmp / "site"
        self.site.mkdir()
        self.calls: list[list[str]] = []
        self.events: list[str] = []
        self.revision = "EXEC_CONTRACT_REVISION"

    def distribution(self, name: str) -> metadata.Distribution | None:
        for dist in metadata.distributions(path=[str(self.site)]):
            if pm._normalize(dist.name) == name:
                return dist
        return None

    def __call__(
        self,
        argv: list[str],
        *,
        timeout: float,
        cwd: Path | None = None,
        extra_env: dict[str, str] | None = None,
    ) -> subprocess.CompletedProcess[str]:
        self.calls.append(list(argv))
        self.events.append(" ".join(argv[:4]))
        out = ""
        if argv[:2] == ["git", "--version"]:
            out = "git version 2.43.0\n"
        elif argv[1:3] == ["ls-remote", "--get-url"]:
            out = argv[3] + "\n"
        elif argv[1:3] == ["ls-remote", "--exit-code"]:
            out = f"{SHA}\tHEAD\n"
        elif argv[0] == "git" and "for-each-ref" in argv:
            out = "refs/remotes/origin/main\n"
        elif argv[0] == "git" and "ls-tree" in argv:
            out = "100644 blob x\tpyproject.toml\x00100644 blob y\tvector_trading_exec/__init__.py\x00"
        elif argv[0] == "git" and argv[3:] == ["cat-file", "blob", "x"]:
            out = PYPROJECT
        elif argv[1:4] == ["-m", "pip", "install"]:
            if "--target" in argv:
                target = Path(argv[argv.index("--target") + 1])
                _lay_out(target, revision=self.revision, commit=SHA)
            else:
                shutil.rmtree(self.site)
                _lay_out(self.site, revision=self.revision, commit=SHA)
        elif argv[1:4] == ["-m", "pip", "uninstall"]:
            shutil.rmtree(self.site)
            self.site.mkdir()
        elif argv[1] == "-P":
            return self.child(argv, cwd, extra_env)
        return subprocess.CompletedProcess(argv, 0, out, "")

    def child(
        self, argv: list[str], cwd: Path | None, extra_env: dict[str, str] | None
    ) -> subprocess.CompletedProcess[str]:
        env = pm._child_env(os.environ)
        paths = [str(self.site)]
        if extra_env and "PYTHONPATH" in extra_env:
            paths.insert(0, extra_env["PYTHONPATH"].split(os.pathsep)[0])
        env["PYTHONPATH"] = os.pathsep.join(paths)
        return subprocess.run(
            argv, capture_output=True, text=True, cwd=cwd, env=env,
            stdin=subprocess.DEVNULL, timeout=120, check=False,
        )  # fmt: skip


@pytest.fixture
def fake(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Fake:
    state = Fake(tmp_path)
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("VT_BOT_ID", raising=False)
    monkeypatch.setattr(pm, "_run", state)
    monkeypatch.setattr(pm, "_distribution", state.distribution)
    monkeypatch.setattr(runner, "_leads_terminal", lambda: True)
    return state


def _vth(home: Path, *argv: str, typed: bool = True) -> tuple[int, str, str]:
    """Run ``vth <argv> --json`` in process; ``typed`` makes it this process's command line."""
    words = [*argv, "--json", "--home", str(home)]
    saved = sys.argv
    sys.argv = ["vth", *words] if typed else ["vth"]
    try:
        result = CliRunner().invoke(app, words)
    finally:
        sys.argv = saved
    return result.exit_code, result.stdout, result.stderr


def _ok(out: tuple[int, str, str]) -> dict[str, Any]:
    code, stdout, stderr = out
    assert code == 0, stdout + stderr
    envelope = json.loads(stdout)
    assert envelope["ok"] is True
    return envelope["data"]


# ---------------------------------------------------------------------- install, update, remove


def test_install_list_update_remove(fake: Fake, tmp_path: Path) -> None:
    code, stdout, stderr = _vth(tmp_path, *CHANGE_ARGV["install"])
    data = _ok((code, stdout, stderr))
    assert data["status"] == "changed"
    assert data["after"] == {"version": "0.4.0", "commit": SHA}
    assert data["restart_required"] is True
    assert f"vector-trading-exec: {URL} at {SHA}" in stderr

    listed = _ok(_vth(tmp_path, "plugins", "list"))
    item = listed["items"][1]
    assert (item["status"], item["provides"], item["version"]) == ("ok", ["pkgfix-halves"], "0.4.0")
    assert item["source"] == {"kind": "git", "url": URL, "commit": SHA, "folder": None}
    assert listed["items"][0]["status"] == "not_installed"

    fake.calls.clear()
    data = _ok(_vth(tmp_path, "plugins", "update", "vector-trading-exec"))
    assert data["status"] == "unchanged"
    assert data["restart_required"] is False
    assert not [c for c in fake.calls if "clone" in c or c[1:3] == ["-m", "pip"]]

    data = _ok(_vth(tmp_path, *CHANGE_ARGV["remove"]))
    assert (data["status"], data["after"]) == ("changed", None)
    left = _ok(_vth(tmp_path, "plugins", "list"))["items"]
    # No source holds the exec package, so it is in the list only while it is installed.
    assert [(i["name"], i["status"]) for i in left] == [
        ("vector-trading-connectors", "not_installed")
    ]


def test_the_notice_comes_before_pip_on_ndjson(fake: Fake, tmp_path: Path) -> None:
    words = [*CHANGE_ARGV["install"], "--ndjson", "--home", str(tmp_path)]
    saved = sys.argv
    sys.argv = ["vth", *words]
    try:
        result = CliRunner().invoke(app, words)
    finally:
        sys.argv = saved
    events = [json.loads(line) for line in result.stdout.splitlines() if line.strip()]
    notices = [e for e in events if e["event"] == "notice"]
    source = f"vector-trading-exec: {URL} at {SHA}"
    assert source in [notice["message"] for notice in notices]
    stages = [e["stage"] for e in events if e["event"] == "progress"]
    # twice "resolve": which plugin the address has, then the staged install of it
    assert stages == ["resolve", "resolve", "inspect", "stage", "check", "install", "verify"]
    assert events[-1]["event"] == "result"
    assert events.index(notices[-1]) < [e.get("stage") for e in events].index("stage")


def test_a_broken_staged_build_changes_nothing(fake: Fake, tmp_path: Path) -> None:
    fake.revision = "99"
    code, stdout, stderr = _vth(tmp_path, *CHANGE_ARGV["install"])
    assert code == 1, stdout + stderr
    envelope = json.loads(stdout)
    assert envelope["ok"] is True
    assert envelope["data"]["status"] == "check_failed"
    assert envelope["data"]["error"].startswith("ExecutionPluginError: ")
    assert list(fake.site.iterdir()) == []
    assert not [c for c in fake.calls if "--force-reinstall" in c]


def test_text_output_is_a_record_with_the_restart_line(fake: Fake, tmp_path: Path) -> None:
    words = [*CHANGE_ARGV["install"], "--home", str(tmp_path)]
    saved = sys.argv
    sys.argv = ["vth", *words]
    try:
        result = CliRunner().invoke(app, words)
    finally:
        sys.argv = saved
    assert result.exit_code == 0, result.stdout + result.stderr
    assert "status  changed" in result.stdout
    assert result.stdout.rstrip().endswith(pm.RESTART)
    listed = CliRunner().invoke(app, ["plugins", "list", "--home", str(tmp_path)])
    assert "vector-trading-exec" in listed.stdout and "pkgfix-halves" in listed.stdout


# ---------------------------------------------------------------------- who may change plugins


def _terminal_message(action: str) -> str:
    return (
        f"vth plugins {action} runs only when a person types it on their own terminal (Linux or "
        "macOS); the gateway, the desktop app, bots, the phone and programs that start vth "
        "cannot change plugins. On Windows, install with pip as docs/cli/14_plugins.md shows, "
        "then run: vth plugins list"
    )


def _refused(out: tuple[int, str, str], message: str) -> None:
    code, stdout, stderr = out
    assert code == 1, stdout + stderr
    envelope = json.loads(stdout)
    assert envelope["ok"] is False
    assert envelope["error"]["code"] == "CONFIG_ERROR"
    assert envelope["error"]["message"] == message


@pytest.mark.parametrize("action", sorted(CHANGE_ARGV))
def test_a_program_is_refused(
    fake: Fake, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, action: str
) -> None:
    monkeypatch.setattr(runner, "_leads_terminal", lambda: False)
    _refused(_vth(tmp_path, *CHANGE_ARGV[action]), _terminal_message(action))
    assert fake.calls == []


@pytest.mark.parametrize("action", sorted(CHANGE_ARGV))
def test_a_bot_is_refused(
    fake: Fake, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, action: str
) -> None:
    monkeypatch.setenv("VT_BOT_ID", "analyst")
    _refused(_vth(tmp_path, *CHANGE_ARGV[action]), _terminal_message(action))
    assert fake.calls == []


@pytest.mark.parametrize("action", sorted(CHANGE_ARGV))
def test_a_name_not_on_the_command_line_is_refused(fake: Fake, tmp_path: Path, action: str) -> None:
    _refused(_vth(tmp_path, *CHANGE_ARGV[action], typed=False), _terminal_message(action))
    assert fake.calls == []


NAMELESS = {
    "url": ["plugins", "install", "--url", "https://github.com/kimnt93/demo"],
    "url in one word": ["plugins", "install", "--url=https://github.com/kimnt93/demo"],
    "path": ["plugins", "install", "--path", "/nonexistent"],
    "path in one word": ["plugins", "install", "--path=/nonexistent"],
}


@pytest.mark.parametrize("argv", NAMELESS.values(), ids=NAMELESS)
def test_an_install_without_a_name_is_guarded_by_its_address_or_folder(
    fake: Fake, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, argv: list[str]
) -> None:
    code, stdout, stderr = _vth(tmp_path, *argv)  # typed: it gets past the guard, to the source
    assert code == 1 and "on their own terminal" not in stdout + stderr
    fake.calls.clear()
    _refused(_vth(tmp_path, *argv, typed=False), _terminal_message("install"))
    monkeypatch.setenv("VT_BOT_ID", "analyst")
    _refused(_vth(tmp_path, *argv), _terminal_message("install"))
    monkeypatch.delenv("VT_BOT_ID")
    monkeypatch.setattr(runner, "_leads_terminal", lambda: False)
    _refused(_vth(tmp_path, *argv), _terminal_message("install"))
    assert fake.calls == []


@pytest.mark.parametrize("action", sorted(CHANGE_ARGV))
def test_frozen_is_refused(
    fake: Fake, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, action: str
) -> None:
    monkeypatch.setattr(pm, "_install_mode", lambda: "frozen_sidecar")
    _refused(
        _vth(tmp_path, *CHANGE_ARGV[action]),
        "this vth is the desktop app's bundled build, which cannot install plugin packages; "
        "install vth with Python to use them",
    )
    assert fake.calls == []


@pytest.mark.parametrize("action", sorted(CHANGE_ARGV))
def test_a_held_lock_is_refused(fake: Fake, tmp_path: Path, action: str) -> None:
    _lay_out(fake.site, revision="EXEC_CONTRACT_REVISION", commit="d" * 40)
    lock = FileLock(pm._lock_path())
    assert lock.try_acquire()
    try:
        _refused(
            _vth(tmp_path, *CHANGE_ARGV[action]),
            "another plugin change is running in this Python environment; wait for it to "
            "finish and run the command again",
        )
    finally:
        lock.release()
    assert fake.calls == []


# ---------------------------------------------------------------------- a real terminal

# Runs argv[1:] as the command line of a new terminal: the child leads its session and the
# foreground process group of a new pseudo-terminal, as a shell with job control starts it.
# Its standard output and error stay this process's pipes, so they read as with no terminal.
TERMINAL = """\
import os, pty, signal, sys
out, err = os.dup(1), os.dup(2)
pid, fd = pty.fork()
if pid == 0:
    os.dup2(out, 1)
    os.dup2(err, 2)
    os.execv(sys.argv[1], sys.argv[1:])
os.close(out)
os.close(err)
signal.signal(signal.SIGTERM, lambda *_: os.kill(pid, signal.SIGTERM))
while True:
    try:
        if not os.read(fd, 65536):
            break
    except OSError:
        break
sys.exit(os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]))
"""

# A program that starts vth as its child, as the terminal UI and the desktop app do.
CHILD = "import subprocess, sys; sys.exit(subprocess.run(sys.argv[1:]).returncode)"

VTH = str(Path(sys.executable).parent / "vth")
NOPE = ("plugins", "install", "vector-trading-nope", "--path", "/nonexistent")


def _env(home: Path) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("VT_") and k != "HOME"}
    return {**env, "HOME": str(home), "VT_HOME": str(home)}


def _envelope(done: subprocess.CompletedProcess[str]) -> dict[str, Any]:
    lines = [line for line in done.stdout.splitlines() if line.startswith('{"ok"')]
    return json.loads(lines[-1])


@pytest.mark.skipif(os.name != "posix", reason="a pty needs POSIX")
def test_a_person_on_a_real_terminal_passes_the_caller_check(tmp_path: Path) -> None:
    typed = subprocess.run(
        [sys.executable, "-c", TERMINAL, VTH, *NOPE, "--json"], capture_output=True,
        text=True, env=_env(tmp_path), cwd=tmp_path, stdin=subprocess.DEVNULL, timeout=300,
        check=False,
    )  # fmt: skip
    assert typed.returncode == 1, typed.stdout + typed.stderr
    assert _envelope(typed)["error"]["message"] == "/nonexistent is not a folder"
    program = subprocess.run(
        [sys.executable, "-c", TERMINAL, sys.executable, "-c", CHILD, VTH, *NOPE, "--json"],
        capture_output=True, text=True, env=_env(tmp_path), cwd=tmp_path,
        stdin=subprocess.DEVNULL, timeout=300, check=False,
    )  # fmt: skip
    assert program.returncode == 1, program.stdout + program.stderr
    assert _envelope(program)["error"]["message"] == _terminal_message("install")


# ---------------------------------------------------------------------- bots, phone, desktop


def _bots_home(tmp_path: Path) -> Path:
    from vector_trading.services.bots.store import BotStore

    home = tmp_path / "bots-home"
    home.mkdir()
    store = BotStore(home, lambda: datetime(2026, 11, 30, tzinfo=UTC))
    store.ensure_father()
    store.create("analyst", name="Analyst", platform_access="read")
    return home


@pytest.mark.parametrize("bot", ["father", "analyst"])
def test_the_bot_guard_refuses_changes(
    tmp_path: Path, bot: str, capsys: pytest.CaptureFixture[str]
) -> None:
    from vector_trading.services.bots import guard

    home = _bots_home(tmp_path)
    for argv in CHANGE_ARGV.values():
        with pytest.raises(SystemExit) as stop:
            guard.enforce(argv, {"VT_BOT_ID": bot, "VT_HOME": str(home)})
        assert stop.value.code != 0
    capsys.readouterr()


def test_the_bot_guard_allows_list_for_the_father(tmp_path: Path) -> None:
    from vector_trading.services.bots import guard

    home = _bots_home(tmp_path)
    guard.enforce(["plugins", "list"], {"VT_BOT_ID": "father", "VT_HOME": str(home)})


def test_the_phone_refuses_all_four() -> None:
    from vector_trading.services.remote.scopes import MOBILE, REFUSED

    names = {"plugins list", "plugins install", "plugins update", "plugins remove"}
    assert names <= set(REFUSED)
    assert not names & set(MOBILE)


def test_the_desktop_allowlist_has_list_only() -> None:
    root = Path(__file__).resolve().parents[2]
    rows = json.loads((root / "apps" / "desktop" / "src-tauri" / "allowlist.json").read_text())
    names = {row["name"] for row in rows}
    assert "plugins list" in names
    assert not {"plugins install", "plugins update", "plugins remove"} & names


def test_startup_does_not_import_the_service() -> None:
    code = (
        "import sys, vector_trading.cli.main; "
        "print('vector_trading.services.plugin_manager' in sys.modules)"
    )
    done = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, timeout=120, check=False,
        env={k: v for k, v in os.environ.items() if not k.startswith("VT_")},
    )  # fmt: skip
    assert done.stdout.strip() == "False", done.stderr


def test_list_on_this_environment_starts_no_process(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[Any] = []
    monkeypatch.setattr(pm, "_run", lambda *a, **k: calls.append(a))
    monkeypatch.setattr(pm, "_distribution", lambda name: None)
    data = _ok(_vth(tmp_path, "plugins", "list"))
    assert data["changes"] == "terminal"
    assert data["cli"] in ("vth", VTH)
    assert calls == []


def test_list_items_carry_their_tier_and_the_text_starts_with_the_name_and_the_id(
    fake: Fake, tmp_path: Path
) -> None:
    listed = _ok(_vth(tmp_path, "plugins", "list"))
    assert listed["items"], "the catalog rows are listed"
    for item in listed["items"]:
        assert item["tier"] == ("official" if item["owner"] == "equitysi" else "community")
    result = CliRunner().invoke(app, ["plugins", "list", "--home", str(tmp_path)])
    assert result.exit_code == 0, result.output
    header, first = result.stdout.splitlines()[:2]
    assert header.split()[:5] == ["Name", "Id", "Kind", "Tier", "Status"]
    assert first.split()[:4] == ["connectors", "equitysi.connectors", "connector", "official"]


# ---------------------------------------------------------------- a chat harness that asks for more

MORE = (
    ('programs = ["demo-agent"]', 'programs = ["demo-agent", "other-agent"]'),
    ('environment = ["DEMO_AGENT_CONFIG"]', 'environment = ["DEMO_AGENT_CONFIG", "OTHER_CONFIG"]'),
    ('fields = ["model"]', 'fields = ["effort", "model"]'),
    (harness.SENDS, "Your words, to example.test."),
)


@pytest.fixture
def typed(shelf: World, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:  # noqa: F811
    """``vth plugins <argv>`` typed on a terminal where nobody answers; ``shelf`` holds the demo
    harness 1.0.0, which is installed."""
    monkeypatch.setattr(runner, "_leads_terminal", lambda: True)

    def run(*argv: str) -> tuple[int, str, str]:
        shutil.rmtree(shelf.pip.tmp / "cache", ignore_errors=True)
        return _vth(tmp_path / "home", "plugins", *argv)

    _ok(run("install", harness.PLUGIN))
    return run


def _release(shelf: World, *changes: tuple[str, str]) -> None:  # noqa: F811
    """The catalog also lists the demo harness 1.1.0, whose manifest has ``changes``."""
    folder = f"harness/{harness.PLUGIN}/1.1.0"
    first = str(packages._git(shelf.repo, "rev-parse", "HEAD").stdout.strip())
    second = packages._commit(shelf.repo, harness.package_files("1.1.0", folder, *changes))
    line = harness.catalog_line({"1.0.0": first, "1.1.0": second}, "1.1.0")
    harness.publish(shelf, line, revision=2)


def _here(shelf: World) -> str | None:  # noqa: F811
    dist = shelf.pip.installed(harness.PACKAGE)
    return None if dist is None else str(dist.version)


def test_an_update_of_a_harness_that_adds_a_program_needs_a_second_yes(
    typed: Any,
    shelf: World,  # noqa: F811
) -> None:
    _release(shelf, MORE[0])
    calls = list(shelf.pip.calls)
    code, stdout, stderr = typed("update", harness.PLUGIN)
    assert (code, _here(shelf)) == (1, "1.0.0"), stdout + stderr
    error = json.loads(stdout)["error"]
    assert error["code"] == "CONFIG_ERROR"
    assert "kimnt93/demo 1.1.0 asks for more than the installed 1.0.0" in error["message"]
    named = "vth plugins update kimnt93/demo --version 1.1.0 --accept-changes"
    assert named in error["message"]
    assert error["details"]["problems"] == ["starts the program, with your rights: other-agent"]
    assert not {"stage", "install"} & set(shelf.pip.calls[len(calls) :]), "nothing was built"

    _ok(typed(*named.split()[2:]))
    assert _here(shelf) == "1.1.0"


@pytest.mark.parametrize("words", [("update",), ("install",)], ids=["update", "install"])
def test_a_harness_that_asks_for_more_is_refused_by_name_and_never_waits(
    typed: Any,
    shelf: World,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    words: tuple[str, ...],
) -> None:
    def ask(*_args: Any, **_kwargs: Any) -> str:
        raise AssertionError("the terminal waits for an answer")

    for place in ("builtins.input", "typer.confirm", "typer.prompt"):
        monkeypatch.setattr(place, ask)
    _release(shelf, *MORE)
    code, stdout, stderr = typed(*words, harness.PLUGIN)
    assert (code, _here(shelf)) == (1, "1.0.0"), stdout + stderr
    error = json.loads(stdout)["error"]
    assert "vth plugins update kimnt93/demo --version 1.1.0 --accept-changes" in error["message"]
    assert error["details"]["problems"] == [
        "starts the program, with your rights: other-agent",
        "sets for its program: OTHER_CONFIG",
        "reads: ~/.demo-agent/settings.json: effort",
        f"what is sent, until now: {harness.SENDS}",
        "what is sent: Your words, to example.test.",
    ]


def test_a_harness_that_asks_for_less_or_the_same_goes_on(
    typed: Any,
    shelf: World,  # noqa: F811
) -> None:
    _release(shelf, *MORE[:3])
    _ok(typed("update", harness.PLUGIN, "--accept-changes"))
    _ok(typed("update", harness.PLUGIN, "--version", "1.0.0"))
    assert _here(shelf) == "1.0.0", "the way back asks for less"
    _ok(typed("install", harness.PLUGIN, "--version", "1.0.0"))


def test_other_words_on_what_is_sent_need_the_yes_too(
    typed: Any,
    shelf: World,  # noqa: F811
) -> None:
    _release(shelf, MORE[3])
    code, stdout, stderr = typed("update", harness.PLUGIN)
    assert (code, _here(shelf)) == (1, "1.0.0"), stdout + stderr
    assert json.loads(stdout)["error"]["details"]["problems"] == [
        f"what is sent, until now: {harness.SENDS}",
        "what is sent: Your words, to example.test.",
    ]


def test_a_harness_whose_installed_manifest_is_gone_needs_the_yes_for_all(
    typed: Any,
    shelf: World,  # noqa: F811
) -> None:
    _release(shelf)
    shutil.rmtree(Path.home() / ".vector-trading" / "plugins" / "readme")
    for words in ("update", "install"):
        code, stdout, stderr = typed(words, harness.PLUGIN)
        assert (code, _here(shelf)) == (1, "1.0.0"), stdout + stderr
        error = json.loads(stdout)["error"]
        assert "the manifest of the installed 1.0.0 cannot be read" in error["message"]
        assert error["details"]["problems"] == [
            "starts the program, with your rights: demo-agent",
            "sets for its program: DEMO_AGENT_CONFIG",
            "reads: ~/.demo-agent/settings.json: model",
            f"what is sent: {harness.SENDS}",
        ]
    _ok(typed("update", harness.PLUGIN, "--accept-changes"))
    assert _here(shelf) == "1.1.0"


def _write(folder: Path, version: str, *changes: tuple[str, str]) -> None:
    """The demo harness in a local folder, with its README."""
    for name, text in harness.package_files(version, "demo/1", *changes).items():
        path = folder / name.removeprefix("demo/").removeprefix("1/")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)


def test_a_harness_from_another_place_is_not_taken_by_an_update(
    typed: Any,
    shelf: World,  # noqa: F811
    tmp_path: Path,
) -> None:
    """``update`` reads the place that the installed one came from, so the refusal of an install
    from a folder does not name it."""
    folder = tmp_path / "mine"
    _write(folder, "1.2.0", MORE[0])
    code, stdout, stderr = typed("install", "--path", str(folder))
    assert (code, _here(shelf)) == (1, "1.0.0"), stdout + stderr
    message = json.loads(stdout)["error"]["message"]
    assert "vth plugins remove kimnt93/demo, then install it again" in message
    assert "--accept-changes" not in message


def test_a_harness_from_its_own_folder_or_address_names_the_update(
    typed: Any,
    shelf: World,  # noqa: F811
    tmp_path: Path,
) -> None:
    url, folder = "https://github.com/test/community", tmp_path / "mine"
    git, local = {"kind": "git", "url": url}, {"kind": "folder", "path": str(folder)}
    assert pm._same_place(git, url, None) and pm._same_place(local, None, folder)
    for installed, there, path in (
        (git, f"{url}-2", None), (git, None, folder), (local, url, None), (None, url, None),
        (local, None, tmp_path / "other"),
    ):  # fmt: skip
        assert not pm._same_place(installed, there, path), (installed, there, path)

    before = pm._state(shelf.pip.installed(harness.PACKAGE))
    text = harness.edited('["DEMO_AGENT_CONFIG"]', '["DEMO_AGENT_CONFIG", "OTHER_CONFIG"]')
    manifest = parse_package_manifest(text).to_dict()
    for commit, at in ((None, ""), (SHA, f" --commit {SHA}")):
        with pytest.raises(ConfigError) as refused:
            plugin_review_facts.refuse_more(
                harness.PACKAGE, before, manifest, "1.1.0", release=None, commit=commit,
                elsewhere=False,
            )  # fmt: skip
        assert f"vth plugins update kimnt93/demo{at} --accept-changes" in str(refused.value)
        problems = refused.value.details["problems"]
        assert problems == ["sets for its program: OTHER_CONFIG"]


def test_the_words_of_a_harness_print_as_one_plain_line() -> None:
    more = {what: [] for what in ("permissions", "hosts", "credentials", "environment", "reads")}
    words = {"old": "", "new": "a\x1b[31m red\r\nyou agreed\u202e" + "x" * 900}
    lines = plugin_review_facts._lines({**more, "programs": ["p\x07q"], "sends": words})
    assert lines[0] == "starts the program, with your rights: p q"
    assert lines[1] == "what is sent, until now: nothing was said"
    assert lines[2].startswith("what is sent: a [31m red  you agreed") and len(lines[2]) < 330
    assert all(line.isprintable() for line in lines)
