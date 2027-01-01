"""``vth export actions confirm ID`` as a person runs it: in a real pseudo-terminal, with the
``fake`` connector in a scratch home (Spec 38 section 7.4.3).

The command runs in a child process that has the pseudo-terminal as its controlling terminal
and pipes as stdin, stdout and stderr, so the tests see exactly what goes to the terminal device
(the screen and the prompt) and what goes to stdout and stderr (the result).
"""

from __future__ import annotations

import json
import os
import re
import select
import signal
import subprocess
import sys
import termios
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from followed_profile import follow_a_profile

from tests.cli.conftest import Out
from vector_trading.cli import runner
from vector_trading.cli.main import root_command
from vector_trading.server.app import create_app
from vector_trading.services.bots.errors import BotForbidden
from vector_trading.services.bots.scopes import BOT, FATHER_DENY, HEAD, check_father
from vector_trading.services.export.act import ActRefused, ActStore, act_db_path
from vector_trading.services.export_keys import KeyStore, export_dir
from vector_trading.services.remote import scopes
from vector_trading.services.remote.errors import CommandForbidden
from vector_trading.services.settings import load_settings

PATH = "export actions confirm"
CREDENTIALS = json.dumps({"api_key": "key-0123456789", "api_secret": "secret-0123456789"})
ORDER = {"symbol": "BTCUSDT", "qty": "0.01", "limit_price": "30000", "tif": "GTC"}
CODE = re.compile(rb"Code\s+([0-9A-F]{4}-[0-9A-F]{4})")
PROMPT = b"(anything else cancels): "
#: setsid, take the pseudo-terminal named in argv[1] as the controlling terminal, run vth.
LAUNCHER = (
    "import fcntl, os, sys, termios\n"
    "os.setsid()\n"
    "fd = os.open(sys.argv[1], os.O_RDWR)\n"
    "fcntl.ioctl(fd, termios.TIOCSCTTY, 0)\n"
    "os.close(fd)\n"
    "sys.argv = ['vth', *sys.argv[2:]]\n"
    "from vector_trading.cli.main import main\n"
    "main()\n"
)
#: The fake venue in the child, as EVT14_PLAN says: "slow" waits in flight before its book
#: holds the order, "slow-booked" after; "hostile" fails the dry run with terminal controls.
#: A "-held" suffix keeps the cancel poll from firing, so the work still runs after the first
#: interrupt; ``interrupted`` says the child has handled it.
#: Every request that reaches it is a line of ``venue.log``; ``in-flight`` marks the wait.
VENUE_PLAN = (
    "import asyncio, pathlib\n"
    "from vector_trading.connectors.errors import VenueUnavailable\n"
    "from vector_trading.connectors.fake import FakeConnector\n"
    "PLAN = os.environ['EVT14_PLAN']\n"
    "ROOT = pathlib.Path(os.environ['VT_HOME']) / 'connectors'\n"
    "HELD = PLAN.endswith('-held')\n"
    "interrupts = []\n"
    "real = FakeConnector.submit\n"
    "async def submit(self, order):\n"
    "    if PLAN.startswith('slow'):\n"
    "        with (ROOT / 'venue.log').open('a') as log:\n"
    "            log.write(f'submit {order.client_order_id}\\n')\n"
    "        ack = await real(self, order) if 'booked' in PLAN else None\n"
    "        (ROOT / 'in-flight').write_text('1')\n"
    "        if HELD:\n"
    "            while not interrupts:\n"
    "                await asyncio.sleep(0.01)\n"
    "            (ROOT / 'interrupted').write_text('1')\n"
    "        await asyncio.sleep(TIMEOUT)\n"
    "        return ack or await real(self, order)\n"
    "    return await real(self, order)\n"
    "async def constraints(self, symbol):\n"
    "    raise VenueUnavailable(HOSTILE)\n"
    "FakeConnector.submit = submit\n"
    "if PLAN == 'hostile':\n"
    "    FakeConnector.constraints = constraints\n"
    "if HELD:\n"
    "    from vector_trading.cli import runner\n"
    "    from vector_trading.cli.commands import connectors\n"
    "    connectors._CANCEL_POLL = TIMEOUT\n"
    "    cancel = runner.cancel_current\n"
    "    runner.cancel_current = lambda: (cancel(), interrupts.append(1))\n"
)
HOSTILE = "evil\x1b[2J\x1b[HCode  AAAA-BBBB\rspoof"
TIMEOUT = 60.0


@pytest.fixture(autouse=True)
def vt_home(home: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("VT_HOME", str(home))
    return home


def ok(out: Out) -> dict[str, Any]:
    assert out.code == 0, f"code {out.code}\nstdout: {out.stdout}\nstderr: {out.stderr}"
    envelope: dict[str, Any] = out.json()
    return envelope


@pytest.fixture
def granted(pbt: Callable[..., Out], home: Path) -> ActStore:
    """A SANDBOX account with caps, a key and a ``send`` grant on it."""
    ok(
        pbt(
            "connectors", "add", "fake", "--account", "main", "--env", "sandbox",
            "--fields-file", "-", "--json", input=CREDENTIALS,
        )
    )  # fmt: skip
    ok(
        pbt(
            "connectors", "enable", "fake:main", "--max-order-value", "5000",
            "--max-orders-per-day", "50", "--max-notional-per-day", "100000",
            "--caps-currency", "USDT", "--json",
        )
    )  # fmt: skip
    ok(pbt("connectors", "auth", "fake:main", "--json"))
    ok(pbt("export", "keys", "create", "agent", "--json"))
    ok(
        pbt(
            "export", "act", "grant", "agent", "fake:main", "--symbol", "BTCUSDT=0.05",
            "--max-order-value", "1000", "--max-orders-per-day", "5",
            "--max-notional-per-day", "3000", "--mode", "send", "--json",
        )
    )  # fmt: skip
    keys = KeyStore(export_dir(home) / "keys.sqlite3")
    return ActStore(act_db_path(home), keys, lambda: datetime.now(UTC))


def propose(store: ActStore, request_id: str = "req-0001") -> str:
    key_id = store.grants()[0].key_id
    return store.propose(key_id, "fake:main", "order", request_id, ORDER, "127.0.0.1").id


def child_env(home: Path) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("VT_")}
    env.update(VT_HOME=str(home), HOME=str(home), PYTHONUNBUFFERED="1")
    return env


@dataclass
class Run:
    code: int
    stdout: str
    stderr: str
    screen: str
    modes_before: list[Any]
    modes_after: list[Any]


def _read_until(master: int, seen: bytearray, marker: bytes, deadline: float) -> None:
    while marker not in seen:
        assert time.monotonic() < deadline, f"no {marker!r} on the terminal: {bytes(seen)!r}"
        ready, _, _ = select.select([master], [], [], 0.1)
        if ready:
            try:
                seen += os.read(master, 4096)
            except OSError:
                return


def run_in_pty(
    home: Path,
    *args: str,
    answer: Callable[[bytes], bytes | None] | None = None,
    stdin: bytes = b"",
    then: Callable[[subprocess.Popen[bytes]], None] | None = None,
    plan: str | None = None,
    then_tty: Callable[[subprocess.Popen[bytes], int], None] | None = None,
    output_on_tty: bool = False,
) -> Run:
    """Run ``vth ARGS`` with a pseudo-terminal as its controlling terminal; ``answer`` gets the
    screen up to the prompt and returns what to type, or ``then`` acts on the process there
    (``then_tty`` also gets the terminal's master side). ``plan`` sets the venue's ``VENUE_PLAN``;
    ``output_on_tty`` puts stdout and stderr on the terminal too."""
    master, slave = os.openpty()
    name = os.ttyname(slave)
    before = termios.tcgetattr(slave)
    env = child_env(home)
    launcher = LAUNCHER
    if plan is not None:
        env["EVT14_PLAN"] = plan
        venue = f"HOSTILE = {HOSTILE!r}\nTIMEOUT = {TIMEOUT!r}\n{VENUE_PLAN}"
        launcher = LAUNCHER.replace(
            "from vector_trading.cli.main", venue + "from vector_trading.cli.main"
        )
    out = slave if output_on_tty else subprocess.PIPE
    proc = subprocess.Popen(
        [sys.executable, "-c", launcher, name, *args, "--home", str(home)],
        stdin=subprocess.PIPE,
        stdout=out,
        stderr=out,
        env=env,
        cwd=str(home),
    )
    seen = bytearray()
    deadline = time.monotonic() + TIMEOUT
    try:
        assert proc.stdin is not None
        proc.stdin.write(stdin)
        proc.stdin.close()
        if answer is not None or then is not None or then_tty is not None:
            _read_until(master, seen, PROMPT, deadline)
        if answer is not None:
            typed = answer(bytes(seen))
            if typed is not None:
                os.write(master, typed)
        if then is not None:
            then(proc)
        if then_tty is not None:
            then_tty(proc, master)
        while proc.poll() is None:
            assert time.monotonic() < deadline, f"vth did not end: {bytes(seen)!r}"
            ready, _, _ = select.select([master], [], [], 0.1)
            if ready:
                try:
                    seen += os.read(master, 4096)
                except OSError:
                    break
        stdout = proc.stdout.read().decode() if proc.stdout else ""
        stderr = proc.stderr.read().decode() if proc.stderr else ""
        after = termios.tcgetattr(slave)
    finally:
        if proc.poll() is None:
            proc.kill()
        proc.wait(TIMEOUT)
        os.close(master)
        os.close(slave)
    return Run(proc.returncode, stdout, stderr, seen.decode("ascii", "replace"), before, after)


def type_code(screen: bytes) -> bytes:
    found = CODE.search(screen)
    assert found, screen
    return found.group(1) + b"\n"


def proposal_state(store: ActStore, proposal_id: str) -> str:
    found = store.get(proposal_id)
    assert found is not None
    return found.state


def venue_orders(home: Path) -> dict[str, Any]:
    path = home / "connectors" / "fake-main.fake.json"
    if not path.exists():
        return {}
    orders: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))["orders"]
    return orders


def code_forms(store: ActStore, proposal_id: str) -> list[str]:
    code = store.code(proposal_id)
    return [code, code.replace("-", ""), code.lower(), code.replace("-", "").lower()]


# -- a person at the terminal --------------------------------------------------------------------


def test_typing_the_code_sends_the_order_once_text(granted: ActStore, home: Path) -> None:
    pid = propose(granted)
    forms = code_forms(granted, pid)
    run = run_in_pty(home, *PATH.split(), pid, answer=type_code)
    assert run.code == 0, run
    assert run.stdout.startswith("SENT: the venue acknowledged it.")
    assert "BUY LIMIT 0.01 BTCUSDT @ 30000 GTC" in run.stdout
    assert "300 USDT (the most this order can pay)" in run.screen
    assert forms[0] in run.screen
    for form in forms:
        assert form not in run.stdout + run.stderr
    assert proposal_state(granted, pid) == "SENT"
    assert list(venue_orders(home)) == [f"mcp-{pid}"]
    again = run_in_pty(home, *PATH.split(), pid, "--json")
    assert again.code == 5
    assert json.loads(again.stdout)["error"]["code"] == "ACT_STATE"
    assert list(venue_orders(home)) == [f"mcp-{pid}"]


def test_typing_the_code_with_json_prints_one_document(granted: ActStore, home: Path) -> None:
    pid = propose(granted)
    forms = code_forms(granted, pid)
    run = run_in_pty(home, *PATH.split(), pid, "--json", answer=type_code)
    assert run.code == 0, run
    envelope = json.loads(run.stdout)
    assert envelope["schema"] == "vt.export.action.v1"
    data = envelope["data"]
    assert data["proposal"]["state"] == "SENT"
    assert data["ack"]["duplicate"] is False
    assert data["reconcile"] == []
    assert data["dry_run"]["would_submit"] is True
    for form in forms:
        assert form not in run.stdout + run.stderr


def test_the_dry_run_says_that_the_order_follows_no_execution_profile(
    granted: ActStore, home: Path
) -> None:
    """Spec 44 section 12: an order of an agent is a single order, whatever the account follows."""
    follow_a_profile(home, "fake:main")
    run = run_in_pty(home, *PATH.split(), propose(granted), "--json", answer=type_code)
    assert run.code == 0, run
    last = json.loads(run.stdout)["data"]["dry_run"]["checks"][-1]
    assert (last["name"], last["ok"]) == ("execution_profile", True)
    assert "fake:main follows local/try@" in last["detail"]
    assert "fake:main follows local/try@1.0.0" in " ".join(run.screen.split())


def test_a_wrong_or_empty_answer_sends_nothing(granted: ActStore, home: Path) -> None:
    pid = propose(granted)
    for typed in (b"0000-0000\n", b"\n", b"\x04"):
        run = run_in_pty(home, *PATH.split(), pid, "--json", answer=lambda _s, t=typed: t)
        assert run.code == 5, run
        assert json.loads(run.stdout)["error"]["code"] == "ACT_CODE_MISMATCH"
    assert proposal_state(granted, pid) == "PENDING"
    assert venue_orders(home) == {}


def test_a_code_on_stdin_is_never_read(granted: ActStore, home: Path) -> None:
    pid = propose(granted)
    code = granted.code(pid).encode() + b"\n"
    run = run_in_pty(home, *PATH.split(), pid, "--json", stdin=code, answer=lambda _s: b"\n")
    assert json.loads(run.stdout)["error"]["code"] == "ACT_CODE_MISMATCH"
    assert proposal_state(granted, pid) == "PENDING"
    assert venue_orders(home) == {}


@pytest.mark.parametrize("how", ["ctrl-c", "sigterm"])
def test_an_interrupt_at_the_prompt_begins_nothing(granted: ActStore, home: Path, how: str) -> None:
    pid = propose(granted)

    def interrupt(proc: subprocess.Popen[bytes]) -> None:
        if how == "sigterm":
            proc.send_signal(signal.SIGTERM)

    answer = (lambda _s: b"\x03") if how == "ctrl-c" else None
    run = run_in_pty(home, *PATH.split(), pid, "--json", answer=answer, then=interrupt)
    assert run.code == 4, run
    assert json.loads(run.stdout)["error"]["code"] == "CANCELLED"
    assert proposal_state(granted, pid) == "PENDING"
    assert [c.result for c in granted.proposal_calls(pid) if c.tool == PATH] == []
    assert venue_orders(home) == {}
    assert run.modes_after == run.modes_before
    done = run_in_pty(home, *PATH.split(), pid, answer=type_code)
    assert done.code == 0, done
    assert list(venue_orders(home)) == [f"mcp-{pid}"]


def test_at_the_key_s_call_limit_a_person_still_confirms_and_denies(
    granted: ActStore, home: Path, pbt: Callable[..., Out]
) -> None:
    pid = propose(granted)
    other = propose(granted, "req-0002")
    key_id = granted.grants()[0].key_id
    # The key's own rows: the terminal's grant row, two proposals and 17 reads.
    for _ in range(17):
        granted.record_call(key_id, "list_proposals", "ok", "127.0.0.1")
    with pytest.raises(ActRefused) as refused:
        propose(granted, "req-0003")
    assert refused.value.code == "ACT_RATE_LIMITED"
    run = run_in_pty(home, *PATH.split(), pid, answer=type_code)
    assert run.code == 0, run
    assert proposal_state(granted, pid) == "SENT"
    denied = ok(pbt("export", "actions", "deny", other, "--json"))
    assert denied["data"]["proposal"]["state"] == "DENIED"
    rows = granted.proposal_calls(pid) + granted.proposal_calls(other)
    assert {(row.tool, row.peer) for row in rows if row.tool != "propose_order"} == {
        ("export actions confirm", "terminal"),
        ("export actions deny", "terminal"),
    }


def test_without_a_terminal_it_needs_one(granted: ActStore, home: Path) -> None:
    pid = propose(granted)
    proc = subprocess.run(
        [sys.executable, "-c", "from vector_trading.cli.main import main; main()",
         *PATH.split(), pid, "--json", "--home", str(home)],
        input=granted.code(pid).encode() + b"\n",
        capture_output=True,
        env=child_env(home),
        start_new_session=True,
        timeout=TIMEOUT,
        check=False,
    )  # fmt: skip
    assert proc.returncode == 2, proc
    error = json.loads(proc.stdout)["error"]
    assert error["code"] == "ACT_NEEDS_TERMINAL"
    assert error["message"] == "confirm needs an interactive terminal on this computer"
    assert proposal_state(granted, pid) == "PENDING"
    assert venue_orders(home) == {}
    rows = [r for r in (home / "connectors").glob("*.orders.jsonl")]
    assert rows == []


def test_an_unknown_outcome_prints_the_reconcile_commands(granted: ActStore, home: Path) -> None:
    pid = propose(granted)
    journal = home / "connectors" / "fake-main.sends.jsonl"

    def damage_then_type(screen: bytes) -> bytes:
        journal.write_bytes(b'{"v":1,"client_order_id":"x"')
        return type_code(screen)

    run = run_in_pty(home, *PATH.split(), pid, answer=damage_then_type)
    assert run.code == 3, run
    lines = run.stdout.splitlines()
    assert lines[0] == (
        "UNKNOWN: the order may be at the venue. It is never sent again. Check it with:"
    )
    assert lines[1:3] == [
        "  vth connectors orders fake:main --open",
        "  vth connectors fills fake:main",
    ]
    assert "Nothing was sent" not in run.stdout
    assert proposal_state(granted, pid) == "UNKNOWN"


def venue_log(home: Path) -> list[str]:
    path = home / "connectors" / "venue.log"
    return path.read_text(encoding="utf-8").splitlines() if path.exists() else []


UNKNOWN_ON_TTY = (
    "UNKNOWN: the order may be at the venue. It is never sent again. Check it with:\r\n"
    "  vth connectors orders fake:main --open\r\n"
    "  vth connectors fills fake:main\r\n"
)


@pytest.mark.parametrize("booked", [False, True], ids=["in-flight", "booked"])
@pytest.mark.parametrize("how", ["ctrl-c", "sigterm", "ctrl-c-twice"])
def test_an_interrupt_during_the_send_shows_unknown_and_the_reconcile_commands(
    granted: ActStore, home: Path, how: str, booked: bool
) -> None:
    pid = propose(granted)
    flight = home / "connectors" / "in-flight"

    def interrupt(proc: subprocess.Popen[bytes], master: int) -> None:
        deadline = time.monotonic() + TIMEOUT
        while not flight.exists():
            assert time.monotonic() < deadline and proc.poll() is None, "the send never began"
            time.sleep(0.02)
        if how == "sigterm":
            proc.send_signal(signal.SIGTERM)
            return
        os.write(master, b"\x03")
        if how == "ctrl-c-twice":  # once the first is handled; the work is still running
            handled = home / "connectors" / "interrupted"
            while not handled.exists():
                assert time.monotonic() < deadline and proc.poll() is None, "no first Ctrl-C"
                time.sleep(0.01)
            os.write(master, b"\x03")

    plan = "slow-booked" if booked else "slow"
    if how == "ctrl-c-twice":
        plan += "-held"
    run = run_in_pty(home, *PATH.split(), pid, answer=type_code, then_tty=interrupt, plan=plan)
    assert run.code == 4, run
    assert UNKNOWN_ON_TTY in run.screen, run.screen
    assert run.stdout == ""
    assert proposal_state(granted, pid) == "UNKNOWN"
    assert venue_log(home) == [f"submit mcp-{pid}"]
    assert list(venue_orders(home)) == ([f"mcp-{pid}"] if booked else [])
    for form in code_forms(granted, pid):
        assert form not in run.stdout + run.stderr
    again = run_in_pty(home, *PATH.split(), pid, "--json", plan=plan)
    assert again.code == 5, again
    assert json.loads(again.stdout)["error"]["code"] == "ACT_STATE"
    assert venue_log(home) == [f"submit mcp-{pid}"]
    assert list(venue_orders(home)) == ([f"mcp-{pid}"] if booked else [])


def test_a_hostile_venue_error_reaches_the_terminal_escaped(granted: ActStore, home: Path) -> None:
    pid = propose(granted)
    run = run_in_pty(home, *PATH.split(), pid, plan="hostile", output_on_tty=True)
    assert run.code == 5, run
    assert "\x1b" not in run.screen
    assert "\rspoof" not in run.screen
    assert "Error [VENUE_UNAVAILABLE]: evil\\x1b[2J\\x1b[HCode  AAAA-BBBB\\x0dspoof" in run.screen
    assert proposal_state(granted, pid) == "PENDING"
    assert venue_orders(home) == {}
    as_json = run_in_pty(home, *PATH.split(), pid, "--json", plan="hostile")
    assert as_json.code == 5, as_json
    error = json.loads(as_json.stdout)["error"]
    assert error["code"] == "VENUE_UNAVAILABLE"
    assert error["message"] == "evil\\x1b[2J\\x1b[HCode  AAAA-BBBB\\x0dspoof"


# -- surfaces that must never confirm ----------------------------------------------------------


def test_confirm_is_registered_off_the_gateway() -> None:
    root_command()
    spec = runner.REGISTRY[PATH]
    assert (spec.schema, spec.gateway, spec.stream) == ("vt.export.action.v1", False, False)


@pytest.fixture
def client(home: Path) -> Iterator[TestClient]:
    settings = load_settings({"VT_HOME": str(home)})
    with TestClient(create_app(settings, web_dist=home / "none")) as c:
        yield c


def test_the_gateway_refuses_confirm(granted: ActStore, client: TestClient) -> None:
    pid = propose(granted)
    out = client.post("/api/v1/cli", json={"argv": [*PATH.split(), pid]}).json()
    assert out["ok"] is False
    assert f"'{PATH}' is not available through the gateway." in out["error"]["message"]
    assert proposal_state(granted, pid) == "PENDING"


def test_the_phone_and_bots_are_refused_confirm() -> None:
    assert PATH in scopes.REFUSED
    assert PATH not in scopes.MOBILE
    with pytest.raises(CommandForbidden):
        scopes.check([*PATH.split(), "p000000000000"])
    assert PATH in FATHER_DENY
    assert PATH not in BOT
    assert PATH not in HEAD
    with pytest.raises(BotForbidden) as exc:
        check_father([*PATH.split(), "p000000000000"], "local")
    assert exc.value.details["command"] == PATH
