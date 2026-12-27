"""The rules of FINAL-5501 on the real code: the core decides who may order.

``ORD-R1`` to ``ORD-R5`` and ``ORD-R9``, ``ORD-R10`` run a real ``ConnectorService`` over a connector
that sends one HTTP request per operation; what would leave is counted below ``httpx``, and no test
opens a socket. ``ORD-R6`` judges packages in the layout ``pip`` leaves on disk. ``ORD-R7`` and
``ORD-R8`` ask the transport the core gives every connector. ``ORD-R11`` loads drawn sets of plugins.
Each expected answer is worked out here from the drawn case, never by the code that is tested.

Three tests take nearly all the time of the gate's 100,000 cases: the drawn one of ``ORD-R1``, of
``ORD-R5`` and of ``ORD-R6``. An xdist worker holds the test it runs and the next one, so two of them
in a row run one after the other while the other workers stand idle: keep short tests between them.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import os
import shutil
import tempfile
from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from typing import Any, NamedTuple

import httpx
import pytest
from python.order_double import (
    COMMIT,
    LIMIT_BUY,
    REPOSITORY,
    T0,
    InstalledPackage,
    OrderDouble,
    Recording,
    order_double,
    stored_account,
)

from logic.caps_cases import MEMORY
from logic.every import Drawn, drawn, every
from vector_trading.connectors import demo_guard, discovery, install_proof, registry
from vector_trading.connectors.credentials import MemoryStore
from vector_trading.connectors.errors import AccountHalted, ConnectorError
from vector_trading.connectors.fake import FakeConnector
from vector_trading.connectors.models import Environment
from vector_trading.connectors.service import ConnectorService

SANDBOX, LIVE = Environment.SANDBOX, Environment.LIVE
#: The rule's own copy of the table: id -> (environment, right, the host of a "demo" row).
DEMO = {
    "binance-demo": "demo-api.binance.com",
    "binance-sandbox": "testnet.binance.vision",
    "dnse-sandbox": "sb-openapi.dnse.com.vn",
    "dnse-lightspeed-api-v2-sandbox": "sb-openapi.dnse.com.vn",
}
AFTER_ENABLE = {
    "okx-sandbox": SANDBOX,
    "bybit-sandbox": SANDBOX,
    "binance": LIVE,
    "okx": LIVE,
    "bybit": LIVE,
    "dnse": LIVE,
    "ssi": LIVE,
    "equitysi-demo-connector": LIVE,
}
MAY = {**dict.fromkeys(DEMO, SANDBOX), **AFTER_ENABLE}
NEVER = (
    "dnse-lightspeed-api-v2",
    "binance-live",
    "ssi-sandbox",
    "dnse-sandbox-2",
    "okx-demo",
    "another-venue",
    "vector-trading-connectors",
)
CALLS = ("submit", "cancel", "enable")
HOST = "api.example.com"


def proved(connector_id: str, cls: type) -> str | None:
    return None


@pytest.fixture(scope="module", autouse=True)
def _no_disk_wait() -> Iterator[None]:
    """No rule here is about a crash, so a file need not reach the disk: half the time of a case."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(os, "fsync", lambda number: None)
        yield


@contextmanager
def folder() -> Iterator[Path]:
    path = Path(tempfile.mkdtemp(prefix="ord-", dir=MEMORY))
    try:
        yield path
    finally:
        shutil.rmtree(path, ignore_errors=True)


def double(connector_id: str, environment: Environment, **attributes: Any) -> type[OrderDouble]:
    values = {"host": DEMO.get(connector_id, HOST), "in_memory": True, **attributes}
    return order_double(connector_id, environment, **values)


class Outcome(NamedTuple):
    """What one call did: its refusal, the requests of the call, and the stored switch."""

    refused: ConnectorError | None
    requests: list[tuple[str, str]]
    live_enabled: bool

    @property
    def writes(self) -> list[str]:
        return [method for method, _ in self.requests if method != "GET"]


def service_on(
    home: Path,
    store: MemoryStore,
    cls: type[OrderDouble],
    *,
    proof: Callable[[str, type], str | None] = proved,
    demo_only: bool = False,
) -> ConnectorService:
    """The real service with this one connector, on its recording transport."""
    return ConnectorService(
        home,
        store=store,
        clock=lambda: T0,
        monotonic=lambda: 0.0,
        connectors={cls.id: cls},
        demo_only=demo_only,
        demo_transport=cls.network,
        order_proof=proof,
    )


def call_service(
    cls: type[OrderDouble],
    environment: Environment,
    call: str,
    *,
    proof: Callable[[str, type], str | None] = proved,
    demo_only: bool = False,
    signed_in: bool = False,
    order: dict[str, str] | None = None,
    before: Callable[[ConnectorService, str], None] | None = None,
    **account: Any,
) -> Outcome:
    """One call on a new home with one stored account; ``signed_in`` opens the account first."""
    target = f"{cls.id}:main"

    async def run(home: Path) -> Outcome:
        store = MemoryStore()
        store.save(stored_account(cls.id, environment, **account))
        refused: ConnectorError | None = None
        async with service_on(home, store, cls, proof=proof, demo_only=demo_only) as service:
            if signed_in:
                await service.auth(target)
            cls.network.requests.clear()
            if before is not None:
                before(service, target)
            try:
                if call == "submit":
                    await service.submit(target, order or LIMIT_BUY, dry_run=False)
                elif call == "cancel":
                    await service.cancel(target, "right-1")
                else:
                    service.enable_live(target, max_order_value="100", caps_currency="USDT")
            except ConnectorError as error:
                refused = error
            document = store.load(cls.id, "main")
            assert document is not None
            return Outcome(refused, list(cls.network.requests), document.live_enabled)

    with folder() as home:
        return RUN(run(home))


def is_order_right(error: ConnectorError | None) -> bool:
    return (
        isinstance(error, AccountHalted)
        and error.details.get("reason") == "orders_refused"
        and error.details.get("guard") == "order_right"
    )


# ------------------------------------------------------------------------------- ORD-R1 to ORD-R3


@pytest.mark.parametrize("connector_id", list(MAY))
def test_ord_r1_submit_reaches_the_venue_for_an_id_of_the_table(connector_id: str) -> None:
    done = call_service(
        double(connector_id, MAY[connector_id]), MAY[connector_id], "submit", signed_in=True
    )
    assert done.refused is None and done.writes == ["POST"]


@pytest.mark.parametrize("connector_id", list(MAY))
def test_ord_r2_cancel_reaches_the_venue_for_an_id_of_the_table(connector_id: str) -> None:
    async def order_first(self: OrderDouble, client_order_id: str) -> None:
        await self._send("DELETE", f"/orders/{client_order_id}")

    cls = double(connector_id, MAY[connector_id], cancel=order_first)
    done = call_service(cls, MAY[connector_id], "cancel", signed_in=True)
    assert done.refused is None and done.writes == ["DELETE"]


class Asked(NamedTuple):
    """A call on an account whose class would send, and whose document passes every other check."""

    connector_id: str
    environment: Environment
    call: str
    demo_only: bool
    live_enabled: bool
    supports_orders: bool
    host: str
    signed_in: bool


def asked(draw: Drawn) -> Asked:
    made = "".join(draw.choice("abdeknosx-2") for _ in range(draw.randint(3, 9))).strip("-")
    known = draw.choice(list(MAY))
    names = (*NEVER, f"{known}-{draw.randint(2, 9)}", f"my-{known}", f"x{made}")
    return Asked(
        draw.choice(names),
        draw.choice((SANDBOX, LIVE)),
        draw.choice(("submit", "cancel")),
        draw.choice((False, True)),
        draw.choice((True, False)),
        draw.choice((True, False)),
        draw.choice((HOST, *DEMO.values())),
        draw.choice((False, False, True)),
    )


@every(
    drawn(asked),
    Asked("dnse-lightspeed-api-v2", LIVE, "submit", False, True, True, "openapi.dnse.com.vn", True),
    Asked("dnse-lightspeed-api-v2", LIVE, "cancel", False, True, True, "openapi.dnse.com.vn", True),
)
def test_ord_r1_r2_an_id_without_a_row_sends_no_order_and_no_cancel(case: Asked) -> None:
    assert case.connector_id not in MAY
    capabilities = replace(
        FakeConnector.capabilities,
        environments=(case.environment,),
        supports_orders=case.supports_orders,
    )
    cls = double(case.connector_id, case.environment, host=case.host, capabilities=capabilities)
    done = call_service(
        cls,
        case.environment,
        case.call,
        demo_only=case.demo_only,
        signed_in=case.signed_in and not case.demo_only,
        live_enabled=case.live_enabled,
    )
    assert is_order_right(done.refused), case
    assert done.requests == [], case


@pytest.mark.parametrize("connector_id", [*MAY, *NEVER])
def test_ord_r3_only_an_id_of_the_table_is_enabled(connector_id: str) -> None:
    environment = MAY.get(connector_id, LIVE)
    cls = double(connector_id, environment)
    done = call_service(cls, environment, "enable", live_enabled=False)
    may = connector_id in MAY
    assert done.live_enabled is may
    assert is_order_right(done.refused) is not may
    assert done.requests == [] and cls.built == []


# ------------------------------------------------------------------------------------------ ORD-R4


@pytest.mark.parametrize("demo_only", [False, True], ids=["mode-off", "mode-on"])
@pytest.mark.parametrize("call", CALLS)
@pytest.mark.parametrize("connector_id", list(DEMO))
def test_ord_r4_a_demo_row_goes_to_its_demo_endpoint_only(
    connector_id: str, call: str, demo_only: bool
) -> None:
    for host, environment in (
        ("api.binance.com", SANDBOX),
        ("openapi.dnse.com.vn", SANDBOX),
        (DEMO[connector_id] + ".example.com", SANDBOX),
        (DEMO[connector_id], LIVE),
    ):
        cls = double(connector_id, environment, host=host)
        done = call_service(cls, environment, call, demo_only=demo_only, live_enabled=False)
        assert isinstance(done.refused, AccountHalted), (host, environment)
        assert done.refused.details["guard"] == "demo_endpoint"
        assert done.requests == [] and done.live_enabled is False
    if call == "submit":
        cls = double(connector_id, SANDBOX)
        done = call_service(cls, SANDBOX, call, demo_only=demo_only, signed_in=True)
        assert done.refused is None and done.writes == ["POST"]


# ------------------------------------------------------------------------------------------ ORD-R5


class Valued(NamedTuple):
    """An order worth ``units`` x ``price``, in hundredths of a coin, under a cap in cents."""

    connector_id: str
    enabled: bool
    units: int
    price: int
    cap_cents: int


def valued(draw: Drawn) -> Valued:
    units, price = draw.randint(1, 40), draw.randint(2_000, 60_000)
    worth = units * price  # cents: units / 100 x price
    near = worth + draw.choice((-1, 0, 1, -draw.randint(1, worth), draw.randint(1, worth)))
    return Valued(
        draw.choice(list(AFTER_ENABLE)),
        draw.choice((True, True, True, False)),
        units,
        price,
        max(1, near),
    )


class _Accounts:
    """A signed-in account of each "after enable" row, for ``ORDERS`` orders in a row. A new home and
    sign-in for every order takes three times as long, a longer history takes longer to read, and
    neither checks more."""

    ORDERS = 6

    def __init__(self) -> None:
        self.open: dict[str, tuple[ConnectorService, type[OrderDouble], Path, int]] = {}

    def order(self, case: Valued) -> tuple[ConnectorError | None, list[str]]:
        """Send the order of ``case`` with its switch and its cap; the refusal, and what was written
        to the venue."""
        environment = AFTER_ENABLE[case.connector_id]
        service, cls, home, count = self.open.get(case.connector_id) or self._new(case)
        account = {"live_enabled": case.enabled, "max_order_value": Decimal(case.cap_cents) / 100}
        service.store.save(stored_account(case.connector_id, environment, **account))
        cls.network.requests.clear()
        order = {
            **LIMIT_BUY,
            "client_order_id": f"right-{count}",
            "qty": str(Decimal(case.units) / 100),
            "limit_price": str(case.price),
        }
        refused: ConnectorError | None = None
        try:
            RUN(service.submit(f"{case.connector_id}:main", order, dry_run=False))
        except ConnectorError as error:
            refused = error
        writes = [method for method, _ in cls.network.writes]
        self.open[case.connector_id] = (service, cls, home, count + 1)
        if count + 1 == self.ORDERS:
            self._drop(case.connector_id)
        return refused, writes

    def _new(self, case: Valued) -> tuple[ConnectorService, type[OrderDouble], Path, int]:
        environment = AFTER_ENABLE[case.connector_id]
        cls = double(case.connector_id, environment)
        home = Path(tempfile.mkdtemp(prefix="ord-r5-", dir=MEMORY))
        store = MemoryStore()
        store.save(stored_account(case.connector_id, environment))
        service = service_on(home, store, cls)
        RUN(service.auth(f"{case.connector_id}:main"))
        return service, cls, home, 0

    def _drop(self, connector_id: str) -> None:
        service, _, home, _ = self.open.pop(connector_id)
        RUN(service.aclose())
        shutil.rmtree(home, ignore_errors=True)

    def close(self) -> None:
        for connector_id in list(self.open):
            self._drop(connector_id)


ACCOUNTS: list[_Accounts] = []


@pytest.fixture
def _accounts() -> Iterator[None]:
    ACCOUNTS.append(_Accounts())
    yield
    ACCOUNTS.pop().close()


@pytest.mark.usefixtures("_accounts")
@every(
    drawn(valued),
    Valued("okx-sandbox", True, 1, 10_000, 10_000),
    Valued("okx-sandbox", True, 1, 10_001, 10_000),
    Valued("okx-sandbox", False, 1, 10_000, 10_000),
)
def test_ord_r5_after_enable_an_order_needs_the_switch_and_the_cap(case: Valued) -> None:
    refused, writes = ACCOUNTS[0].order(case)
    may = case.enabled and case.units * case.price <= case.cap_cents
    assert writes == (["POST"] if may else []), (case, refused)
    assert (refused is None) is may, case


# ------------------------------------------------------------------------------------------ ORD-R6


class Shipped(NamedTuple):
    """An install of the row's package: its source, and what became of one of its 12 files."""

    url: str
    commit: str
    owner: str
    change: str
    file: int
    at: int


OTHER_COMMIT = "f" * 40


def shipped(draw: Drawn) -> Shipped:
    return Shipped(
        draw.choice((REPOSITORY, REPOSITORY, REPOSITORY, f"{REPOSITORY}-2", "file:///work/plugin")),
        draw.choice((COMMIT, COMMIT, COMMIT, OTHER_COMMIT, COMMIT[:-1], "main")),
        draw.choice(("equitysi.dnse-sandbox",) * 4 + ("someone.dnse-sandbox",)),
        draw.choice(("none", "none", "edit", "delete", "add")),
        draw.randint(0, 11),
        draw.randint(0, 10_000),
    )


class _Installs:
    """One package for every case: it is put back as it was after each of them. A case ships two of its
    files anew, so only their lines of ``RECORD`` are worked out again."""

    def __init__(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="ord-r6-", dir=MEMORY))
        self.package = InstalledPackage(self.root / "site")
        self.patch = pytest.MonkeyPatch()
        self.cls = self.package.load(self.patch)
        self.files = self.package.files
        self.metadata = (self.package.info / "METADATA").read_text(encoding="utf-8")
        whole = (self.package.info / "RECORD").read_text(encoding="utf-8")
        self.record = {line.partition(",")[0]: line for line in whole.splitlines()}
        self._ship("METADATA", self.metadata)
        assert "\n".join(self.record.values()) + "\n" == whole, "RECORD is not as pip writes it"

    def _ship(self, name: str, text: str) -> None:
        """Write a file of the package's ``.dist-info`` and its line of ``RECORD``."""
        content, path = text.encode(), self.package.info / name
        path.write_bytes(content)
        digest = base64.urlsafe_b64encode(hashlib.sha256(content).digest()).rstrip(b"=").decode()
        name = f"{self.package.info.name}/{name}"
        self.record[name] = f"{name},sha256={digest},{len(content)}"

    def problem(self, case: Shipped) -> str | None:
        package = self.package
        source = {"url": case.url, "vcs_info": {"vcs": "git", "commit_id": case.commit}}
        text = self.metadata.replace("equitysi.dnse-sandbox", case.owner)
        self._ship("METADATA", text)
        self._ship("direct_url.json", json.dumps(source))
        record = "\n".join(self.record.values()) + "\n"
        (package.info / "RECORD").write_text(record, encoding="utf-8")
        # The origin is what discovery notes when it loads this install.
        digest = install_proof._record_digest(next(iter(self._dists())))
        install_proof._ORIGINS[self.cls] = install_proof.Origin(case.owner, digest or "")
        path = self.files[case.file]
        before = path.read_bytes()
        extra = package.folder / f"extra_{case.at}.py"
        if case.change == "edit":
            at = case.at % len(before)
            path.write_bytes(before[:at] + bytes([before[at] ^ 1]) + before[at + 1 :])
        elif case.change == "delete":
            path.unlink()
        elif case.change == "add":
            extra.write_text("N = 1\n", encoding="utf-8")
        try:
            return install_proof.problem(
                self.cls, "equitysi.dnse-sandbox", lambda name: {COMMIT: None}
            )
        finally:
            path.write_bytes(before)
            extra.unlink(missing_ok=True)

    def _dists(self) -> Iterator[Any]:
        return iter(install_proof.metadata.distributions(path=[str(self.package.site)]))

    def close(self) -> None:
        self.patch.undo()
        shutil.rmtree(self.root, ignore_errors=True)


@pytest.fixture
def _installs() -> Iterator[None]:
    INSTALLS.append(_Installs())
    yield
    INSTALLS.pop().close()


INSTALLS: list[_Installs] = []


@pytest.mark.parametrize("call", CALLS)
@pytest.mark.parametrize("change", ["none", "commit", "folder", "file"])
def test_ord_r6_a_package_that_is_not_proved_sends_nothing(change: str, call: str) -> None:
    """The proof and the service together, on a package of the core's own DNSE sandbox class."""
    with folder() as root, pytest.MonkeyPatch.context() as patch:
        package = InstalledPackage(root / "site")
        if change == "commit":
            vcs = {"vcs": "git", "commit_id": OTHER_COMMIT}
            package.source({"url": REPOSITORY, "vcs_info": vcs})
        elif change == "folder":
            package.source({"url": "file:///work/plugin", "dir_info": {"editable": True}})
        loaded: Any = package.load(patch)
        loaded.network = Recording()
        if change == "file":
            (package.folder / "part_3.py").write_text("N = 30\n", encoding="utf-8")

        def proof(connector_id: str, cls: type) -> str | None:
            name = demo_guard.ORDER_ROWS[connector_id].package
            assert name is not None
            return install_proof.problem(cls, name, lambda _: {COMMIT: None})

        done = call_service(loaded, SANDBOX, call, proof=proof, live_enabled=False)
    whole = change == "none"
    assert is_order_right(done.refused) is not whole, done.refused
    assert done.live_enabled is (whole and call == "enable")
    if not whole:
        assert done.requests == []


@pytest.mark.usefixtures("_installs")
@every(
    drawn(shipped),
    Shipped(REPOSITORY, COMMIT, "equitysi.dnse-sandbox", "none", 0, 0),
    Shipped("file:///work/plugin", COMMIT, "equitysi.dnse-sandbox", "none", 0, 0),
    Shipped(REPOSITORY, OTHER_COMMIT, "equitysi.dnse-sandbox", "none", 0, 0),
    Shipped(REPOSITORY, COMMIT, "equitysi.dnse-sandbox", "edit", 5, 1),
)
def test_ord_r6_only_the_whole_official_package_is_proved(case: Shipped) -> None:
    whole = Shipped(REPOSITORY, COMMIT, "equitysi.dnse-sandbox", "none", case.file, case.at)
    problem = INSTALLS[0].problem(case)
    assert (problem is None) is (case == whole), (case, problem)


# -------------------------------------------------------------------------------- ORD-R7 and ORD-R8


class Sent(NamedTuple):
    """One request of a connector on the core's client."""

    method: str
    scheme: str
    user: str
    host: str
    port: str
    path: str


HOSTS = ("api.example.com", "data.example.com")
OTHER_HOSTS = (
    "api.example.com.",
    "api.example.com.example.org",
    "example.com",
    "xapi.example.com",
    "127.0.0.1",
    "localhost",
    "[::1]",
    "other.example.com",
)


def sent(draw: Drawn) -> Sent:
    return Sent(
        draw.choice(("GET", "GET", "GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS")),
        draw.choice(("https", "https", "https", "https", "http")),
        draw.choice(("", "", "", "", "user@", "user:word@")),
        draw.choice((*HOSTS, *HOSTS, *HOSTS, "API.example.com", *OTHER_HOSTS)),
        draw.choice(("", "", "", ":443", ":80", ":8443")),
        draw.choice(("/accounts", "/orders?x=https://api.example.com", "/", "/@api.example.com")),
    )


def goes_to_a_host(case: Sent) -> bool:
    return (
        case.scheme == "https"
        and not case.user
        and case.port in ("", ":443")
        and case.host.lower() in HOSTS
    )


def through_client(case: Sent, *, writes: bool, network: Recording, follow: bool = False) -> bool:
    """Whether the core's client let the request through."""
    rule = demo_guard.ClientRule(HOSTS, writes=writes)
    url = f"{case.scheme}://{case.user}{case.host}{case.port}{case.path}"

    async def run() -> bool:
        async with demo_guard.account_client("a-venue", rule, None, network) as client:
            try:
                await client.request(case.method, url, follow_redirects=follow)
            except AccountHalted:
                return False
            return True

    return RUN(run())


def RUN(work: Awaitable[Any]) -> Any:
    if not LOOPS:
        LOOPS.append(asyncio.new_event_loop())
    return LOOPS[0].run_until_complete(work)


LOOPS: list[asyncio.AbstractEventLoop] = []


@pytest.fixture(scope="module", autouse=True)
def _loop() -> Iterator[None]:
    yield
    while LOOPS:
        LOOPS.pop().close()


@every(drawn(sent), Sent("GET", "https", "", HOSTS[0], "", "/accounts"))
def test_ord_r7_without_the_right_only_get_to_the_connectors_hosts(case: Sent) -> None:
    network = Recording()
    may = case.method == "GET" and goes_to_a_host(case)
    assert through_client(case, writes=False, network=network) is may, case
    assert len(network.requests) == (1 if may else 0), case


class Redirected(NamedTuple):
    request: Sent
    status: int
    location: str
    follow: bool


def redirected(draw: Drawn) -> Redirected:
    target = draw.choice(("https://other.example.com/x", f"https://{HOSTS[1]}/x", "/x", ""))
    return Redirected(
        sent(draw), draw.choice((200, 301, 302, 303, 307, 308)), target, draw.choice((False, True))
    )


@every(
    drawn(redirected),
    Redirected(
        Sent("POST", "https", "", HOSTS[0], "", "/orders"), 302, "https://other.example.com/x", True
    ),
    Redirected(
        Sent("POST", "https", "", HOSTS[0], "", "/orders"), 307, f"https://{HOSTS[1]}/x", True
    ),
)
def test_ord_r8_every_request_goes_to_a_host_and_no_redirect_is_followed(case: Redirected) -> None:
    headers = {"location": case.location} if case.location else {}
    network = Recording(lambda request: httpx.Response(case.status, headers=headers))
    may = goes_to_a_host(case.request)
    done = through_client(case.request, writes=True, network=network, follow=case.follow)
    assert done is may, case
    assert len(network.requests) == (1 if may else 0), case


@pytest.mark.parametrize("connector_id", list(MAY))
def test_ord_r8_the_hosts_are_those_of_the_row_or_the_class(connector_id: str) -> None:
    environment = MAY[connector_id]
    host = DEMO.get(connector_id, HOST)
    cls = double(connector_id, environment)
    url = f"https://{host}"
    right = demo_guard.require_order_right(connector_id, environment, cls, url, proof=proved)
    assert right.hosts == (host,)
    rule = demo_guard.client_rule(connector_id, environment, cls, url, proof=proved)
    assert rule == demo_guard.ClientRule((host,), writes=True)


# ------------------------------------------------------------------------------------------ ORD-R9


@pytest.mark.parametrize("change", ["nothing", "disabled", "package", "removed"])
@pytest.mark.parametrize("connector_id", ["okx-sandbox", "dnse", "dnse-sandbox"])
def test_ord_r9_the_right_is_checked_again_right_before_the_send(
    connector_id: str, change: str
) -> None:
    """The change happens while the connector reads the order's rules, after the first checks."""
    environment = MAY[connector_id]
    held: list[tuple[ConnectorService, str]] = []
    changed: list[bool] = []

    async def constraints(self: OrderDouble, symbol: str) -> Any:
        await self._send("GET", "/rules")
        found = await FakeConnector.constraints(self, symbol)
        if held and not changed:
            changed.append(True)
            service, target = held[0]
            if change == "disabled":
                stored = service.store.load(*target.split(":"))
                assert stored is not None  # what "vth connectors disable" stores meanwhile
                service.store.save(replace(stored, live_enabled=False))
            elif change == "removed":
                service.store.delete(*target.split(":"))
        return found

    def proof(connector_id: str, cls: type) -> str | None:
        return "its files changed" if change == "package" and changed else None

    cls = double(connector_id, environment, constraints=constraints)
    if change == "removed":
        cls_store_kept(cls, environment, held, proof)
        assert changed and cls.network.writes == []
        return
    done = call_service(
        cls,
        environment,
        "submit",
        proof=proof,
        signed_in=True,
        before=lambda service, target: held.append((service, target)),
    )
    assert changed, "the change came after the first checks"
    demo = connector_id in DEMO
    if change == "nothing" or (change == "disabled" and demo):
        assert done.refused is None and done.writes == ["POST"]
        return
    assert done.refused is not None and done.writes == []
    if change == "package":
        assert is_order_right(done.refused)


def cls_store_kept(
    cls: type[OrderDouble],
    environment: Environment,
    held: list[tuple[ConnectorService, str]],
    proof: Callable[[str, type], str | None],
) -> None:
    """A submit whose account is removed on the way: it ends in an error."""
    with pytest.raises(AssertionError):  # ``call_service`` finds no document afterwards
        call_service(
            cls,
            environment,
            "submit",
            proof=proof,
            signed_in=True,
            before=lambda service, target: held.append((service, target)),
        )


# ----------------------------------------------------------------------------------------- ORD-R10


@pytest.mark.parametrize("claims", [True, False])
@pytest.mark.parametrize("connector_id", [*MAY, *NEVER])
def test_ord_r10_supports_orders_only_takes_the_right_away(connector_id: str, claims: bool) -> None:
    environment = MAY.get(connector_id, LIVE)
    capabilities = replace(
        FakeConnector.capabilities, environments=(environment,), supports_orders=claims
    )
    cls = double(connector_id, environment, capabilities=capabilities)
    url = cls.base_urls[environment]
    if claims and connector_id in MAY:
        right = demo_guard.require_order_right(connector_id, environment, cls, url, proof=proved)
        assert right.right.value == ("demo" if connector_id in DEMO else "after enable")
        return
    with pytest.raises(AccountHalted) as refused:
        demo_guard.require_order_right(connector_id, environment, cls, url, proof=proved)
    assert is_order_right(refused.value)
    for call in CALLS:
        done = call_service(cls, environment, call, live_enabled=False)
        assert is_order_right(done.refused) and done.requests == []
        assert done.live_enabled is False


# ----------------------------------------------------------------------------------------- ORD-R11


class Entry:
    """A stand-in entry point of the package ``package``."""

    def __init__(self, package: str, name: str, how: str) -> None:
        self.name, self.how = name, how
        self.value = f"{package}:thing"
        self.dist = None

    def load(self) -> Any:
        if self.how == "import":
            raise ImportError("no module")
        if self.how == "exit":
            raise SystemExit(2)
        if self.how == "junk":
            return 42
        if self.how == "half":  # one good class and one that is not a connector
            return [plugin_class(self.name), int]
        return plugin_class(self.name)


def plugin_class(connector_id: str) -> type:
    """A new class each time: two packages never share one. The id names its one environment."""
    environment = SANDBOX if connector_id.endswith("-sandbox") else LIVE
    offers = replace(FakeConnector.capabilities, environments=(environment,))
    return type("Plugin", (FakeConnector,), {"id": connector_id, "capabilities": offers})


Plugins = tuple[tuple[str, str], ...]  # (connector id, how it loads) of packages p0, p1, ...


def plugins(draw: Drawn) -> Plugins:
    ids = ("one", "two", "three", "four", "dnse-sandbox", "ssi", "fake")
    ways = ("good", "good", "good", "good", "import", "exit", "junk", "half")
    return tuple((draw.choice(ids), draw.choice(ways)) for _ in range(draw.randint(1, 6)))


@every(drawn(plugins), (("one", "good"), ("two", "import"), ("three", "good")))
def test_ord_r11_a_plugin_that_cannot_load_changes_nothing_for_the_others(case: Plugins) -> None:
    entries: Any = [Entry(f"p{n}", name, how) for n, (name, how) in enumerate(case)]
    held = {("kept", SANDBOX): FakeConnector}
    served, broken = discovery.load(entries, registry.classes_of, held)
    loads = [(f"p{n}", name) for n, (name, how) in enumerate(case) if how == "good"]
    alone = [
        (package, name)
        for package, name in loads
        if name not in ("dnse-sandbox", "ssi", "fake") and [i for _, i in loads].count(name) == 1
    ]
    assert [(item.package, item.classes[0].id) for item in served] == alone, case
    assert {item.package for item in broken} == {
        f"p{n}" for n in range(len(case)) if f"p{n}" not in dict(alone)
    }, case
    assert all(item.error for item in broken)
    assert held == {("kept", SANDBOX): FakeConnector}


def test_ord_r11_the_list_shows_the_others_and_the_error(monkeypatch: pytest.MonkeyPatch) -> None:
    entries = [Entry("a", "one", "good"), Entry("b", "two", "import"), Entry("c", "three", "good")]
    monkeypatch.setattr(registry, "_entry_points", lambda: entries)
    monkeypatch.delenv("VT_CONNECTORS", raising=False)
    try:
        rows = {row["id"]: row for row in registry.describe_all()}
    finally:
        registry.clear()
    assert {"one", "three", "fake", "binance-demo"} <= set(rows)
    assert rows["b:two"]["error"] == "ImportError: no module" and "two" not in rows
