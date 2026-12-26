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
from vector_trading.services.bots._lock import FileLock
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


# -- a scheduled turn trades (FINAL-54) and reads what became of it (FINAL-58) -----------------------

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

SUBMIT = ["connectors", "submit", ACCOUNT, "--order", "-", "--live", "--json"]

#: Python loads this module at the start of every ``vth`` process of the test: below ``httpx``, the
#: venue's mock answers in place of the network, and each request is one line of a shared file. An
#: order that one process sent is filled for the next one.
STAND_IN_VENUE = """
import os
import time
from urllib.parse import parse_qsl

import httpx


async def answer(self, request):
    from vector_trading.connectors.venues.binance.testing import BinanceMock

    with open(@WIRE@, "a", encoding="utf-8") as wire:
        wire.write(f"{request.method} {request.url.host} {request.url.path}\\n")
    if not hasattr(httpx, "stand_in"):
        httpx.stand_in = BinanceMock()
        balances = [{"asset": "USDT", "free": "100000.0", "locked": "0.0"}]
        httpx.stand_in.account_body = {**httpx.stand_in.account_body, "balances": balances}
        for query in open(@ORDERS@, encoding="utf-8") if os.path.exists(@ORDERS@) else ():
            order = dict(parse_qsl(query.strip()))
            httpx.stand_in._post_order(order)
            httpx.stand_in.fill_one([order["newClientOrderId"]])
            balances.append({"asset": "BTC", "free": order["quantity"], "locked": "0.0"})
    httpx.stand_in.server_ms = int(time.time() * 1000)
    answered = httpx.stand_in.handler(request)
    if request.method == "POST" and answered.status_code == 200:
        with open(@ORDERS@, "a", encoding="utf-8") as orders:
            orders.write(request.url.query.decode() + "\\n")
    return answered


httpx.AsyncHTTPTransport.handle_async_request = answer
"""

#: A harness whose turn runs the ``vth`` lines ``@CALLS@`` and says nothing about them, with the order
#: on their standard input. ``-IS`` keeps the stand-in venue out of it: vth waits 2 s for ``--version``, and importing ``httpx`` takes part of that.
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
        [sys.executable, "-m", "vector_trading.cli.main", *words],
        env=env, input=json.dumps(@ORDER@), capture_output=True, text=True, check=False,
    )
    for words in @CALLS@
]
with open(@RECORD@, "w", encoding="utf-8") as record:
    json.dump([[call.returncode, call.stdout] for call in calls], record)
print(json.dumps({"type": "system", "subtype": "init", "session_id": "conv-trade"}), flush=True)
print(json.dumps({"type": "result", "subtype": "success", "is_error": False,
    "result": "done", "session_id": "conv-trade"}), flush=True)
"""


class _Desk:
    """One home with a demo account, a trading bot with one schedule, and the wire."""

    def __init__(self, folder: Path, bot: str, calls: list[list[str]]) -> None:
        self.home, self.bot = folder / "home", bot
        self.wire, self.record = folder / "wire.txt", folder / "calls.json"
        site = folder / "site"
        site.mkdir()
        wire = json.dumps(str(self.wire))
        orders = json.dumps(str(folder / "orders.txt"))
        stand_in = STAND_IN_VENUE.replace("@WIRE@", wire).replace("@ORDERS@", orders)
        (site / "sitecustomize.py").write_text(stand_in)
        self.paths = os.pathsep.join([str(site), str(REPO_ROOT)])
        script = TRADING_CLAUDE
        for name, value in {
            "PYTHON": sys.executable, "PATHS": repr(self.paths), "ORDER": repr(ORDER),
            "CALLS": repr(calls), "RECORD": repr(str(self.record)),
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

    def outputs(self) -> list[tuple[int, str]]:
        """The exit code and the standard output of each line of the turn."""
        return [(code, out) for code, out in json.loads(self.record.read_text())]

    def calls(self) -> list[dict[str, Any]]:
        return [json.loads(out) for _, out in self.outputs()]


@pytest.mark.parametrize("bot", ["trader", "father"])
def test_a_scheduled_turn_sends_one_order_on_a_demo_account_with_nobody_asked(
    tmp_path: Path, bot: str
) -> None:
    desk = _Desk(tmp_path, bot, [SUBMIT])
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
    desk = _Desk(tmp_path, bot, [SUBMIT] * 3)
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


#: What an agent does that knows only the instructions: ask for help, send, and read.
PLAIN_WORDS = [
    *([*path.split(), "--help"] for path in ("connectors submit", "connectors cancel", "exec run")),
    SUBMIT,
    *(["connectors", name, ACCOUNT, "--json"] for name in ("orders", "fills", "account", "log")),
]


@pytest.mark.parametrize("bot", ["trader", "father"])
def test_a_scheduled_turn_asks_for_help_sends_one_order_and_reads_its_fill(
    tmp_path: Path, bot: str
) -> None:
    desk = _Desk(tmp_path, bot, PLAIN_WORDS)
    run = desk.turn()
    asked, told = desk.outputs()[:3], [json.loads(out) for _, out in desk.outputs()[3:]]
    assert [code for code, _ in desk.outputs()] == [0] * len(PLAIN_WORDS), desk.outputs()
    assert all("Usage:" in out and "--json" in out for _, out in asked)
    assert "--order" in asked[0][1]
    sent, orders, fills, account, log = (envelope["data"] for envelope in told)
    assert sent["ack"]["status"] == "NEW"
    assert orders["open_orders"] == []
    assert [row["client_order_id"] for row in orders["history"]] == ["turn-1"]
    assert [(fill["client_order_id"], fill["qty"]) for fill in fills["fills"]] == [
        ("turn-1", "0.001")
    ]
    assert account["key"] == ACCOUNT
    assert "turn-1" in [item.get("client_order_id") for item in log["items"]]

    assert desk.sent() == ["POST demo-api.binance.com /api/v3/order"]
    hosts = {line.split()[1] for line in desk.wire.read_text().splitlines()}
    assert hosts == {"demo-api.binance.com"}
    assert (run["status"], run["error"]) == ("ok", None)
    assert desk.vth("alerts", "list")["data"]["items"] == []

    # The turn was told that it may, in the file its harness reads.
    told_so = (desk.home / "bots" / bot / "CLAUDE.md").read_text(encoding="utf-8")
    assert "vth connectors submit <connector>:<account>" in told_so
    assert ACCOUNT not in told_so


@pytest.mark.parametrize("bot", ["trader", "father"])
def test_the_same_turn_on_a_live_account_reads_nothing_and_raises_one_alert(
    tmp_path: Path, bot: str
) -> None:
    desk = _Desk(tmp_path, bot, PLAIN_WORDS)
    desk.make_live()
    run = desk.turn()
    codes = [code for code, _ in desk.outputs()]
    assert codes[:4] == [0, 0, 0, 1], desk.outputs()
    if bot != "father":  # the chief of staff keeps its answer: it could read this account before
        refusals = [json.loads(out)["error"]["code"] for _, out in desk.outputs()[3:]]
        assert refusals == ["BOT_FORBIDDEN"] * 5
    assert not desk.wire.exists()
    assert (run["status"], run["error"]["code"]) == ("failed", "SCHEDULE_ORDER_REFUSED")
    (alert,) = desk.vth("alerts", "list")["data"]["items"]
    assert (alert["kind"], alert["ref"], alert["count"]) == ("run_failed", run["run_id"], 1)
    told_so = (desk.home / "bots" / bot / "CLAUDE.md").read_text(encoding="utf-8")
    assert "vth connectors submit" not in told_so


# -- a scheduled turn that waits for the bots lock (FINAL-59) ------------------------------------------

#: Asked for its version, the last thing before the turn needs the lock, the harness names the ``vth``
#: that asks and waits until another process holds the lock. Only the first ``vth`` waits.
SLOW_VERSION = """if "--version" in sys.argv and not os.path.exists(@ASKED@):
    import time

    with open(@ASKED@ + ".new", "w", encoding="utf-8") as asked:
        asked.write(str(os.getppid()))
    os.rename(@ASKED@ + ".new", @ASKED@)
    for _ in range(150):
        if os.path.exists(@HELD@):
            break
        time.sleep(0.01)
if "--version" in sys.argv:
"""

#: Holds the bots lock from that moment until the ``vth`` that asked is gone, so longer than the lock's
#: own limit: that ``vth`` gave up.
HOLDER = """
import os, pathlib, sys, time
from vector_trading.services.bots._lock import bots_lock

root, asked, held = map(pathlib.Path, sys.argv[1:])
end = time.monotonic() + 100
print("ready", flush=True)
while not asked.exists() and time.monotonic() < end:
    time.sleep(0.005)
with bots_lock(root):
    since = time.monotonic()
    held.touch()
    while time.monotonic() < end:
        try:
            os.kill(int(asked.read_text()), 0)
        except ProcessLookupError:
            break
        time.sleep(0.02)
print(time.monotonic() - since)
"""


@pytest.mark.skipif(sys.platform == "win32", reason="the holder asks for a process by its number")
def test_a_due_turn_that_the_lock_kept_waiting_starts_afterwards_and_sends_its_order_once(
    tmp_path: Path,
) -> None:
    desk = _Desk(tmp_path, "trader", [SUBMIT])
    asked, held, program = (tmp_path / name for name in ("asked", "held", "claude.py"))
    slow = SLOW_VERSION.replace("@ASKED@", repr(str(asked))).replace("@HELD@", repr(str(held)))
    script = program.read_text(encoding="utf-8")
    assert script.count('if "--version" in sys.argv:\n') == 1
    program.write_text(script.replace('if "--version" in sys.argv:\n', slow), encoding="utf-8")
    due_at = desk.vth("bots", "schedules", "show", "trader", "trade")["data"]["next_run_at"]

    with subprocess.Popen(
        [sys.executable, "-c", HOLDER, str(desk.home / "bots"), str(asked), str(held)],
        cwd=str(REPO_ROOT), stdout=subprocess.PIPE, text=True,
    ) as holder:  # fmt: skip
        assert holder.stdout is not None
        assert holder.stdout.readline() == "ready\n"
        report = desk.vth("bots", "schedules", "run-due", "--now", due_at)["data"]
        assert float(holder.stdout.readline()) >= 5.0

    (run,) = report["started"]
    assert (run["trigger"], run["status"], run["error"]) == ("schedule", "ok", None)
    assert desk.sent() == ["POST demo-api.binance.com /api/v3/order"]
    items = desk.vth("connectors", "log", ACCOUNT)["data"]["items"]
    (sent,) = [item for item in items if item["kind"] == "sent"]
    assert (sent["schedule"], sent["run"]) == ("trade", run["run_id"])
    runs = desk.vth("bots", "schedules", "runs", "trader", "trade")["data"]["items"]
    assert [item["run_id"] for item in runs] == [run["run_id"]]
    assert desk.vth("alerts", "list")["data"]["items"] == []

    # Two starts: the first one left no session, the second one had the turn (FINAL-60).
    sessions = desk.vth("chat", "sessions", "list")["data"]["items"]
    assert [item["message_count"] for item in sessions] == [2]
    # Nothing is left to do for the same fire time.
    assert desk.vth("bots", "schedules", "run-due", "--now", due_at)["data"]["started"] == []


# -- a due time that meets a busy lock is not lost (FINAL-60) ------------------------------------------

#: One scheduler that lives over two ticks, as in ``vth serve``. It says when the running line of the
#: first tick is written and goes on when it is told to: the lock is held from there on.
TWO_TICKS = """
import json, sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

from vector_trading.services.bots.schedule_runner import Runner
from vector_trading.services.bots.scheduler import Scheduler


def say(what):
    print(json.dumps(what), flush=True)


class Told(Runner):
    told = False

    def start(self, request, claim):
        started = super().start(request, claim)
        if not self.told:
            self.told = True
            say("running")
            sys.stdin.readline()
        return started


home, now = Path(sys.argv[1]), datetime.fromisoformat(sys.argv[2])
scheduler = Scheduler(home, lambda: now, Told(home, lambda: now), host="daemon")
assert scheduler.try_acquire()
for _ in range(3):
    try:
        report = scheduler.tick()
        scheduler.wait_idle()
        say([len(report.started), len(report.skipped), report.waiting])
    except Exception as exc:  # as the loop of the scheduler does
        say(type(exc).__name__)
    sys.stdin.readline()
    now += timedelta(seconds=30)
scheduler.shutdown()
"""


def test_a_lock_held_over_one_tick_delays_the_due_turn_and_its_one_order(tmp_path: Path) -> None:
    desk = _Desk(tmp_path, "trader", [SUBMIT])
    due_at = desk.vth("bots", "schedules", "show", "trader", "trade")["data"]["next_run_at"]
    env = {key: value for key, value in os.environ.items() if not key.startswith("VT_")}
    env.update(VT_HOME=str(desk.home), PYTHONPATH=desk.paths)
    lock = FileLock(desk.home / "bots" / ".lock")
    with subprocess.Popen(
        [sys.executable, "-c", TWO_TICKS, str(desk.home), due_at],
        cwd=str(REPO_ROOT), env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
    ) as scheduler:  # fmt: skip
        assert scheduler.stdin is not None and scheduler.stdout is not None

        def go_on() -> Any:
            assert scheduler.stdin is not None and scheduler.stdout is not None
            scheduler.stdin.write("\n")
            scheduler.stdin.flush()
            return json.loads(scheduler.stdout.readline())

        assert json.loads(scheduler.stdout.readline()) == "running"
        assert lock.try_acquire()
        try:
            first = go_on()
        finally:
            lock.release()
        assert not desk.wire.exists(), "nothing was sent while the lock was held"
        ticks = [first, go_on(), go_on()]
        scheduler.stdin.close()

    assert desk.sent() == ["POST demo-api.binance.com /api/v3/order"]
    assert ticks == [[0, 0, 1], [1, 0, 0], [0, 0, 0]]
    runs = desk.vth("bots", "schedules", "runs", "trader", "trade")["data"]["items"]
    ends = [(run["due_at"], run["status"], (run["error"] or {}).get("code")) for run in runs]
    assert ends == [(due_at, "ok", None), (due_at, "failed", "BOT_BUSY")]
    items = desk.vth("connectors", "log", ACCOUNT)["data"]["items"]
    assert [item["run"] for item in items if item["kind"] == "sent"] == [runs[0]["run_id"]]
    assert desk.vth("alerts", "list")["data"]["items"] == []
    sessions = desk.vth("chat", "sessions", "list")["data"]["items"]
    assert [item["message_count"] for item in sessions] == [2]
