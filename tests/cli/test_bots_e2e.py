"""End-to-end test of the backend bot chain: a chat with a bot runs ``pbt`` (Spec 31 section 13.1).

Every step is a real ``pbt`` subprocess. The person configures the fake ``claude`` harness and
creates the bot, ``pbt chat send --bot analyst`` starts the harness in the bot directory, and the
harness itself calls ``pbt`` three times during its turn: one command on its own memory (allowed)
and two commands that are not its own (refused by the bot scope).
"""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
import time
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from tests.cli.test_harness_program_caller import seed_harness
from vector_trading.connectors.credentials import FileStore
from vector_trading.connectors.models import Environment
from vector_trading.services.bots.instructions import MARKER

REPO_ROOT = Path(__file__).resolve().parents[2]

FAKE_CLAUDE = '''#!@PYTHON@
"""Fake ``claude`` harness: it calls ``pbt`` during the turn and records what it saw."""

import json
import os
import pathlib
import subprocess
import sys

REPO_ROOT = @REPO_ROOT@
RECORD = @RECORD@

args = sys.argv[1:]
if "--version" in args:
    print("9.9.9 (fake claude)")
    raise SystemExit(0)

prompt = ""
if "-p" in args:
    index = args.index("-p")
    if index + 1 < len(args):
        prompt = args[index + 1]

cwd = pathlib.Path(os.getcwd())
env = dict(os.environ)
env["PYTHONPATH"] = os.pathsep.join([REPO_ROOT, env.get("PYTHONPATH", "")]).rstrip(os.pathsep)


def pbt(*argv):
    """Run one ``pbt`` command with the environment of the harness."""
    result = subprocess.run(
        [sys.executable, "-m", "vector_trading.cli.main", *argv],
        cwd=str(cwd),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    return {
        "argv": list(argv),
        "returncode": result.returncode,
        "stdout": result.stdout,
        "stderr": result.stderr,
    }


calls = [
    pbt("bots", "memory", "append", "analyst", "--", "note"),
    pbt("bots", "show", "father", "--json"),
    pbt("runs", "delete", "r_x", "--json"),
]

claude_md = cwd / "CLAUDE.md"
record = {
    "argv": list(sys.argv),
    "prompt": prompt,
    "cwd": str(cwd.resolve()),
    "env": {
        name: os.environ.get(name)
        for name in ("VT_HOME", "VT_BOT_ID", "VT_BOT_DIR", "VT_BOT_ORIGIN")
    },
    "claude_md": claude_md.read_text(encoding="utf-8") if claude_md.is_file() else None,
    "calls": calls,
}
pathlib.Path(RECORD).write_text(json.dumps(record), encoding="utf-8")

print(json.dumps({"type": "system", "subtype": "init", "session_id": "conv-e2e"}), flush=True)
print(json.dumps({"type": "stream_event", "event": {"type": "content_block_delta",
    "delta": {"type": "text_delta", "text": prompt}}}), flush=True)
print(json.dumps({"type": "result", "subtype": "success", "is_error": False,
    "result": prompt, "session_id": "conv-e2e"}), flush=True)
'''


def _write_fake_claude(directory: Path, record_file: Path) -> Path:
    """Write the fake ``claude`` executable and return its path."""
    script = directory / "fake_claude.py"
    code = (
        FAKE_CLAUDE.replace("@PYTHON@", sys.executable)
        .replace("@REPO_ROOT@", json.dumps(str(REPO_ROOT)))
        .replace("@RECORD@", json.dumps(str(record_file)))
    )
    script.write_text(code, encoding="utf-8")
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return script


def _pbt(home: Path, *args: str) -> subprocess.CompletedProcess[str]:
    """Run one ``pbt`` command as the user (no bot scope) on ``home``."""
    env = dict(os.environ)
    env["PYTHONPATH"] = str(REPO_ROOT)
    env["VT_HOME"] = str(home)
    env.pop("VT_BOT_ID", None)
    env.pop("VT_BOT_ORIGIN", None)
    return subprocess.run(
        [sys.executable, "-m", "vector_trading.cli.main", *args],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def _envelope(result: subprocess.CompletedProcess[str]) -> dict[str, Any]:
    """Read the JSON envelope of a ``pbt`` command."""
    lines = [line for line in result.stdout.splitlines() if line.strip()]
    assert lines, f"pbt printed nothing: {result.stderr}"
    envelope: dict[str, Any] = json.loads(lines[-1])
    return envelope


def test_chat_with_a_bot_runs_pbt_under_the_bot_scope(tmp_path: Path) -> None:
    """The turn of a bot runs ``pbt`` in its own directory: its memory yes, the rest no."""
    home = tmp_path / "home"
    home.mkdir()
    record_file = tmp_path / "claude_record.json"
    fake_claude = _write_fake_claude(tmp_path, record_file)

    # 1. The person configures the fake harness and creates the bot.
    seed_harness(home, "claude", fake_claude)
    set_harness = _pbt(home, "chat", "harnesses", "--json")
    assert set_harness.returncode == 0, set_harness.stderr
    items = _envelope(set_harness)["data"]["items"]
    assert next(h for h in items if h["name"] == "claude")["status"] == "ready"

    create = _pbt(
        home,
        "bots",
        "create",
        "analyst",
        "--name",
        "Analyst",
        "--harness",
        "claude",
        "--json",
    )
    assert create.returncode == 0, create.stderr
    assert _envelope(create)["data"]["id"] == "analyst"

    # 2. The chat starts the harness in the bot directory with the bot environment.
    send = _pbt(home, "chat", "send", "--json", "--new", "--bot", "analyst", "--", "new", "hi")
    assert send.returncode == 0, send.stderr
    envelope = _envelope(send)
    assert envelope["ok"] is True
    assert envelope["data"]["session"]["bot_id"] == "analyst"
    assert envelope["data"]["message"]["content"] == "hi"

    record: dict[str, Any] = json.loads(record_file.read_text(encoding="utf-8"))
    bot_dir = home / "bots" / "analyst"

    # 3. The harness ran in the bot directory with the bot environment and the instructions.
    assert record["cwd"] == str(bot_dir.resolve())
    assert record["prompt"] == "hi"
    assert record["env"] == {
        "VT_HOME": str(home.resolve()),
        "VT_BOT_ID": "analyst",
        "VT_BOT_DIR": str(bot_dir.resolve()),
        "VT_BOT_ORIGIN": "local",
    }
    assert record["claude_md"] is not None
    assert record["claude_md"].startswith(MARKER)

    # 4. The note on its own memory went through; the two other commands were refused.
    append, show_father, delete_run = record["calls"]
    assert append["argv"] == ["bots", "memory", "append", "analyst", "--", "note"]
    assert append["returncode"] == 0, append["stderr"]
    memory = (bot_dir / "MEMORY.md").read_text(encoding="utf-8")
    assert "note" in memory

    for call, reason in ((show_father, "bound"), (delete_run, "command")):
        assert call["returncode"] == 1
        error = json.loads(call["stdout"])["error"]
        assert error["code"] == "BOT_FORBIDDEN"
        assert error["details"]["reason"] == reason
        assert error["details"]["bot"] == "analyst"

    # 5. The audit log holds the commands and the refusals, and no chat text.
    audit_text = (home / "bots" / "audit.log").read_text(encoding="utf-8")
    assert "hi" not in audit_text
    entries = [json.loads(line) for line in audit_text.splitlines() if line.strip()]
    kinds = {entry["kind"] for entry in entries}
    assert "command" in kinds
    assert "refused" in kinds
    refused = {entry["command"]: entry["code"] for entry in entries if entry["kind"] == "refused"}
    assert refused == {"bots show": "BOT_FORBIDDEN", "runs delete": "BOT_FORBIDDEN"}


# -- a scheduled turn trades (FINAL-54) -------------------------------------------------------------

ACCOUNT = "binance-demo:main"
ORDER = {
    "client_order_id": "turn-1",
    "symbol": "BTCUSDT",
    "side": "BUY",
    "type": "LIMIT",
    "qty": "0.001",
    "limit_price": "50000",
    "tif": "GTC",
}

#: Python loads this module at the start of every ``vth`` process of the test: below ``httpx``, the
#: venue's mock answers in place of the network, and each request is one line of a shared file.
STAND_IN_VENUE = """
import time

import httpx


async def answer(self, request):
    from vector_trading.connectors.venues.binance.testing import BinanceMock

    with open(@WIRE@, "a", encoding="utf-8") as wire:
        wire.write(f"{request.method} {request.url.host} {request.url.path}\\n")
    if not hasattr(httpx, "stand_in"):
        httpx.stand_in = BinanceMock()
        balances = [{"asset": "USDT", "free": "100000.0", "locked": "0.0"}]
        httpx.stand_in.account_body = {**httpx.stand_in.account_body, "balances": balances}
    httpx.stand_in.server_ms = int(time.time() * 1000)
    return httpx.stand_in.handler(request)


httpx.AsyncHTTPTransport.handle_async_request = answer
"""

#: A harness whose turn sends the order ``@TIMES@`` times and says nothing about it. ``-IS`` keeps the
#: stand-in venue out of it: vth waits 2 s for ``--version``, and importing ``httpx`` takes part of that.
TRADING_CLAUDE = """#!@PYTHON@ -IS
import json
import os
import subprocess
import sys

if "--version" in sys.argv:
    print("9.9.9 (fake claude)")
    raise SystemExit(0)

env = {**os.environ, "PYTHONPATH": @PATHS@}
calls = [
    subprocess.run(
        [sys.executable, "-m", "vector_trading.cli.main", *"connectors submit".split(), @ACCOUNT@,
         "--order", "-", "--live", "--json"],
        env=env, input=json.dumps(@ORDER@), capture_output=True, text=True, check=False,
    ).stdout
    for _ in range(@TIMES@)
]
with open(@RECORD@, "w", encoding="utf-8") as record:
    json.dump([json.loads(call) for call in calls], record)
print(json.dumps({"type": "system", "subtype": "init", "session_id": "conv-trade"}), flush=True)
print(json.dumps({"type": "result", "subtype": "success", "is_error": False,
    "result": "done", "session_id": "conv-trade"}), flush=True)
"""


class _Desk:
    """One home with a demo account, a trading bot with one schedule, and the wire."""

    def __init__(self, folder: Path, bot: str, times: int) -> None:
        self.home, self.bot = folder / "home", bot
        self.wire, self.record = folder / "wire.txt", folder / "calls.json"
        site = folder / "site"
        site.mkdir()
        wire = json.dumps(str(self.wire))
        (site / "sitecustomize.py").write_text(STAND_IN_VENUE.replace("@WIRE@", wire))
        self.paths = os.pathsep.join([str(site), str(REPO_ROOT)])
        script = TRADING_CLAUDE
        for name, value in {
            "PYTHON": sys.executable, "PATHS": repr(self.paths), "ACCOUNT": repr(ACCOUNT),
            "ORDER": repr(ORDER), "TIMES": str(times), "RECORD": repr(str(self.record)),
        }.items():  # fmt: skip
            script = script.replace(f"@{name}@", value)
        program = folder / "claude.py"
        program.write_text(script, encoding="utf-8")
        program.chmod(0o755)
        self.home.mkdir()
        seed_harness(self.home, "claude", program)
        self._account()
        if bot != "father":
            self.vth("bots", "create", bot, "--name", bot.title(), "--harness", "claude")
        self.vth(
            "bots", "schedules", "add", bot, "trade", "--cron", "0 9 * * *", "--tz", "UTC",
            "--harness", "claude", "--prompt-file", self._prompt(),
        )  # fmt: skip

    def _prompt(self) -> str:
        files = self.home / "bots" / self.bot / "files"
        files.mkdir(parents=True, exist_ok=True)
        (files / "trade.md").write_text("Trade.")
        return "trade.md"

    def _account(self) -> None:
        import asyncio

        import httpx

        from vector_trading.connectors.service import ConnectorService
        from vector_trading.connectors.venues.binance.testing import BinanceMock, ContractCase

        async def add() -> None:
            async with ConnectorService(
                self.home, demo_only=True, demo_transport=httpx.MockTransport(answer)
            ) as service:
                service.add_account(
                    ACCOUNT, fields=ContractCase().credentials(),
                    max_order_value="1000", caps_currency="USDT",
                )  # fmt: skip
                await service.auth(ACCOUNT)

        def answer(request: httpx.Request) -> httpx.Response:
            mock.server_ms = int(time.time() * 1000)
            return mock.handler(request)

        mock = BinanceMock()
        asyncio.run(add())

    def make_live(self) -> None:
        """The stored account becomes a LIVE one: the same turn must send nothing."""
        store = FileStore(self.home / "connectors", env={})
        document = store.load(*ACCOUNT.split(":"))
        assert document is not None
        store.save(replace(document, environment=Environment.LIVE, live_enabled=True))

    def vth(self, *args: str, ok: bool | None = True) -> dict[str, Any]:
        """Run ``vth`` as the person, on this home, with the stand-in venue; ``ok=None``: it may
        fail."""
        env = {key: value for key, value in os.environ.items() if not key.startswith("VT_")}
        env.update(VT_HOME=str(self.home), PYTHONPATH=self.paths)
        result = subprocess.run(
            [sys.executable, "-m", "vector_trading.cli.main", *args, "--json"],
            cwd=str(REPO_ROOT),
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        found = _envelope(result)
        assert ok is None or found["ok"] is ok, result.stdout + result.stderr
        return found

    def turn(self) -> dict[str, Any]:
        """One run of the schedule: its final line, as ``bots schedules runs`` shows it."""
        self.vth("bots", "schedules", "run", self.bot, "trade", ok=None)
        runs = self.vth("bots", "schedules", "runs", self.bot, "trade")["data"]["items"]
        return dict(runs[0])

    def sent(self) -> list[str]:
        lines = self.wire.read_text().splitlines() if self.wire.exists() else []
        return [line for line in lines if not line.startswith("GET ")]

    def calls(self) -> list[dict[str, Any]]:
        found: list[dict[str, Any]] = json.loads(self.record.read_text())
        return found


@pytest.mark.parametrize("bot", ["trader", "father"])
def test_a_scheduled_turn_sends_one_order_on_a_demo_account_with_nobody_asked(
    tmp_path: Path, bot: str
) -> None:
    desk = _Desk(tmp_path, bot, times=1)
    run = desk.turn()
    (call,) = desk.calls()
    assert call["ok"] is True, call
    assert call["data"]["ack"]["status"] == "NEW"
    assert desk.sent() == ["POST demo-api.binance.com /api/v3/order"]
    assert (run["status"], run["error"]) == ("ok", None)

    items = desk.vth("connectors", "log", ACCOUNT)["data"]["items"]
    (sent,) = [item for item in items if item["kind"] == "sent"]
    assert (sent["actor"], sent["schedule"], sent["run"]) == (f"bot:{bot}", "trade", run["run_id"])
    assert desk.vth("alerts", "list")["data"]["items"] == []


@pytest.mark.parametrize("bot", ["trader", "father"])
def test_the_same_turn_on_a_live_account_sends_nothing_and_raises_one_alert(
    tmp_path: Path, bot: str
) -> None:
    desk = _Desk(tmp_path, bot, times=3)
    desk.make_live()
    run = desk.turn()
    assert [call["error"]["code"] for call in desk.calls()] == ["BOT_FORBIDDEN"] * 3
    assert not desk.wire.exists()
    assert (run["status"], run["error"]["code"]) == ("failed", "SCHEDULE_ORDER_REFUSED")
    (alert,) = desk.vth("alerts", "list")["data"]["items"]
    assert (alert["kind"], alert["ref"], alert["count"]) == ("run_failed", run["run_id"], 1)
    assert ACCOUNT not in json.dumps(alert)

    # The next run is another event: it raises its own alert.
    assert desk.turn()["run_id"] != run["run_id"]
    assert desk.vth("alerts", "list")["data"]["items"][0]["ref"] != run["run_id"]
