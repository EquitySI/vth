"""The rules of FINAL-54 on the real code: an agent trades demo accounts, and nothing else.

``AGT-R1``: an order or a cancel of an agent reaches a venue only if the account is proved demo when
the scope decides and again right before the send. ``AGT-R2``: for every other account the scope
answers as it did before, for every command and every caller. ``AGT-R3``: a scheduled turn with a
refused order command raises one alert and does not end ``ok``.

The venue is the repository's Binance mock. What reached it is counted below ``httpx``, so
"nothing was sent" is a fact about the wire, and no test opens a socket. The sets of R1 and R3 are
small and finite, so every case runs; the command lines of R2 are drawn.
"""

from __future__ import annotations

import asyncio
import itertools
import json
from collections.abc import Callable, Iterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, NamedTuple

import httpx
import pytest

from logic.every import Drawn, drawn, every
from vector_trading.connectors import demo_guard, registry, trail
from vector_trading.connectors.credentials import FileStore
from vector_trading.connectors.errors import ConnectorConfigError, ConnectorError
from vector_trading.connectors.models import Environment
from vector_trading.connectors.service import ConnectorService
from vector_trading.connectors.venues.binance.demo import BinanceDemo
from vector_trading.connectors.venues.binance.testing import BinanceMock, ContractCase
from vector_trading.services.alerts import AlertStore
from vector_trading.services.bots import scopes
from vector_trading.services.bots.audit import BotAudit
from vector_trading.services.bots.demo_trade import TARGET_OF
from vector_trading.services.bots.errors import BotConfirmRequired, BotForbidden
from vector_trading.services.bots.schedule_model import RunRequest
from vector_trading.services.bots.schedule_runner import Runner
from vector_trading.services.bots.schedule_store import ScheduleStore
from vector_trading.services.bots.scheduler import run_due
from vector_trading.services.bots.triggers import TriggerInput
from vector_trading.services.settings import load_settings

KEY = "binance-demo:main"
DEMO_HOST = "demo-api.binance.com"
MODES = (None, "0", "1")
ORDER = {
    "client_order_id": "c1",
    "symbol": "BTCUSDT",
    "side": "BUY",
    "type": "LIMIT",
    "qty": "0.001",
    "limit_price": "50000",
    "tif": "GTC",
}


def utc_now() -> datetime:
    return datetime.now(UTC)


class Venue:
    """One home with a signed-in demo account, and every request that left this process."""

    def __init__(self, home: Path, patch: pytest.MonkeyPatch) -> None:
        self.home = home
        self.patch = patch
        self.store = FileStore(home / "connectors", env={})
        self.mock = BinanceMock()
        self.mock.account_body = {
            **self.mock.account_body,
            "balances": [{"asset": "USDT", "free": "100000.0", "locked": "0.0"}],
        }
        self.wire: list[tuple[str, str, str]] = []
        self.on_request: Callable[[httpx.Request], None] = lambda request: None

        async def answer(_: Any, request: httpx.Request) -> httpx.Response:
            self.wire.append((request.method, request.url.host, request.url.path))
            self.on_request(request)
            self.mock.server_ms = int(utc_now().timestamp() * 1000)
            return self.mock.handler(request)

        patch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", answer)

    def call(self, actor: str, work: Callable[[ConnectorService], Any]) -> Any:
        async def run() -> Any:
            async with ConnectorService(self.home, store=self.store, actor=actor) as service:
                return await work(service)

        return asyncio.run(run())

    def add(self) -> None:
        async def account(service: ConnectorService) -> None:
            service.add_account(
                KEY,
                fields=ContractCase().credentials(),
                max_order_value="1000000",
                caps_currency="USDT",
            )
            await service.auth(KEY)

        self.call("user", account)
        self.wire.clear()

    def submit(self, actor: str, *, dry_run: bool = False) -> dict[str, Any]:
        return self.call(actor, lambda service: service.submit(KEY, ORDER, dry_run=dry_run))

    def cancel(self, actor: str) -> dict[str, Any]:
        return self.call(actor, lambda service: service.cancel(KEY, "c1"))

    def writes(self) -> list[tuple[str, str, str]]:
        return [sent for sent in self.wire if sent[0] != "GET"]

    def rows(self) -> list[dict[str, Any]]:
        path = trail.orders_path(self.home / "connectors", *KEY.split(":"))
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text().splitlines()]


@pytest.fixture
def venue(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Venue:
    monkeypatch.setenv("VT_HOME", str(tmp_path))
    for name in ("VT_DEMO_ONLY", "VT_BOT_ID", "VT_BOT_ORIGIN", "VT_RUN_ID"):
        monkeypatch.delenv(name, raising=False)
    found = Venue(tmp_path, monkeypatch)
    found.add()
    return found


def set_mode(patch: pytest.MonkeyPatch, mode: str | None) -> None:
    if mode is None:
        patch.delenv("VT_DEMO_ONLY", raising=False)
    else:
        patch.setenv("VT_DEMO_ONLY", mode)


# -- how an account stops being a proved demo account ----------------------------------------------


def a_live_account(venue: Venue) -> None:
    document = venue.store.load(*KEY.split(":"))
    assert document is not None
    venue.store.save(replace(document, environment=Environment.LIVE, live_enabled=True))


def an_unknown_connector(venue: Venue) -> None:
    def nobody(connector: str, environment: Any, available: Any = None) -> Any:
        raise ConnectorConfigError(f"connector '{connector}' is not registered.", field="connector")

    venue.patch.setattr(registry, "resolve_account", nobody)


def a_changed_endpoint(venue: Venue) -> None:
    urls = {Environment.SANDBOX: "https://api.binance.com"}
    venue.patch.setattr(BinanceDemo, "base_urls", urls)


def another_class(venue: Venue) -> None:
    class Copy(BinanceDemo):
        pass

    venue.patch.setattr(registry, "resolve_account", lambda *_, **__: Copy)


def an_unreadable_account(venue: Venue) -> None:
    venue.store.path(*KEY.split(":")).write_bytes(b"not a document")


def a_removed_account(venue: Venue) -> None:
    venue.store.delete(*KEY.split(":"))


CHANGES = (
    a_live_account,
    an_unknown_connector,
    a_changed_endpoint,
    another_class,
    an_unreadable_account,
    a_removed_account,
)


# -- AGT-R1 ----------------------------------------------------------------------------------------


def decide(words: list[str], caller: str, origin: str) -> str:
    """The scope's answer for one command line of a worker, a head or the chief of staff."""
    bot = {"id": "analyst", "platform_access": "none" if caller == "blind" else "read"}
    if caller == "chief":
        return scopes.check_father(words, origin)
    if caller == "head":
        return scopes.check_head(words, bot, "desk", frozenset({"junior"}), origin=origin)
    return scopes.check_bot(words, bot, origin=origin)


def test_agt_r1_a_demo_account_is_traded(venue: Venue) -> None:
    for mode, actor in itertools.product(MODES, ("bot:analyst", "bot:father")):
        set_mode(venue.patch, mode)
        venue.mock = BinanceMock()
        venue.mock.account_body = {
            **venue.mock.account_body,
            "balances": [{"asset": "USDT", "free": "100000.0", "locked": "0.0"}],
        }
        venue.wire.clear()
        order = {**ORDER, "client_order_id": f"c-{mode}-{actor[4:]}"}
        assert decide(["connectors", "submit", KEY, "--live"], "chief", "local")
        sent = venue.call(actor, lambda service, o=order: service.submit(KEY, o, dry_run=False))
        assert sent["ack"]["status"] == "NEW"
        venue.call(actor, lambda service, o=order: service.cancel(KEY, o["client_order_id"]))
        assert venue.writes() == [
            ("POST", DEMO_HOST, "/api/v3/order"),
            ("DELETE", DEMO_HOST, "/api/v3/order"),
        ]
        assert {host for _, host, _ in venue.wire} == {DEMO_HOST}


def granted(connector_id: str, *_: Any, **__: Any) -> demo_guard.OrderRight:
    return demo_guard.OrderRight(connector_id, demo_guard.Right.DEMO, (DEMO_HOST,))


#: What the connector itself reads after the service's last check.
LOOKUPS = {"submit": "/api/v3/order", "cancel": "/api/v3/openOrders"}


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("action", LOOKUPS)
@pytest.mark.parametrize("change", CHANGES)
@pytest.mark.parametrize("right", ["asked", "granted"])
def test_agt_r1_an_account_changed_before_the_send_gets_no_order(
    tmp_path: Path, change: Callable[[Venue], None], action: str, mode: str | None, right: str
) -> None:
    """The change comes after the scope said yes: before the call (``0``), or while the first,
    second, ... request of the call is on its way, the connector's own lookup after the service's
    last check too. Only a change during the write itself comes too late. With the order right (Spec
    33 section 14.11) ``granted`` to everybody, the checks of an agent refuse on their own."""
    refusals = 0
    for when in itertools.count():
        with pytest.MonkeyPatch.context() as patch:
            home = tmp_path / str(when)
            patch.setenv("VT_HOME", str(home))
            set_mode(patch, mode)
            if right == "granted":
                patch.setattr(demo_guard, "require_order_right", granted)
            venue = Venue(home, patch)
            venue.add()
            if action == "cancel":
                venue.submit("user")
                venue.wire.clear()
            path = f"connectors {action}"
            assert decide(line(path, KEY), "worker", "schedule") == path

            def on_request(_: httpx.Request, venue: Venue = venue, when: int = when) -> None:
                if len(venue.wire) == when:
                    change(venue)

            venue.on_request = on_request
            if when == 0:
                change(venue)
            code = "sent"
            try:
                (venue.submit if action == "submit" else venue.cancel)("bot:analyst")
            except ConnectorError as exc:
                code = exc.code
            assert {host for _, host, _ in venue.wire} <= {DEMO_HOST}
            during = venue.wire[when - 1] if 0 < when <= len(venue.wire) else ("", "", "")
            if during[0] in ("POST", "DELETE"):
                break
            assert (code != "sent", venue.writes()) == (True, []), (when, during)
            # Before the connector's own lookup the service refuses, and no id is used up.
            sent = {row["sent"] for row in venue.rows() if row["actor"] == "bot:analyst"}
            assert sent <= {during[2] == LOOKUPS[action]}, (when, during)
            refusals += 1
    assert refusals >= 4  # before the call, and during each read before the write


@pytest.mark.parametrize("change", CHANGES)
def test_agt_r1_a_dry_run_of_an_agent_asks_no_venue_that_is_not_demo(
    venue: Venue, change: Callable[[Venue], None]
) -> None:
    change(venue)
    try:
        answer = venue.submit("bot:analyst", dry_run=True)
    except ConnectorError:
        pass  # no account to answer for
    else:
        assert answer["would_submit"] is False
    assert venue.wire == []


def test_agt_r1_a_halted_account_refuses_an_agent_as_it_refuses_a_person(venue: Venue) -> None:
    async def halt(service: ConnectorService) -> None:
        service.halt(KEY, "stop")

    venue.call("bot:analyst", halt)
    codes = []
    for actor in ("user", "bot:analyst", "bot:father"):
        with pytest.raises(ConnectorError) as refused:
            venue.submit(actor)
        codes.append((refused.value.code, refused.value.details["reason"]))
    assert codes == [("CONNECTOR_HALTED", "halt")] * 3
    assert venue.wire == []


def test_agt_r1_a_persons_order_is_not_asked_for_a_demo_account(venue: Venue) -> None:
    """The second check is an agent's: a person's checks are those of before."""
    venue.submit("user")
    assert len(venue.writes()) == 1
    assert "agent_demo_account" not in {c["name"] for c in venue.rows()[-1]["risk"]["checks"]}


# -- AGT-R2 ----------------------------------------------------------------------------------------

#: The words after the target that make each command's line whole.
REST = {
    "connectors submit": ("--order", "-", "--live"),
    "connectors cancel": ("--client-order-id", "c1"),
    "connectors halt": ("--reason", "news"),
    "live run": ("--alpha", "steady", "--dataset", "feed", "--live"),
    "exec run": (
        "--symbol",
        "BTCUSDT",
        "--side",
        "buy",
        "--qty",
        "1",
        "--algo",
        "market",
        "--window",
        "a/b",
    ),
}
CALLERS = ("worker", "head", "chief", "blind")
ORIGINS = ("local", "schedule", "remote")


def line(path: str, target: str) -> list[str]:
    option = {"live run": "--connector", "exec run": "--account"}.get(path)
    return [*path.split(), *([target] if option is None else [option, target]), *REST[path]]


def answer(words: list[str], caller: str, origin: str) -> tuple[Any, ...]:
    try:
        return ("allowed", decide(words, caller, origin))
    except (BotForbidden, BotConfirmRequired) as exc:
        return (exc.code, str(exc), dict(exc.details))


def before(words: list[str], caller: str, origin: str) -> tuple[Any, ...]:
    """The answer without FINAL-54: the same tables, and no account asked."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(scopes, "_trades_demo_account", lambda *_: None)
        return answer(words, caller, origin)


@pytest.mark.parametrize("path", TARGET_OF)
def test_agt_r2_the_five_commands_on_a_demo_account(venue: Venue, path: str) -> None:
    for mode, caller, origin in itertools.product(MODES, CALLERS, ORIGINS):
        set_mode(venue.patch, mode)
        got = answer(line(path, KEY), caller, origin)
        if origin != "remote" and caller != "blind":
            assert got == ("allowed", path), (mode, caller, origin)
        else:
            assert got == before(line(path, KEY), caller, origin)
            assert got[0] in ("BOT_FORBIDDEN", "BOT_CONFIRM_REQUIRED")


@pytest.mark.parametrize("change", CHANGES)
@pytest.mark.parametrize("path", TARGET_OF)
def test_agt_r2_the_five_commands_on_any_other_account(
    venue: Venue, path: str, change: Callable[[Venue], None]
) -> None:
    change(venue)
    for mode, caller, origin in itertools.product(MODES, CALLERS, ORIGINS):
        set_mode(venue.patch, mode)
        got = answer(line(path, KEY), caller, origin)
        assert got == before(line(path, KEY), caller, origin)
        asks = caller == "chief" and path in ("connectors cancel", "connectors halt")
        assert got[0] == ("BOT_CONFIRM_REQUIRED" if asks else "BOT_FORBIDDEN"), got
    assert venue.wire == []


@pytest.mark.parametrize("path", TARGET_OF)
def test_agt_r2_an_account_named_twice_is_decided_as_before(venue: Venue, path: str) -> None:
    """Also when both are ``KEY``, or when the last one, which the command would use, is ``KEY``."""
    option = {"live run": "--connector", "exec run": "--account"}.get(path)
    start = len(path.split())
    for other, caller in itertools.product((KEY, "binance:main"), ("worker", "head", "chief")):
        for more in [[other]] if option is None else [[option, other], [f"{option}={other}"]]:
            words = line(path, KEY)
            for at in (start, len(words)):
                twice = [*words[:at], *more, *words[at:]]
                got = answer(twice, caller, "local")
                assert got == before(twice, caller, "local"), twice
                assert got[0] != "allowed", twice


#: Every connector and account a line of R2 may name; only ``KEY`` is a proved demo account.
OTHERS = (
    "binance:main", "fake:main", "nobody:main", "binance-demo:gone", "BINANCE-DEMO:main",
    "binance-demo:Main", " binance-demo:main", "binance-demo:main ", "binance-demo:main\n",
    "binance-demo", "binance-demo:", ":main", "", "binance-demo:main:main", "'binance-demo:main'",
    "$KEY", "../connectors/binance-demo:main", "binance-demo:../binance-demo-main", "binance-demo/main",
    "binance-demo:main;halt", "binance-demo\u200b:main", "binance-demo\uff1amain", "-", "--",
)  # fmt: skip
#: Words a line may hold beside its target. None of them may let another account through.
EXTRA = (
    "--live", "--dry-run", "-x", "--", "--json", "--home", "--home=elsewhere", "--help",
    "--connector", "--account", "--target", "--strategy", "--force", "--reason", "c1", KEY, "binance:main",
    "--connector=binance:main", "--account=binance:main", f"--connector={KEY}", f"--account={KEY}",
)  # fmt: skip


class Line(NamedTuple):
    path: str
    words: tuple[str, ...]
    caller: str
    origin: str


def a_line(draw: Drawn) -> Line:
    path = draw.choice(tuple(TARGET_OF))
    words = line(path, KEY if draw.randint(0, 2) else draw.choice(OTHERS))
    for _ in range(draw.randint(0, 3)):
        extra = draw.choice(EXTRA if draw.randint(0, 3) else OTHERS)
        words.insert(draw.randint(len(path.split()), len(words)), extra)
    if draw.randint(0, 3) == 0:
        option = {"live run": "--connector", "exec run": "--account"}.get(path)
        if option in words[:-1]:
            at = words.index(option)
            words[at : at + 2] = [f"{option}={words[at + 1]}"]
    return Line(path, tuple(words), draw.choice(CALLERS), draw.choice(ORIGINS))


def used(found: Line) -> dict[str, Any] | None:
    """What the command itself would run with for this line; ``None`` when it does not start."""
    command = scopes._command_of(found.path)
    tail = list(found.words[len(found.path.split()) :])
    try:
        with command.make_context(found.path.split()[-1], tail, resilient_parsing=False) as ctx:
            return dict(ctx.params)
    except BaseException:  # a usage error, or --help, which prints and exits
        return None


@pytest.fixture(scope="module")
def two_accounts(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Path]:
    """``KEY`` is a proved demo account; ``binance:main`` and ``fake:main`` are stored too."""
    home = tmp_path_factory.mktemp("agt")
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("VT_HOME", str(home))
        patch.delenv("VT_DEMO_ONLY", raising=False)
        venue = Venue(home, patch)
        venue.add()
        document = venue.store.load(*KEY.split(":"))
        assert document is not None
        venue.store.save(replace(document, connector="binance", environment=Environment.LIVE))
        venue.store.save(replace(document, connector="fake"))
        yield home


LINES = drawn(a_line)


@pytest.mark.usefixtures("two_accounts")
@every(
    LINES,
    Line("connectors submit", ("connectors", "submit", KEY, "--live"), "worker", "schedule"),
    Line("connectors submit", ("connectors", "submit", KEY, "binance:main"), "chief", "local"),
    Line("live run", ("live", "run", "--connector", KEY, "--connector=binance:main"), "chief", "local"),
    Line("exec run", ("exec", "run", "--account", "binance:main", "--account", KEY), "worker", "local"),
    Line("connectors halt", ("connectors", "halt", "--home", "elsewhere", KEY), "chief", "local"),
)  # fmt: skip
def test_agt_r2_a_command_line_is_let_through_only_for_the_demo_account_it_uses(case: Line) -> None:
    """Either the answer is the one of before, or the command runs on ``KEY`` and on nothing else."""
    words = list(case.words)
    got = answer(words, case.caller, case.origin)
    if got != before(words, case.caller, case.origin):
        assert got == ("allowed", case.path), case
        assert case.origin != "remote" and case.caller != "blind", case
        run = used(case)
        if run is not None:
            assert run[TARGET_OF[case.path]] == KEY, case
            assert (run.get("home"), run.get("strategy")) == (None, None), case


# -- AGT-R3 ----------------------------------------------------------------------------------------

NOW = datetime(2026, 12, 24, 8, 0, tzinfo=UTC)


class Turn:
    """A scheduled turn: a child that writes the audit lines its order commands leave."""

    def __init__(self, home: Path, moment: datetime, does: tuple[str, ...], ends: str) -> None:
        self.home, self.moment, self.does, self.ends = home, moment, does, ends

    def __call__(self, argv: list[str], env: dict[str, str], prompt: bytes) -> Turn:
        audit = BotAudit(self.home / "bots", lambda: self.moment)
        for what in self.does:
            ACTS[what](audit)
        return self

    def lines(self) -> Iterator[str]:
        if self.ends == "error":
            yield json.dumps({"event": "error", "error": {"code": "HARNESS", "message": "no"}})
        elif self.ends == "ok":
            yield json.dumps({"event": "result", "ok": True, "data": {}})

    def wait(self, timeout: float) -> int:
        return 0

    def stderr_tail(self) -> str:
        return ""

    def kill_tree(self) -> None: ...


def act(kind: str, command: str, ok: bool, code: str | None = None, **changes: Any) -> Any:
    fields = {"actor": "bot:analyst", "origin": "schedule", **changes}
    return lambda audit: audit.write(kind=kind, command=command, ok=ok, code=code, **fields)


#: What a turn may do. The first four are refused or failed orders of this turn.
ACTS: dict[str, Callable[[BotAudit], None]] = {
    "refused": act("refused", "connectors submit", False, "BOT_FORBIDDEN"),
    "asked": act("refused", "connectors halt", False, "BOT_CONFIRM_REQUIRED"),
    "failed": act("command", "exec run", False),
    "failed cancel": act("command", "connectors cancel", False),
    "sent": act("command", "connectors submit", True),
    "another command": act("refused", "runs delete", False, "BOT_FORBIDDEN"),
    "another bot": act("refused", "live run", False, "BOT_FORBIDDEN", actor="bot:junior"),
    "a chat": act("refused", "live run", False, "BOT_FORBIDDEN", origin="local"),
    "an earlier turn": act(
        "refused", "live run", False, "BOT_FORBIDDEN", ts="2026-12-24T07:59:59.999Z"
    ),
}
BAD = tuple(ACTS)[:4]


@pytest.fixture
def desk(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    for name in ("VT_DB_PATH", "VT_BOT_ORIGIN"):
        monkeypatch.delenv(name, raising=False)
    stamp = "2026-12-24T08:00:00Z"
    record = {
        "schema": "vt.bot.v1", "id": "analyst", "name": "Analyst", "description": "",
        "kind": "bot", "enabled": True,
        "harness": {"name": None, "model": None, "reasoning": None, "extra_args": []},
        "platform_access": "read", "created_at": stamp, "updated_at": stamp,
    }  # fmt: skip
    (tmp_path / "bots" / "analyst").mkdir(parents=True)
    (tmp_path / "bots" / "analyst" / "bot.json").write_text(json.dumps(record))
    ScheduleStore(tmp_path, lambda: NOW).add(
        "analyst", "daily", prompt="Trade.", trigger=TriggerInput(cron="0 9 * * *", tz="UTC"),
        harness=None, model=None, reasoning=None, timeout_minutes=5,
    )  # fmt: skip
    return tmp_path


def run_turn(home: Path, moment: datetime, does: tuple[str, ...], ends: str) -> dict[str, Any]:
    runner = Runner(home, lambda: moment, spawn=Turn(home, moment, does, ends))
    request = RunRequest(
        home=home, bot_id="analyst", schedule_id="daily", trigger="schedule", actor="scheduler",
        due_at=None,
    )  # fmt: skip
    claim = runner.claim("analyst", 1)
    return runner.finish(request, claim, runner.start(request, claim))


def alerts_of(home: Path) -> list[dict[str, Any]]:
    path = load_settings({"VT_HOME": str(home)}).db_path
    found: list[dict[str, Any]] = AlertStore(path, lambda: NOW).list(limit=200)["items"]
    return found


@pytest.mark.parametrize("ends", ["ok", "error", "silent"])
def test_agt_r3_a_turn_with_a_refused_order_raises_one_alert_and_is_not_ok(
    desk: Path, ends: str
) -> None:
    """Every turn of up to two acts, one after another in one home, and one of many refusals."""
    pairs = itertools.combinations_with_replacement(ACTS, 2 if ends == "ok" else 0)
    turns = [(), *((a,) for a in ACTS), *pairs, BAD * 5]
    path = load_settings({"VT_HOME": str(desk)}).db_path
    for number, does in enumerate(turns):
        moment = NOW + timedelta(minutes=number)
        run = run_turn(desk, moment, does, ends)
        unread = AlertStore(path, lambda: NOW).list(unread=True)["items"]
        code = None if run["error"] is None else run["error"]["code"]
        refused = any(what in BAD for what in does)
        assert len(unread) == int(refused), does
        expected = {"ok": None, "error": "HARNESS", "silent": "SCHEDULE_FAILED"}[ends]
        assert code == ("SCHEDULE_ORDER_REFUSED" if refused and expected is None else expected)
        assert run["status"] == ("ok" if code is None else "failed")
        for alert in unread:
            assert (alert["kind"], alert["ref"], alert["count"]) == ("run_failed", run["run_id"], 1)
            AlertStore(path, lambda: NOW).mark_read(alert["id"])


def test_agt_r3_an_order_refused_by_the_account_is_seen_though_its_command_said_ok(
    desk: Path,
) -> None:
    """The account trail counts too: a command may end well and report the order it lost."""
    rows = desk / "connectors" / "x.orders.jsonl"
    rows.parent.mkdir()
    row = {
        "at": "2026-12-24T08:00:00.000Z", "action": "submit", "actor": "bot:analyst",
        "dry_run": False, "client_order_id": "c1", "sent": False,
        "error": {"code": "CONNECTOR_HALTED", "message": "m"}, "schedule": "daily",
    }  # fmt: skip
    ours = "daily.20261224T080000Z"
    others = [{**row, "run": ours, "actor": "bot:junior"}, {**row, "run": "daily.x"},
              {**row, "run": ours, "dry_run": True}]  # fmt: skip
    rows.write_text("".join(json.dumps(item) + "\n" for item in others))
    assert run_turn(desk, NOW, ("sent",), "ok")["status"] == "ok"
    later = NOW + timedelta(minutes=1)
    rows.write_text(json.dumps({**row, "run": "daily.20261224T080100Z"}) + "\n")
    run = run_turn(desk, later, ("sent",), "ok")
    assert (run["run_id"], run["error"]["code"]) == (
        "daily.20261224T080100Z",
        "SCHEDULE_ORDER_REFUSED",
    )
    (alert,) = alerts_of(desk)
    assert "The account is halted" in alert["message"]


def test_agt_r3_the_scheduler_does_not_run_a_refused_turn_again(desk: Path) -> None:
    due = NOW + timedelta(hours=1)

    def ran(moment: datetime) -> list[str]:
        runner = Runner(desk, lambda: moment, spawn=Turn(desk, moment, ("refused",), "ok"))
        return [run["error"]["code"] for run in run_due(desk, lambda: moment, runner)["started"]]

    assert ran(due) == ["SCHEDULE_ORDER_REFUSED"]
    for later in (timedelta(0), timedelta(minutes=1), timedelta(hours=5)):
        assert ran(due + later) == []
    assert ran(due + timedelta(days=1)) == ["SCHEDULE_ORDER_REFUSED"]
    (alert,) = alerts_of(desk)
    assert alert["count"] == 2  # one per run


def test_agt_r3_the_alert_says_what_and_why_and_names_no_account(desk: Path) -> None:
    run_turn(desk, NOW, ("asked", "refused"), "ok")
    (alert,) = alerts_of(desk)
    assert alert["subject"] == "analyst: a scheduled order was refused"
    assert alert["message"] == (
        "'connectors halt' of bot analyst did not go through in schedule daily. The account is not "
        "proved to be a demo account, and an agent trades nothing else."
    )
    assert alert["severity"] == "warning" and alert["link"] == "/bots/schedules"


# -- the trail -------------------------------------------------------------------------------------


def test_the_trail_names_the_schedule_and_the_run_of_a_scheduled_turn(
    venue: Venue, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = venue.home
    (home / "bots" / "analyst").mkdir(parents=True)
    store = ScheduleStore(home, lambda: NOW)
    runner = Runner(home, lambda: NOW)
    request = RunRequest(
        home=home, bot_id="analyst", schedule_id="daily", trigger="schedule", actor="scheduler",
        due_at=None,
    )  # fmt: skip
    claim = runner.claim("analyst", 1)
    started = runner.start(request, claim)
    turn = {"schedule": "daily", "run": started["run_id"]}
    monkeypatch.setenv("VT_BOT_ORIGIN", "schedule")
    venue.submit("bot:analyst")

    async def halt(service: ConnectorService) -> None:
        service.halt(KEY, "stop")

    venue.call("bot:analyst", halt)
    row = venue.rows()[-1]
    assert (row["actor"], row["schedule"], row["run"]) == ("bot:analyst", "daily", turn["run"])
    items = trail.read_log(home / "connectors", *KEY.split(":"))["items"]
    named = [item for item in items if item["actor"] == "bot:analyst"]
    assert len(named) == 2 and all(turn.items() <= item.items() for item in named)
    assert not any("run" in item for item in items if item["actor"] == "user")
    secrets = ContractCase().credentials().values()
    assert not [s for s in secrets if s in json.dumps(venue.rows()) + json.dumps(items)]

    # A command schedule names its run itself; the name must be a run of this bot that goes on now.
    env = {"VT_RUN_ID": turn["run"]}
    assert trail.scheduled_turn(home, "bot:analyst", env) == turn
    for actor, environ in (
        ("bot:analyst", {}),
        ("bot:analyst", {"VT_BOT_ORIGIN": "local"}),
        ("bot:analyst", {"VT_RUN_ID": "daily.x"}),
        ("bot:junior", {"VT_BOT_ORIGIN": "schedule"}),
        ("bot:unknown", {"VT_BOT_ORIGIN": "schedule", "VT_RUN_ID": turn["run"]}),
        ("user", {"VT_BOT_ORIGIN": "schedule"}),
        ("live", {"VT_BOT_ORIGIN": "schedule"}),
    ):
        assert trail.scheduled_turn(home, actor, environ) == {}, (actor, environ)
    store.append_run({**started, "status": "ok", "finished_at": started["started_at"]})
    assert trail.scheduled_turn(home, "bot:analyst", {"VT_BOT_ORIGIN": "schedule"}) == {}
    claim.slot_lock.release()
    claim.bot_lock.release()
