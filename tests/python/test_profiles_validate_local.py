"""``profiles show``, ``validate`` and ``calendar`` read an outside file only for a local call.

The local call is the one ``--profile <path>`` accepts (Spec 30 section 4, Spec 31 section 5):
no gateway call, no ``VT_BOT_ID``, the path in this process's own argv, and ``vth`` leading the
foreground process group of its terminal. Every other caller stays inside the profiles directory
and learns nothing of an outside file. The functional tests run the installed ``vth`` command
on a temporary home; outside files are made up and live in the test's temporary folder.
"""

from __future__ import annotations

import json
import os
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest

from vector_trading.services.settings import Settings, load_settings

# Made-up field names and values: neither may appear in the answer to a refused call.
MARKERS = ("zq_marker_field", "ZQ-MARKER-VALUE-7731", "zq_parent_marker")

OUTSIDE = {
    "fields.yaml": "zq_marker_field: ZQ-MARKER-VALUE-7731\nmarket_id: zq\n",
    "broken.yaml": "market_id: zq\nzq_marker_field: ZQ-MARKER-VALUE-7731: [\n",
    "extends.yaml": "extends: zq_parent_marker\nmarket_id: zq\n",
}

LONG_SHORT = """\
extends: binance_spot
market_id: binance_spot_longshort
description: Research profile that allows free short positions
allow_short: true
"""

CALENDAR = ("--from", "2026-03-02", "--to", "2026-03-06")

# Runs argv[1:] as the command line of a new terminal: the child leads its session and the
# foreground process group of a new pseudo-terminal, as a shell with job control starts it.
TERMINAL = """\
import os, pty, signal, sys
pid, fd = pty.fork()
if pid == 0:
    os.execv(sys.argv[1], sys.argv[1:])
signal.signal(signal.SIGTERM, lambda *_: os.kill(pid, signal.SIGTERM))
while True:
    try:
        chunk = os.read(fd, 65536)
    except OSError:
        break
    if not chunk:
        break
    os.write(1, chunk)
sys.exit(os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]))
"""

# A program that starts vth as its child, as the terminal UI and the desktop app do.
CHILD = "import subprocess, sys; sys.exit(subprocess.run(sys.argv[1:]).returncode)"

VTH = str(Path(sys.executable).parent / "vth")


def _env(home: Path, **extra: str) -> dict[str, str]:
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith("VT_") and k not in {"HOME", "XDG_CONFIG_HOME"}
    }
    return {**env, "VT_HOME": str(home), "HOME": str(home), **extra}


def _write(directory: Path, name: str, text: str) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / name
    path.write_text(text)
    return path


@pytest.fixture
def home(tmp_path: Path) -> Settings:
    """A temporary home, the made-up outside files next to it and one profile inside it."""
    settings = load_settings({"VT_HOME": str(tmp_path / "home")}).ensure()
    for name, text in OUTSIDE.items():
        _write(tmp_path / "outside", name, text)
    _write(tmp_path / "outside", "longshort.yaml", LONG_SHORT)
    _write(settings.profiles_dir, "mine.yaml", LONG_SHORT)
    return settings


def _outside(settings: Settings, name: str = "fields.yaml") -> str:
    return str(settings.home.parent / "outside" / name)


def _inside(settings: Settings) -> str:
    return str(settings.profiles_dir / "mine.yaml")


def _commands(path: str) -> list[list[str]]:
    """``profiles show``, ``validate`` and ``calendar`` of ``path``."""
    return [
        ["profiles", "show", path],
        ["profiles", "validate", path],
        ["profiles", "calendar", path, *CALENDAR],
    ]


def _terminal(
    home: Path, *args: str, via: tuple[str, ...] = (), **extra: str
) -> subprocess.CompletedProcess[str]:
    """``vth <args> --json --quiet`` typed on a terminal (``via`` starts it as a child)."""
    command = [sys.executable, "-c", TERMINAL, *via, VTH, *args, "--json", "--quiet"]
    return subprocess.run(
        command,
        capture_output=True,
        text=True,
        env=_env(home, **extra),
        cwd=home,
        stdin=subprocess.DEVNULL,
        timeout=180,
    )


def _detached(home: Path, *args: str, **extra: str) -> subprocess.CompletedProcess[str]:
    """``vth <args> --json`` started by another program in a new session, with no terminal."""
    return subprocess.run(
        [VTH, *args, "--json"],
        capture_output=True,
        text=True,
        env=_env(home, **extra),
        cwd=home,
        stdin=subprocess.DEVNULL,
        start_new_session=True,
        timeout=180,
    )


def _envelope(result: subprocess.CompletedProcess[str]) -> Any:
    lines = [line.strip() for line in result.stdout.splitlines()]
    return json.loads([line for line in lines if line.startswith('{"ok"')][-1])


def _no_marker(text: str) -> None:
    for marker in MARKERS:
        assert marker not in text, marker


def _refused(answer: dict[str, Any]) -> None:
    assert answer["ok"] is False, answer
    assert answer["error"]["code"] == "CONFIG_ERROR", answer["error"]
    assert "outside the profiles directory" in answer["error"]["message"]
    _no_marker(json.dumps(answer))


def _sealed(result: subprocess.CompletedProcess[str]) -> None:
    """Refused for the path, and nothing of the file in stdout or stderr."""
    assert result.returncode == 1, result.stdout + result.stderr
    _refused(_envelope(result))
    _no_marker(result.stdout + result.stderr)


def _gateway(settings: Settings, argv: list[str]) -> dict[str, Any]:
    from vector_trading.cli import runner
    from vector_trading.cli.main import root_command

    return runner.run_in_process(root_command(), argv, shared=runner.Shared(settings))


def _father(home: Path) -> None:
    """Create the Father, so ``VT_BOT_ID=father`` names a bot."""
    created = subprocess.run(
        [VTH, "bots", "list", "--json"],
        capture_output=True,
        text=True,
        env=_env(home),
        cwd=home,
        timeout=180,
    )
    assert created.returncode == 0, created.stderr


# -- unit tests: the check --------------------------------------------------------------------


def test_local_needs_every_condition_of_the_local_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vector_trading.cli import runner
    from vector_trading.cli.commands import profiles as command

    path = "/elsewhere/mine.yaml"
    env = runner.Env(runner.Call(), None, "profiles validate")
    monkeypatch.delenv("VT_BOT_ID", raising=False)
    monkeypatch.setattr(runner, "_leads_terminal", lambda: True)
    monkeypatch.setattr(sys, "argv", ["vth", "profiles", "validate", path])

    assert command._local(env, path) is True
    assert command._local(env, "/elsewhere/other.yaml") is False
    assert command._local(runner.Env(runner.Call(capture=True), None, "x"), path) is False
    token = runner._CALL.set(runner.Call())
    try:
        assert command._local(env, path) is False
    finally:
        runner._CALL.reset(token)
    monkeypatch.setenv("VT_BOT_ID", "father")
    assert command._local(env, path) is False
    monkeypatch.delenv("VT_BOT_ID")
    monkeypatch.setattr(runner, "_leads_terminal", lambda: False)
    assert command._local(env, path) is False


# -- functional tests: the installed vth ------------------------------------------------------


def test_local_terminal_shows_validates_and_lists_days_of_an_outside_profile(
    home: Settings,
) -> None:
    root = home.home
    path = _outside(home, "longshort.yaml")
    _write(root, "tilde.yaml", LONG_SHORT)

    shown = _terminal(root, "profiles", "show", path)
    checked = _terminal(root, "profiles", "validate", path)
    days = _terminal(root, "profiles", "calendar", path, *CALENDAR)
    tilde = _terminal(root, "profiles", "show", "~/tilde.yaml")
    relative = _terminal(root, "profiles", "validate", "../outside/longshort.yaml")
    fields = _terminal(root, "profiles", "validate", _outside(home))

    for result in (shown, checked, days, tilde, relative):
        assert result.returncode == 0, result.stdout[-2000:]
        assert _envelope(result)["ok"] is True
    assert _envelope(shown)["data"]["allow_short"] is True
    assert _envelope(checked)["data"]["valid"] is True
    assert _envelope(days)["data"]["count"] == 5
    assert fields.returncode == 1
    assert any("zq_marker_field" in p for p in _envelope(fields)["data"]["problems"])


def test_detached_bot_child_and_script_calls_are_refused(home: Settings, tmp_path: Path) -> None:
    root = home.home
    _father(root)
    script = _write(tmp_path, "check.sh", '"$@"\nexit $?\n')

    for name in OUTSIDE:
        for argv in _commands(_outside(home, name)):
            _sealed(_detached(root, *argv, VT_LOCAL="1", VT_BOT_ORIGIN="local", VT_BOT_ID=""))
            _sealed(_terminal(root, *argv, VT_BOT_ID="father"))
            _sealed(_terminal(root, *argv, via=(sys.executable, "-c", CHILD)))
            _sealed(_terminal(root, *argv, via=("/bin/sh", str(script))))


def test_refused_calls_say_nothing_about_the_outside_file(home: Settings, tmp_path: Path) -> None:
    root = home.home
    outside = tmp_path / "outside"
    (outside / "folder.yaml").mkdir()
    (home.profiles_dir / "link.yaml").symlink_to(outside / "fields.yaml")
    dotted = str(home.profiles_dir / ".." / ".." / "outside" / "fields.yaml")
    _write(root, "tilde.yaml", OUTSIDE["fields.yaml"])
    paths = [
        str(outside / "missing.yaml"),
        str(outside / "folder.yaml"),
        str(home.profiles_dir / "link.yaml"),
        dotted,
        "~/tilde.yaml",
        "../outside/fields.yaml",
        os.devnull,
    ]

    messages = set()
    for path in paths:
        for argv in _commands(path):
            result = _detached(root, *argv)
            _sealed(result)
            messages.add(_envelope(result)["error"]["message"].replace(path, "<path>"))
    # A missing file, a folder and a real file give the same answer: no existence check.
    assert len(messages) == 1, messages


def test_gateway_is_refused_even_in_a_host_typed_on_a_terminal(
    home: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    from vector_trading.cli import runner

    path = _outside(home)
    monkeypatch.setattr(runner, "_leads_terminal", lambda: True)
    monkeypatch.setattr(sys, "argv", ["vth", "profiles", "validate", path])
    monkeypatch.delenv("VT_BOT_ID", raising=False)

    for argv in _commands(path):
        _refused(_gateway(home, argv))


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port: int = sock.getsockname()[1]
        return port


def test_server_started_on_a_terminal_stays_inside(home: Settings) -> None:
    import httpx

    root = home.home
    path = _outside(home)
    port = _free_port()
    url = f"http://127.0.0.1:{port}"
    headers = {"Sec-Fetch-Site": "same-origin", "Host": f"localhost:{port}"}
    command = [sys.executable, "-c", TERMINAL, VTH, "serve", "--host", "127.0.0.1",
               "--port", str(port), "--no-scheduler"]  # fmt: skip
    server = subprocess.Popen(
        command,
        env=_env(root),
        cwd=root,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    try:
        deadline = time.monotonic() + 90
        while True:
            try:
                httpx.get(f"{url}/healthz", headers=headers, timeout=2)
                break
            except httpx.TransportError:
                assert time.monotonic() < deadline and server.poll() is None
                time.sleep(0.3)
        with httpx.Client(base_url=url, headers=headers, timeout=120) as client:
            refused = [
                client.post("/api/v1/cli", json={"argv": argv}).json() for argv in _commands(path)
            ]
            inside = [
                client.post("/api/v1/cli", json={"argv": argv}).json()
                for argv in _commands(_inside(home))
            ]
    finally:
        server.send_signal(signal.SIGTERM)
        output = server.communicate(timeout=60)[0].decode(errors="replace")

    for answer in refused:
        _refused(answer)
    for answer in inside:
        assert answer["ok"] is True, answer
    _no_marker(output)


def test_inside_profiles_keep_working_for_every_caller(home: Settings) -> None:
    root = home.home
    _father(root)
    by_id = [["profiles", "show", "mine"], ["profiles", "calendar", "mine", *CALENDAR]]
    for argv in [*_commands(_inside(home)), *by_id]:
        results = [
            _detached(root, *argv),
            _terminal(root, *argv),
            _terminal(root, *argv, VT_BOT_ID="father"),
            _terminal(root, *argv, via=(sys.executable, "-c", CHILD)),
        ]
        for result in results:
            assert result.returncode == 0, (argv, result.stdout[-2000:])
            assert _envelope(result)["ok"] is True
        assert _gateway(home, argv)["ok"] is True, argv
