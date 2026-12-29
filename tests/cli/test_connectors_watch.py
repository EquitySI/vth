"""``vth connectors watch`` (FINAL-7202, Spec 33 sections 10 and 14.12) as its caller sees it.

The command runs in a process of its own, on a temporary home, against a WebSocket server on
127.0.0.1 that speaks the fake venue's words. Nothing reaches a venue.
"""

from __future__ import annotations

import json
import os
import queue
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from python.stream_double import StandIn

from tests.cli.conftest import Out
from vector_trading.cli import runner
from vector_trading.cli.main import root_command
from vector_trading.connectors import stream
from vector_trading.connectors.fake import FakeConnector

ROOT = Path(__file__).resolve().parents[2]
Pbt = Callable[..., Out]
CREDENTIALS = json.dumps({"api_key": "key-0123456789", "api_secret": "S3CR3T-MARKER-7f1d"})
ORDER = {
    "client_order_id": "elsewhere-771133",
    "symbol": "BTCUSDT",
    "side": "BUY",
    "type": "LIMIT",
    "qty": "0.017",
    "limit_price": "30000",
}
#: ``vth`` whose every stream address is the stand-in's (the first argument).
CHILD = """
import sys
from vector_trading.connectors import stream
dial, url = stream.dial, sys.argv.pop(1)
async def here(address):
    return await dial(url)
stream.dial = here
from vector_trading.cli.main import main
main()
"""
#: The start of a process takes seconds on a busy computer; the limits of the rules are not here.
WAIT = 60.0


@pytest.fixture(autouse=True)
def _own_home(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for name in list(os.environ):
        if name.startswith("VT_"):
            monkeypatch.delenv(name)
    monkeypatch.setenv("VT_HOME", str(home))


@pytest.fixture
def ready(pbt: Pbt) -> Pbt:
    """``fake:main``, signed in and enabled."""
    add = ("connectors", "add", "fake", "--account", "main", "--env", "sandbox")
    assert pbt(*add, "--fields-file", "-", input=CREDENTIALS).code == 0
    assert pbt("connectors", "auth", "fake:main").code == 0
    caps = ("--max-order-value", "100000", "--caps-currency", "USDT")
    assert pbt("connectors", "enable", "fake:main", *caps).code == 0
    return pbt


class Watching:
    """The command in its own process; ``next`` is its next line of output."""

    def __init__(
        self, url: str, *extra: str, env: dict[str, str] | None = None, reads: bool = True
    ) -> None:
        self.process = subprocess.Popen(
            [sys.executable, "-c", CHILD, url, "connectors", "watch", "fake:main", *extra],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            cwd=ROOT,
            env={**os.environ, "PYTHONPATH": str(ROOT), **(env or {})},
        )
        self._lines: queue.Queue[str] = queue.Queue()
        if reads:
            threading.Thread(target=self._read, daemon=True).start()

    def _read(self) -> None:
        assert self.process.stdout is not None
        for line in self.process.stdout:
            self._lines.put(line.rstrip("\n"))

    def next(self) -> str:
        return self._lines.get(timeout=WAIT)

    def event(self) -> dict[str, Any]:
        return json.loads(self.next())  # type: ignore[no-any-return]

    def rest(self) -> list[str]:
        """The exit, and every line that is left."""
        self.process.wait(WAIT)
        lines = []
        while True:
            try:
                lines.append(self._lines.get(timeout=1))
            except queue.Empty:
                return lines


@pytest.fixture
def venue() -> Iterator[StandIn]:
    with StandIn() as venue:
        yield venue


@pytest.fixture
def watching(venue: StandIn, ready: Pbt) -> Iterator[Callable[..., Watching]]:
    started: list[Watching] = []

    def start(*extra: str, **kwargs: Any) -> Watching:
        started.append(Watching(venue.url, *extra, **kwargs))
        return started[-1]

    yield start
    for one in started:
        one.process.kill()
        one.process.communicate()


FIRST = [
    {"event": "start", "command": "connectors watch"},
    {"event": "state", "state": "connecting"},
    {"event": "state", "state": "live"},
    {"event": "changed", "parts": ["orders"]},
    {"event": "changed", "parts": ["account"]},
]


def test_an_order_made_elsewhere_is_told_and_ctrl_c_closes_the_socket(
    venue: StandIn, watching: Callable[..., Watching], ready: Pbt
) -> None:
    watch = watching("--ndjson")
    assert [watch.event() for _ in FIRST] == FIRST

    sent = ready("connectors", "submit", "fake:main", "--order", "-", "--live", "--json",
                 input=json.dumps(ORDER))  # fmt: skip
    assert sent.code == 0, sent.stdout
    venue.say(type="order", id="elsewhere-771133", filled="0.017")
    assert watch.event() == {"event": "changed", "parts": ["orders"]}
    listed = ready("connectors", "orders", "fake:main", "--open", "--json").json()["data"]
    assert [row["client_order_id"] for row in listed["open_orders"]] == ["elsewhere-771133"]

    begin = time.monotonic()
    watch.process.send_signal(signal.SIGINT)
    cancelled, error = (json.loads(line) for line in watch.rest())
    assert venue.closed and venue.closed[0] - begin < 5
    assert cancelled["event"] == "cancelled"
    assert (error["event"], error["error"]["code"]) == ("error", "CANCELLED")
    assert "order" not in error["error"]["message"]
    assert watch.process.returncode == 4
    assert len(venue.opened) == 1


def test_the_text_form_and_the_cancel_file(
    venue: StandIn, watching: Callable[..., Watching], tmp_path: Path
) -> None:
    stop = tmp_path / "stop"
    watch = watching(env={"VT_CANCEL_FILE": str(stop)})
    lines = [watch.next() for _ in range(4)]
    assert lines == ["state    connecting", "state    live", "changed  orders", "changed  account"]
    stop.touch()
    begin = time.monotonic()
    assert watch.rest() == []
    assert venue.closed and venue.closed[0] - begin < 5
    assert watch.process.returncode == 4
    assert watch.process.stderr is not None
    assert watch.process.stderr.read().startswith("Error [CANCELLED]: ")


def test_json_prints_one_document_only(
    venue: StandIn, watching: Callable[..., Watching], tmp_path: Path
) -> None:
    stop = tmp_path / "stop"
    watch = watching("--json", env={"VT_CANCEL_FILE": str(stop)})
    deadline = time.monotonic() + WAIT
    while not venue.opened and time.monotonic() < deadline:
        time.sleep(0.05)
    stop.touch()
    (line,) = watch.rest()
    assert json.loads(line)["error"]["code"] == "CANCELLED"


def test_a_reader_that_left_ends_the_watch(
    venue: StandIn, watching: Callable[..., Watching]
) -> None:
    """``vth connectors watch ... | head -5``: the next event finds nobody, and the socket closes."""
    watch = watching("--ndjson", reads=False)
    assert watch.process.stdout is not None
    assert [json.loads(watch.process.stdout.readline()) for _ in FIRST] == FIRST
    watch.process.stdout.close()
    venue.say(type="account")
    begin = time.monotonic()
    watch.process.wait(WAIT)
    assert venue.closed and venue.closed[0] - begin < 5 + stream.GATHER_SECONDS


def test_a_connector_without_a_stream_is_refused(
    ready: Pbt, monkeypatch: pytest.MonkeyPatch
) -> None:
    plain = replace(FakeConnector.capabilities, supports_stream=False)
    monkeypatch.setattr(FakeConnector, "capabilities", plain)
    out = ready("connectors", "watch", "fake:main", "--json")
    error = out.json()["error"]
    assert (out.code, error["code"]) == (1, "CONNECTOR_CONFIG")
    assert error["details"]["field"] == "supports_stream"


def test_an_account_that_does_not_exist_is_refused(pbt: Pbt) -> None:
    out = pbt("connectors", "watch", "fake:nobody", "--json")
    error = out.json()["error"]
    assert (out.code, error["code"]) == (1, "CONNECTOR_CONFIG")
    assert error["details"]["field"] == "account"


def test_a_watch_that_ends_by_itself_prints_its_document(
    ready: Pbt, venue: StandIn, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The service was closed under it: the command says in which state the watch was."""
    asked = venue.reach(monkeypatch)
    run = stream._Watch._read

    async def ends(self: Any) -> None:
        while self.state is not stream.WatchState.LIVE:
            await stream.asyncio.sleep(0.01)
        self.closed.set()
        await run(self)

    monkeypatch.setattr(stream._Watch, "_read", ends)
    out = ready("connectors", "watch", "fake:main", "--json")
    assert out.json() == {
        "ok": True,
        "schema": "vt.connectors.watch.v1",
        "data": {"key": "fake:main", "state": "live"},
    }
    assert out.code == 0 and len(asked) == 1


def test_the_command_is_registered_for_the_gateway_and_streams() -> None:
    root_command()
    spec = runner.REGISTRY["connectors watch"]
    assert (spec.schema, spec.stream, spec.gateway) == ("vt.connectors.watch.v1", True, True)
