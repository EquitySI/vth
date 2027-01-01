"""A home made by the last version with venue code, opened by the core that has none (FINAL-5506).

``tests/golden/home_before_plugins`` is that home: the accounts of all five sandbox ids with their
send journals, order records and fill journals, one of them halted. The same steps run on two sets
of connectors: ``doubles`` (``venue_double``, always) and ``released``, the packages of the community
repository at the commits its catalog lists, laid out as pip leaves them and proved by their install.
``released`` needs ``VTH_COMMUNITY_DIR``, a clone of that repository; its venues are the stand-ins the
packages bring. Nothing opens a socket: every request goes to a transport of the test.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import importlib
import json
import os
import re
import subprocess
import sys
import tomllib
from collections.abc import Awaitable, Callable, Iterator, Mapping
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from decimal import Decimal
from importlib import metadata
from pathlib import Path
from typing import Any

import httpx
import pytest
import venue_double
from order_double import InstalledPackage, Recording, no_sockets
from typer.testing import CliRunner
from venue_double import Clock, Exchange, coin, is_coded, share, venue_class

from vector_trading.cli.main import app
from vector_trading.connectors import install_proof, registry
from vector_trading.connectors.credentials import FileStore
from vector_trading.connectors.demo_guard import DEMO_ENDPOINTS, ORDER_ROWS
from vector_trading.connectors.errors import ConnectorError
from vector_trading.connectors.service import ConnectorService
from vector_trading.errors import VectorTradingError
from vector_trading.services import plugin_starter
from vector_trading.services.bots.command_runner import CommandRunner
from vector_trading.services.bots.commands import CommandRegistry
from vector_trading.services.bots.paths import bots_root, run_log_file
from vector_trading.services.bots.schedule_model import RunRequest
from vector_trading.services.bots.schedule_runner import Runner
from vector_trading.services.bots.schedule_store import ScheduleStore
from vector_trading.services.bots.store import BotStore
from vector_trading.services.bots.triggers import TriggerInput

REPO = Path(__file__).resolve().parents[2]
GOLDEN = json.loads(
    (REPO / "tests" / "golden" / "home_before_plugins" / "home.json").read_text(encoding="utf-8")
)
COMMUNITY_VAR = "VTH_COMMUNITY_DIR"
IDS = ("binance-demo", "binance-sandbox", "okx-sandbox", "bybit-sandbox", "dnse-sandbox")
#: What every order of the home was.
ORDERS = {
    "binance-demo": ("BTCUSDT", "0.001", "60000"),
    "binance-sandbox": ("BTCUSDT", "0.001", "60000"),
    "okx-sandbox": ("BTC-USDT", "0.001", "50000"),
    "bybit-sandbox": ("BTCUSDT", "0.001", "20527"),
    "dnse-sandbox": ("ACB", "100", "25000"),
}
CAPS = {
    "binance-demo": "100",
    "binance-sandbox": "150",
    "okx-sandbox": "200",
    "bybit-sandbox": "300",
}
#: The packages of the rows, and the module of each that holds its stand-in of the venue.
STAND_INS = {
    "equitysi.binance-demo": ("binance_demo._binance", "BinanceMock"),
    "equitysi.okx-sandbox": ("okx_sandbox._okx", "OkxMock"),
    "equitysi.bybit-sandbox": ("bybit_sandbox._bybit", "BybitMock"),
    "equitysi.dnse-sandbox": ("dnse_sandbox._dnse", "DnseMock"),
}
#: Five minutes after the last step of the old version: the same day, the same session.
LATER = datetime.fromisoformat(GOLDEN["at"]) + timedelta(minutes=5)


# ------------------------------------------------------------------------------------- the home


def write_home(home: Path) -> Path:
    """The home as the last version with venue code left it."""
    for name, text in GOLDEN["files"].items():
        path = home / name
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        coded = text.removeprefix("base64:")
        path.write_bytes(base64.b64decode(coded) if coded != text else text.encode("utf-8"))
        path.chmod(0o600)
    return home


def digests(home: Path) -> dict[str, str]:
    """Every file of the home, with the SHA-256 of its content."""
    return {
        path.relative_to(home).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(home.rglob("*"))
        if path.is_file()
    }


def lines(home: Path, connector_id: str, kind: str) -> list[dict[str, Any]]:
    """The records of one journal of an account."""
    path = home / "connectors" / f"{connector_id.replace('-', '%2D')}-desk.{kind}.jsonl"
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    return [json.loads(line) for line in text.splitlines()]


def order(connector_id: str, client_order_id: str) -> dict[str, str]:
    symbol, qty, price = ORDERS[connector_id]
    return {
        "client_order_id": client_order_id, "symbol": symbol, "side": "BUY", "type": "LIMIT",
        "qty": qty, "limit_price": price,
    }  # fmt: skip


# ----------------------------------------------------------------------- the connectors after it


@dataclass
class Desk:
    """The home, a clock, and the venues behind one transport."""

    home: Path
    clock: Clock
    answer: Callable[[httpx.Request], httpx.Response]
    log: list[tuple[str, str, str]]

    def service(self) -> ConnectorService:
        return ConnectorService(
            self.home, clock=self.clock, demo_transport=httpx.MockTransport(self._seen)
        )

    def _seen(self, request: httpx.Request) -> httpx.Response:
        self.log.append((request.method, request.url.host, request.url.path))
        return self.answer(request)

    @property
    def writes(self) -> int:
        """How many order requests, a send or a cancel, reached a venue."""
        return sum(method != "GET" and "order" in path for method, _, path in self.log)


def _doubles(patch: pytest.MonkeyPatch, home: Path) -> Desk:
    clock, venues = Clock(LATER), {}
    classes = []
    for name in IDS:
        cls = venue_class(name, fills_since=_from_any_cursor, _fill=_with_its_id)
        venue = Exchange(clock, coded=is_coded(name))
        symbol, _, price = ORDERS[name]
        venue.listed = [share(symbol) if is_coded(name) else coin(symbol)]
        venue.price, venue.any_session = Decimal(price), True
        stored = FileStore(home / "connectors").load(name, "desk")
        assert stored is not None
        venue.key = stored.fields["api_key"]
        for sent in lines(home, name, "sends"):
            known = GOLDEN["orders"][name][sent["client_order_id"]]
            venue.next_order = int(known["number"])
            told = "" if is_coded(name) else cls.sent_as(sent["client_order_id"])
            venue._book(sent["request"], told)
        for fill in lines(home, name, "fills"):
            venue.fill(GOLDEN["orders"][name][fill["client_order_id"]]["number"])
            venue.fills[-1].update(fill_id=fill["fill_id"], fee=fill["fee"], at=fill["at"])
        venues[cls.hosts[cls.capabilities.environments[0]][0]] = venue
        classes.append(cls)
    venue_double.serve(patch, *classes)
    return Desk(home, clock, lambda request: venues[request.url.host].handler(request), [])


async def _from_any_cursor(self: Any, cursor: str | None) -> Any:
    """A cursor of the old class: read everything again, so each earlier fill comes once more."""
    known = cursor if cursor is not None and cursor.startswith("desk-") else None
    return await venue_double._Venue.fills_since(self, known)


def _with_its_id(self: Any, row: Mapping[str, Any]) -> Any:
    fill = venue_double._Venue._fill(self, row)
    return replace(fill, fill_id=row.get("fill_id", fill.fill_id))


def _released(patch: pytest.MonkeyPatch, home: Path) -> Desk:
    clone = Path(os.environ[COMMUNITY_VAR])
    site = home.parent / "site"
    known: dict[str, dict[str, str | None]] = {}
    entries = json.loads((clone / "index.json").read_text(encoding="utf-8"))["entries"]
    for entry in entries:
        if entry.get("package") not in STAND_INS:
            continue
        (version,) = [v for v in entry["versions"] if v["version"] == entry["latest"]]
        folder = "/".join((entry["kind"], entry["owner"], entry["name"]))
        known[entry["package"]] = {version["commit"]: folder}
        _lay_out(clone, site, entry["package"], version["commit"], folder)
    assert set(known) == set(STAND_INS)
    for name in [name for name in sys.modules if name.partition(".")[0] == "vth"]:
        patch.delitem(sys.modules, name)
    patch.syspath_prepend(str(site))
    points = [
        point
        for dist in metadata.distributions(path=[str(site)])
        for point in dist.entry_points
        if point.group == "vector_trading.connectors"
    ]
    patch.setattr(registry, "_entry_points", lambda: points)
    problem = install_proof.problem
    patch.setattr(install_proof, "problem", lambda cls, package: problem(cls, package, known.get))
    registry.clear()
    mocks: dict[str, Any] = {}
    clock = Clock(datetime.fromisoformat(GOLDEN["at"]))
    for name in IDS:
        module, cls = STAND_INS[str(ORDER_ROWS[name].package)]
        made = getattr(importlib.import_module(f"vth.community_equitysi.{module}.testing"), cls)
        mocks[name] = made(clock, as_seen=True) if cls == "DnseMock" else made()

    def answer(request: httpx.Request) -> httpx.Response:
        host = request.url.host
        name = next((n for n in IDS if DEMO_ENDPOINTS.get(n) == host), None) or (
            "okx-sandbox" if "okx" in host else "bybit-sandbox"
        )
        if hasattr(mocks[name], "server_ms"):
            mocks[name].server_ms = int(clock().timestamp() * 1000)
        found: httpx.Response = mocks[name].handler(request)
        return found

    desk = Desk(home, clock, answer, [])
    asyncio.run(_same_day(replace(desk, home=home.parent / "same-day"), home, mocks))
    assert desk.writes == 15
    desk.log.clear()
    clock.now = LATER
    return desk


def _lay_out(clone: Path, site: Path, package: str, commit: str, folder: str) -> None:
    """One package as pip leaves it, from the files of its commit."""

    def show(*argv: str) -> bytes:
        return subprocess.run(
            ["git", "-C", str(clone), *argv],  # noqa: S607
            capture_output=True,
            check=True,
        ).stdout

    project = tomllib.loads(show("show", f"{commit}:{folder}/pyproject.toml").decode())["project"]
    listed = []
    for name in show("ls-tree", "-r", "--name-only", commit, f"{folder}/src/").decode().split():
        target = site / name.removeprefix(f"{folder}/src/")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(show("show", f"{commit}:{name}"))
        listed.append(target)
    info = site / f"{re.sub('[-_.]+', '_', package)}-{project['version']}.dist-info"
    info.mkdir(parents=True)
    points = "".join(
        f"[{group}]\n" + "".join(f"{name} = {value}\n" for name, value in found.items())
        for group, found in project["entry-points"].items()
    )
    texts = {
        "METADATA": f"Metadata-Version: 2.1\nName: {package}\nVersion: {project['version']}\n",
        "entry_points.txt": points,
        "direct_url.json": json.dumps(
            {
                "url": next(iter(install_proof.official_repositories())),
                "vcs_info": {"vcs": "git", "commit_id": commit},
                "subdirectory": folder,
            }
        ),
    }
    for name, text in texts.items():
        (info / name).write_text(text, encoding="utf-8")
        listed.append(info / name)
    rows = []
    for path in listed:
        digest = base64.urlsafe_b64encode(hashlib.sha256(path.read_bytes()).digest())
        rows.append(f"{path.relative_to(site).as_posix()},sha256={digest.rstrip(b'=').decode()},1")
    (info / "RECORD").write_text(
        "\n".join([*rows, f"{info.name}/RECORD,,"]) + "\n", encoding="utf-8"
    )


async def _same_day(desk: Desk, old: Path, mocks: Mapping[str, Any]) -> None:
    """Give the stand-ins the day of the old home: the same orders at the same times, and the same
    fills, sent from another home. Each id must reach the venue in the form the old version gave."""
    async with desk.service() as service:
        for name in IDS:
            stored = FileStore(old / "connectors").load(name, "desk")
            assert stored is not None
            keys, currency = dict(stored.fields), stored.caps_currency
            cap = str(stored.max_order_value)
            service.add_account(f"{name}:desk", fields=keys)
            await service.auth(f"{name}:desk", keys)
            if is_coded(name):
                await service.auth(f"{name}:desk", {"otp_type": "email_otp"})
                code = {"otp_type": "email_otp", "passcode": "123456"}
                await service.auth(f"{name}:desk", code)
            service.enable_live(f"{name}:desk", max_order_value=cap, caps_currency=currency)
        for name in IDS:
            for sent in lines(old, name, "sends"):
                desk.clock.now = datetime.fromisoformat(sent["at"])
                got = await service.submit(f"{name}:desk", sent["request"], dry_run=False)
                known = GOLDEN["orders"][name][sent["client_order_id"]]
                assert got["ack"]["venue_order_id"] == known["number"]
                assert known["sent_as"] is None or known["sent_as"] in str(mocks[name]._orders)
        for name in IDS:
            for fill in lines(old, name, "fills"):
                number = GOLDEN["orders"][name][fill["client_order_id"]]["number"]
                desk.clock.now = datetime.fromisoformat(fill["at"])
                if is_coded(name):
                    mocks[name].fill(number)
                else:
                    mocks[name].fill_one([fill["client_order_id"]])


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    no_sockets(monkeypatch)
    return write_home(tmp_path / "home")


@pytest.fixture(
    params=[
        "doubles",
        pytest.param(
            "released",
            marks=pytest.mark.skipif(
                COMMUNITY_VAR not in os.environ, reason=f"{COMMUNITY_VAR} names no clone"
            ),
        ),
    ]
)
def desk(
    request: pytest.FixtureRequest, home: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[Desk]:
    """The home with the plugin of each account installed."""
    build = _doubles if request.param == "doubles" else _released
    yield build(monkeypatch, home)
    registry.clear()


@pytest.fixture
def bare(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """A core without any plugin."""
    monkeypatch.setattr(registry, "_entry_points", lambda: [])
    registry.clear()
    yield
    registry.clear()


async def attempt(call: Awaitable[Any]) -> Any:
    """The answer, or the error."""
    try:
        return await call
    except VectorTradingError as error:
        return error


# ------------------------------------------------------------------------------ without a plugin


def test_opening_and_listing_the_home_writes_nothing(home: Path, bare: None) -> None:
    before = digests(home)
    assert set(before) == set(GOLDEN["files"])
    service = ConnectorService(home, clock=Clock(LATER))
    rows = {row["connector"]: row for row in service.accounts()}
    assert set(rows) == set(IDS)
    assert {name: rows[name]["max_order_value"] for name in CAPS} == CAPS
    assert [name for name in IDS if rows[name]["halted"]] == ["okx-sandbox"]
    assert all(rows[name]["unavailable"] is not None for name in IDS)
    assert digests(home) == before


def test_the_list_names_the_plugin_of_each_account(
    home: Path, bare: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    before = digests(home)
    monkeypatch.setenv("VT_HOME", str(home))
    done = CliRunner().invoke(app, ["connectors", "accounts", "--home", str(home)])
    assert done.exit_code == 0, done.output
    for name in IDS:
        assert re.search(rf"^{name}:desk +SANDBOX +no ", done.stdout, re.MULTILINE), done.stdout
        assert f"Install the plugin '{ORDER_ROWS[name].package}'" in done.stdout
    after = digests(home)
    assert {name: after[name] for name in before} == before
    assert not [name for name in set(after) - set(before) if name.startswith("connectors/")]


CALLS: dict[str, Callable[[ConnectorService, str, str], Awaitable[Any]]] = {
    "submit": lambda s, t, n: s.submit(t, order(n, "new-1"), dry_run=False),
    "a dry run": lambda s, t, n: s.submit(t, order(n, "new-1")),
    "a repeat": lambda s, t, n: s.submit(t, order(n, "a-1"), dry_run=False),
    "cancel": lambda s, t, n: s.cancel(t, "a-1"),
    "sign-in": lambda s, t, n: s.auth(t, {}),
    "account": lambda s, t, n: s.account_snapshot(t),
    "open orders": lambda s, t, n: s.open_orders(t),
    "fills": lambda s, t, n: s.fills(t),
    "instruments": lambda s, t, n: s.instruments(t),
    "find": lambda s, t, n: s.find_order(t, "a-1"),
    "doctor": lambda s, t, n: s.doctor(t),
}


@pytest.mark.parametrize("name", IDS)
def test_without_its_plugin_every_call_names_it_and_sends_nothing(
    home: Path, bare: None, name: str
) -> None:
    wire, before = Recording(), digests(home)
    plugin = str(ORDER_ROWS[name].package).replace(".", "/", 1)

    async def ask() -> dict[str, Any]:
        async with ConnectorService(home, clock=Clock(LATER), demo_transport=wire) as service:
            return {
                what: await attempt(call(service, f"{name}:desk", name))
                for what, call in CALLS.items()
            }

    for what, error in asyncio.run(ask()).items():
        assert isinstance(error, ConnectorError), (what, error)
        text = str(plugin_starter.connector_error(error))
        assert text == (
            f"The connector '{name}' is in the plugin '{plugin}'. Run: vth plugins install {plugin}"
        ), what
    assert wire.requests == []
    kept = digests(home)
    # A refused order is written down, as a refused order always was; nothing else changes.
    assert {path for path in kept if kept[path] != before.get(path)} <= {
        f"connectors/{name.replace('-', '%2D')}-desk.orders.jsonl"
    }


# -------------------------------------------------------------------------------- with the plugins


def test_the_accounts_work_without_a_new_sign_in(desk: Desk) -> None:
    async def read() -> dict[str, Any]:
        async with desk.service() as service:
            return {
                name: (
                    service.get_account(f"{name}:desk")["unavailable"],
                    await service.account_snapshot(f"{name}:desk"),
                    await service.open_orders(f"{name}:desk"),
                )
                for name in IDS
            }

    for name, (unavailable, snapshot, orders) in asyncio.run(read()).items():
        assert unavailable is None
        assert Decimal(snapshot["equity"]) > 0
        filled = {fill["client_order_id"] for fill in lines(desk.home, name, "fills")}
        assert {row["client_order_id"] for row in orders} == set(GOLDEN["orders"][name]) - filled
    assert {method for method, _, _ in desk.log} == {"GET"}


def test_an_id_that_was_sent_before_is_a_duplicate_and_sends_nothing(desk: Desk) -> None:
    async def repeat() -> list[Any]:
        async with desk.service() as service:
            service.resume("okx-sandbox:desk")
            return [
                await service.submit(f"{name}:desk", order(name, sent), dry_run=False)
                for name in IDS
                for sent in GOLDEN["orders"][name]
            ]

    answers = asyncio.run(repeat())
    assert [answer["ack"]["duplicate"] for answer in answers] == [True] * 15
    assert desk.writes == 0


def test_a_halted_account_stays_halted_until_a_person_resumes_it(desk: Desk) -> None:
    target = "okx-sandbox:desk"

    async def send(service: ConnectorService) -> Any:
        return await attempt(service.submit(target, order("okx-sandbox", "new-1"), dry_run=False))

    async def run() -> None:
        async with desk.service() as service:
            assert service.halted(target)
            assert getattr(await send(service), "code", None) == "CONNECTOR_HALTED"
            assert desk.writes == 0
            service.resume(target)
            assert (await send(service))["ack"]["duplicate"] is False
            assert desk.writes == 1

    asyncio.run(run())


def test_the_limit_of_the_day_counts_the_orders_sent_before(desk: Desk) -> None:
    async def send(name: str, *ids: str) -> list[Any]:
        async with desk.service() as service:
            return [
                await attempt(service.submit(f"{name}:desk", order(name, sent), dry_run=False))
                for sent in ids
            ]

    (sixth,) = asyncio.run(send("binance-demo", "new-1"))  # 5 of 5 were sent
    assert (sixth.code, desk.writes) == ("ORDER_CONSTRAINT", 0)
    fifth, sixth = asyncio.run(send("binance-sandbox", "new-1", "new-2"))  # 4 of 5 were
    assert fifth["ack"]["duplicate"] is False
    assert (sixth.code, desk.writes) == ("ORDER_CONSTRAINT", 1)


def test_a_fill_that_was_read_before_is_counted_once(desk: Desk) -> None:
    before = {name: lines(desk.home, name, "fills") for name in IDS}
    assert sum(len(found) for found in before.values()) == 3

    async def read() -> None:
        async with desk.service() as service:
            for name in IDS:
                for _ in range(2):
                    page = await service.fills(f"{name}:desk")
                    old = [fill["fill_id"] for fill in before[name]]
                    assert [fill["fill_id"] for fill in page["fills"]] == old

    asyncio.run(read())
    assert {name: lines(desk.home, name, "fills") for name in IDS} == before


def test_an_order_of_the_old_version_is_cancelled_once(desk: Desk) -> None:
    async def cancel() -> None:
        async with desk.service() as service:
            for name in ("binance-demo", "bybit-sandbox", "dnse-sandbox"):
                sent = list(GOLDEN["orders"][name])[-1]
                await service.cancel(f"{name}:desk", sent)
                left = await service.open_orders(f"{name}:desk")
                assert sent not in {row["client_order_id"] for row in left}

    asyncio.run(cancel())
    assert desk.writes == 3


# --------------------------------------------------------------------------------- a schedule


def run_schedule(home: Path, environ: Mapping[str, str]) -> tuple[Any, str]:
    """Run the schedule ``father/daily`` once: its exit code and its log."""
    commands = CommandRunner(home, lambda: LATER, environ=environ)
    runner = Runner(home, lambda: LATER, commands=commands)
    asked = RunRequest(home=home, bot_id="father", schedule_id="daily", trigger="manual",
                       actor="user", due_at=None)  # fmt: skip
    claim = runner.claim("father", 1)
    final = runner.finish(asked, claim, runner.start(asked, claim))
    log = run_log_file(bots_root(home), "father", final["run_id"]).read_text(encoding="utf-8")
    return final["exit_code"], log


@pytest.mark.skipif(os.name != "posix", reason="a command of a schedule runs as a POSIX program")
def test_a_schedule_waits_for_the_plugin_and_then_runs(
    home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A real program, started by the schedule: before the plugin is installed and after it."""
    BotStore(home, lambda: LATER).ensure_father()
    CommandRegistry(home, lambda: LATER).register(
        "father", "read", program=str(Path(sys.executable).parent / "vth"),
        args=["connectors", "account", "bybit-sandbox:desk", "--json"],
        env=["VT_HOME", "PYTHONPATH"],
    )  # fmt: skip
    ScheduleStore(home, lambda: LATER).add(
        "father", "daily", kind="command", command="read", trigger=TriggerInput(cron="0 1 * * *")
    )
    environ = {"PATH": os.environ["PATH"], "HOME": str(tmp_path), "VT_HOME": str(home)}
    code, log = run_schedule(home, environ)
    assert code == 1
    assert "Run: vth plugins install equitysi/bybit-sandbox" in log

    venue, wire = Exchange(), tmp_path / "wire.txt"
    stored = FileStore(home / "connectors").load("bybit-sandbox", "desk")
    assert stored is not None
    venue.key = stored.fields["api_key"]
    venue.save(tmp_path / "book.json")
    path = venue_double.write_site(tmp_path / "site", tmp_path / "book.json", wire, "bybit-sandbox")
    code, log = run_schedule(home, {**environ, "PYTHONPATH": path})
    assert code == 0, log
    assert '"key":"bybit-sandbox:desk"' in log
    assert {line.split()[0] for line in wire.read_text(encoding="utf-8").splitlines()} == {"GET"}


# ------------------------------------------------------------------------- the old live package


@pytest.mark.parametrize("version", ["0.1.0", "0.1.1", "0.1.2"])
def test_an_old_live_package_is_named_and_the_rest_loads(
    home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, version: str
) -> None:
    """``add_account`` and the reads go on with every other plugin."""
    venue_double.serve(monkeypatch, *(venue_class(name) for name in IDS))
    others = registry._entry_points()
    body = "from vector_trading.connectors.venues.a_venue.base import Gone\n"
    live = InstalledPackage(tmp_path / "live", "vector-trading-connectors", "binance", body=body)
    text = (live.info / "METADATA").read_text(encoding="utf-8")
    (live.info / "METADATA").write_text(text.replace("Version: 1.0.0", f"Version: {version}"))
    monkeypatch.syspath_prepend(str(live.site))
    monkeypatch.setattr(registry, "_entry_points", lambda: [live.entry(), *others])
    registry.clear()
    done = CliRunner().invoke(app, ["connectors", "list", "--home", str(home)])
    assert done.exit_code == 0, done.output
    assert (
        f"vector-trading-connectors {version} needs 0.2.0 or later with this vth. "
        "Run: vth plugins update equitysi/connectors"
    ) in done.stdout
    rows = {row["id"]: row for row in registry.describe_all()}
    assert [name for name in IDS if rows[name]["installed"]] == list(IDS)
    assert rows["binance"]["installed"] is False
    registry.clear()


# --------------------------------------------------------------------------------- the core itself


def test_the_core_has_no_venue_code() -> None:
    """Of the connector folder only the demo list, and a text of the service that names it, hold a
    host of a venue."""
    folder = REPO / "vector_trading" / "connectors"
    kept = {path.name for path in (folder / "venues").iterdir() if path.name != "__pycache__"}
    assert kept == {"__init__.py", "fence.py", "table.py", "split.py"}
    host = re.compile(r"(binance|okx|bybit|dnse)\.(com|vision)")
    named = {
        path.relative_to(folder).as_posix()
        for path in folder.rglob("*.py")
        if host.search(path.read_text(encoding="utf-8"))
    }
    assert named == {"demo_guard.py", "service.py"}


def test_the_bundle_holds_the_official_plugins_the_core_does_not_have() -> None:
    """The two sandboxes, the four market-data sources, the five market profiles, the three
    execution algorithms and the nine chat harnesses of the group ``chat``, each at the version and
    the commit that the plugin catalog lists for it."""
    rows = json.loads((REPO / "scripts" / "bundled_plugins.json").read_text(encoding="utf-8"))
    released = "72a84b7dd9a26cf4818cad85af6c44915313a8e6"
    harnesses = {
        "equitysi": "00f431940705bee0971d88c29de8dd2c83bb6a44",
        "kimnt93": "a8cb133515efe660abe939e11f2cc3b9d69fbab2",
    }
    chat = [row.plugin for row in plugin_starter.rows() if row.group == "chat"]
    assert (len(chat), chat[-1]) == (9, "kimnt93/qwen-code")
    assert [(row["id"], row["version"], row["commit"]) for row in rows] == [
        ("equitysi/dnse-sandbox", "2.0.5", "7c60a99211414db24aec4474e201cc6dc8892006"),
        ("equitysi/binance-demo", "0.1.0", "effd4b284edb5ffa1bf4111c0af71c97a664c4d0"),
        ("equitysi/binance-market-data", "0.1.0", released),
        ("equitysi/dnse-market-data", "0.1.0", released),
        ("equitysi/yahoo-market-data", "0.1.0", released),
        ("equitysi/tradingview-market-data", "0.1.0", released),
        ("equitysi/binance-perp", "1.1.0", released),
        ("equitysi/vn-futures-vn30", "1.2.0", "d925d56ca91b835d6b38488b1cbcbdd77b3b4d8b"),
        ("equitysi/vn-stock-hose", "1.1.0", released),
        ("equitysi/vn-stock-hnx", "1.1.0", released),
        ("equitysi/vn-stock-upcom", "1.1.0", released),
        ("equitysi/twap", "1.0.1", "9402374617fafd30c06d76b78acaa00b9c339bf3"),
        ("equitysi/vwap", "1.0.1", "7d3377e9689b0550c647a39fa67565854dc3ad70"),
        ("equitysi/best-bid-ask", "1.0.0", "50e627a125821367ec9078e658cae1374cc5322b"),
        *((plugin, "1.0.0", harnesses[plugin.partition("/")[0]]) for plugin in chat[:-1]),
        ("kimnt93/qwen-code", "1.1.0", "9dbffd00d692e729cd08995a862b1b1ba145b028"),
    ]
