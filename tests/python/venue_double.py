"""A venue over HTTP and a connector for it, for the tests of the service, the journals and the runner.

The core ships no venue connector, so its tests bring their own. ``Exchange`` is the venue's side:
one account, its orders, its fills and every request it got. ``KeyedVenue`` is a connector of a venue
that keeps the client order id, in a shorter form when it is long; ``CodedVenue`` one of a venue that
keeps none, and whose orders need a session from a one-time code. ``BareVenue`` is a ``CodedVenue`` that
takes LIMIT day orders and has no list of its instruments and no market data. Their wire is made up for the
tests: no real venue answers it, and nothing opens a socket. ``venue_class`` gives a class under an id of
the order table, ``serve`` installs it in the registry as the row's package would.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from types import SimpleNamespace
from typing import Any, ClassVar

import httpx

from vector_trading.connectors import install_proof, registry
from vector_trading.connectors.base import Connector, check_constraints, no_client
from vector_trading.connectors.demo_guard import DEMO_ENDPOINTS, ORDER_ROWS
from vector_trading.connectors.errors import (
    AuthFailed,
    AuthRequired,
    ChallengeExpired,
    ConnectorConfigError,
    ConstraintViolation,
    DuplicateOrder,
    OrderRejected,
    RateLimited,
    UnknownOrderState,
    VenueUnavailable,
)
from vector_trading.connectors.models import (
    AccountSnapshot,
    AuthKind,
    AuthStep,
    Capabilities,
    Check,
    ConnectorConfig,
    Constraints,
    Environment,
    FieldKind,
    FieldSpec,
    Fill,
    FillsPage,
    Instrument,
    OrderAck,
    OrderRequest,
    OrderState,
    OrderStatus,
    OrderType,
    Position,
    Quote,
    Side,
    TimeInForce,
)
from vector_trading.connectors.reconcile_text import RECONCILE_WITH

API_KEY = "desk-key-placeholder"
API_SECRET = "desk-secret-placeholder"  # noqa: S105 - a made-up value
CODE = "246810"
CREDENTIALS = {"api_key": API_KEY, "api_secret": API_SECRET}
ANSWER = {"method": "mail", "code": CODE}
SESSION_LASTS = timedelta(hours=8)
CODE_LASTS = timedelta(minutes=2)
START = datetime(2026, 3, 24, 3, tzinfo=UTC)
OPEN = ("NEW", "PARTIALLY_FILLED", "PENDING", "UNKNOWN")
#: Names the file to which a ``CodedVenue`` of another process writes what the core tells it.
TOLD_FILE = "VENUE_DOUBLE_TOLD"
#: Names the file with the time of day of a stand-in venue and of every process that uses it.
CLOCK_FILE = "VENUE_DOUBLE_CLOCK"
WRITES = ("POST", "DELETE")


class Clock:
    """A clock that moves only when a test moves it."""

    def __init__(self, now: datetime = START) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now

    def advance(self, length: timedelta) -> None:
        self.now += length


def wall_clock() -> datetime:
    """The time in the file of ``CLOCK_FILE``, else the PC's."""
    path = os.environ.get(CLOCK_FILE)
    return datetime.fromisoformat(Path(path).read_text()) if path else datetime.now(UTC)


def tell_time(service: Any) -> None:
    """Give the module of the connector service that clock."""
    if os.environ.get(CLOCK_FILE):
        service.utc_now = wall_clock
        service.ConnectorService.__init__.__kwdefaults__["clock"] = wall_clock


def coin(symbol: str) -> dict[str, str]:
    return {"symbol": symbol, "quote": "USDT", "tick": "0.01", "step": "0.00001", "most": "9000"}


def share(symbol: str) -> dict[str, str]:
    return {"symbol": symbol, "quote": "VND", "tick": "10", "step": "100", "most": "1000000"}


# ------------------------------------------------------------------------------ the venue's side


@dataclass(frozen=True)
class Seen:
    """One request as the venue got it."""

    method: str
    host: str
    path: str
    body: dict[str, Any]
    headers: Mapping[str, str]


Answer = Callable[[httpx.Request], httpx.Response]


def raising(error: type[httpx.HTTPError]) -> Answer:
    def answer(request: httpx.Request) -> httpx.Response:
        raise error("no answer")

    return answer


#: What ``Exchange.inject`` answers in place of the venue, once.
FAULTS: dict[str, Answer] = {
    "timeout": raising(httpx.ReadTimeout),
    "unreachable": raising(httpx.ConnectError),
    "busy": lambda _: httpx.Response(503, json={"code": "BUSY"}),
    "limited": lambda _: httpx.Response(429, json={"code": "SLOW"}, headers={"retry-after": "3"}),
    "rejected": lambda _: httpx.Response(400, json={"code": "NO_FUNDS"}),
    "session": lambda _: httpx.Response(403, json={"code": "SESSION_OVER"}),
}


class Exchange:
    """One account at the venue. ``coded``: it needs a session and keeps no client order id. ``bare``:
    it also has no list of its instruments and no market data, and takes LIMIT day orders only."""

    def __init__(
        self,
        clock: Callable[[], datetime] | None = None,
        *,
        coded: bool = False,
        bare: bool = False,
    ) -> None:
        self.clock: Any = clock if clock is not None else Clock()
        self.coded = coded or bare
        self.bare = bare
        #: The one key this venue takes.
        self.key = API_KEY
        names = ("ACB", "FPT", "HPG") if self.coded else ("BTCUSDT", "ETHUSDT")
        self.listed = [share(name) if self.coded else coin(name) for name in names]
        self.price = Decimal("25000") if self.coded else Decimal("60000")
        self.cash: Any = Decimal("100000")
        #: Whether a fill moves the cash and what the account holds.
        self.settles = False
        #: The symbols the account holds, with their quantity.
        self.held: dict[str, Decimal] = {}
        self.orders: dict[str, dict[str, Any]] = {}
        self.fills: list[dict[str, Any]] = []
        self.requests: list[Seen] = []
        self.sessions: dict[str, datetime] = {}
        #: Set where each process has an ``Exchange`` of its own: a session one of them made is
        #: good at all of them.
        self.any_session = False
        self.codes_sent = 0
        self.next_order = 1001
        self._faults: list[tuple[str, str, str | Answer]] = []

    # -- what a test sets and reads --

    def inject(self, answer: str | Answer, method: str = "POST", path: str = "") -> None:
        """Answer the next ``method`` request whose path ends so with a fault instead. With ``lost``
        the venue does what was asked, and then the connection ends without an answer."""
        self._faults.append((method, path, answer))

    @property
    def writes(self) -> list[Seen]:
        """The order requests: sends and cancels."""
        return [
            seen for seen in self.requests if seen.method in WRITES and seen.path[:6] == "/order"
        ]

    @property
    def hosts(self) -> set[str]:
        return {seen.host for seen in self.requests}

    def add_order(self, client_order_id: str = "", **fields: Any) -> str:
        """An open order of another program; its number."""
        return str(self._book({**self._sample(), **fields}, client_order_id)["id"])

    def _sample(self) -> dict[str, str]:
        size = "100" if self.coded else "0.005"
        return {
            "symbol": self.listed[0]["symbol"],
            "side": "BUY",
            "type": "LIMIT",
            "qty": size,
            "limit_price": str(self.price),
        }

    def row(self, name: str) -> dict[str, Any]:
        """The one order with this number or this client id."""
        (found,) = [
            row for row in self.orders.values() if name in (row["id"], row["client_order_id"])
        ]
        return found

    def fill(self, name: str, qty: str | None = None, price: str | None = None) -> None:
        """Fill ``qty`` of an order, or all that is left of it."""
        row = self.row(name)
        left = Decimal(row["qty"]) - Decimal(row["filled"])
        part = left if qty is None else Decimal(qty)
        paid = price or row["limit_price"] or str(self.price)
        row["filled"] = str(Decimal(row["filled"]) + part)
        row["price"], row["updated"] = paid, self._now()
        row["status"] = "FILLED" if part == left else "PARTIALLY_FILLED"
        if self.settles:
            symbol, moved = row["symbol"], part if row["side"] == "BUY" else -part
            self.held[symbol] = self.held.get(symbol, Decimal(0)) + moved
            self.cash -= moved * Decimal(paid)
        self.fills.append(
            {
                "number": len(self.fills) + 1,
                "order": row["id"],
                "client_order_id": row["client_order_id"],
                "symbol": row["symbol"],
                "side": row["side"],
                "qty": str(part),
                "price": paid,
                "fee": "0.1",
                "at": self._now(),
            }
        )

    def reached(self, row: Mapping[str, Any]) -> bool:
        """Whether the limit of an order lets it fill at the venue's price."""
        if row["limit_price"] is None:
            return True
        room = Decimal(row["limit_price"]) - self.price
        return (room if row["side"] == "BUY" else -room) >= 0

    # -- one venue for several processes --

    def save(self, book: Path) -> None:
        kept = {
            "key": self.key,
            "orders": self.orders,
            "fills": self.fills,
            "next_order": self.next_order,
            "cash": str(self.cash),
            "held": {name: str(qty) for name, qty in self.held.items()},
            "sessions": {name: until.isoformat() for name, until in self.sessions.items()},
            "codes_sent": self.codes_sent,
            "faults": [fault for fault in self._faults if isinstance(fault[2], str)],
        }
        book.write_text(json.dumps(kept), encoding="utf-8")

    def load(self, book: Path) -> None:
        kept = json.loads(book.read_text(encoding="utf-8"))
        self.key, self.orders, self.fills = kept["key"], kept["orders"], kept["fills"]
        self.next_order, self.cash = kept["next_order"], Decimal(kept["cash"])
        self.held = {name: Decimal(qty) for name, qty in kept["held"].items()}
        self.sessions = {
            name: datetime.fromisoformat(until) for name, until in kept["sessions"].items()
        }
        self.codes_sent = kept["codes_sent"]
        self._faults = [(method, path, name) for method, path, name in kept["faults"]]

    # -- the wire --

    def _now(self) -> str:
        return str(self.clock().isoformat())

    def handler(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else dict(request.url.params)
        path = request.url.path
        self.requests.append(Seen(request.method, request.url.host, path, body, request.headers))
        for fault in self._faults:
            method, end, answer = fault
            if request.method == method and path.endswith(end):
                self._faults.remove(fault)
                if answer == "lost":
                    self._answer(request, path, body)
                    raise httpx.ReadTimeout("no answer")
                return (FAULTS[answer] if isinstance(answer, str) else answer)(request)
        status, found = self._answer(request, path, body)
        return httpx.Response(status, json=found)

    def _answer(self, request: httpx.Request, path: str, body: dict[str, Any]) -> tuple[int, Any]:
        if path == "/time":
            return 200, {"now": self._now()}
        if request.headers.get("x-key") != self.key:
            return 401, {"code": "BAD_KEY"}
        kind, _, rest = path.removeprefix("/").partition("/")
        if kind in ("order", "orders") and request.method in WRITES and self.coded:
            token = request.headers.get("x-session", "")
            until = self.sessions.get(token)
            known = bool(token) if self.any_session else until is not None
            if not known or (until is not None and self.clock() >= until):
                return 403, {"code": "SESSION_OVER"}
        if self.bare and kind in ("instruments", "quote"):
            return 404, {"code": "NO_PAGE"}
        route = getattr(self, f"_{request.method.lower()}_{kind}", None)
        return (404, {"code": "NO_PAGE"}) if route is None else route(rest, body)

    def _get_account(self, rest: str, body: dict[str, Any]) -> tuple[int, Any]:
        held = [{"symbol": name, "qty": str(qty)} for name, qty in self.held.items()]
        return 200, {"cash": str(self.cash), "held": held, "price": str(self.price)}

    def _get_instruments(self, rest: str, body: dict[str, Any]) -> tuple[int, Any]:
        return 200, {"instruments": self.listed}

    def _get_instrument(self, symbol: str, body: dict[str, Any]) -> tuple[int, Any]:
        row = next((row for row in self.listed if row["symbol"] == symbol), None)
        return 200, {"instrument": row}

    def _get_quote(self, symbol: str, body: dict[str, Any]) -> tuple[int, Any]:
        tick = next(Decimal(row["tick"]) for row in self.listed if row["symbol"] == symbol)
        return 200, {"bid": str(self.price - tick), "ask": str(self.price), "size": "5"}

    def _post_code(self, rest: str, body: dict[str, Any]) -> tuple[int, Any]:
        self.codes_sent += 1
        return 200, {}

    def _post_session(self, rest: str, body: dict[str, Any]) -> tuple[int, Any]:
        if body.get("code") != CODE:
            return 401, {"code": "BAD_CODE"}
        token = f"desk-session-{len(self.sessions) + 1:04}"
        self.sessions[token] = self.clock() + SESSION_LASTS
        return 200, {"session": token}

    def _book(self, body: dict[str, Any], client_order_id: str) -> dict[str, Any]:
        number = str(self.next_order)
        self.next_order += 1
        row = {
            "id": number,
            "client_order_id": client_order_id,
            **{name: body.get(name) for name in ("symbol", "side", "type", "qty", "limit_price")},
            "filled": "0",
            "price": None,
            "status": "NEW",
            "created": self._now(),
            "updated": self._now(),
        }
        if self.bare:
            row["tif"] = body.get("tif")
        self.orders[number] = row
        return row

    def _post_order(self, rest: str, body: dict[str, Any]) -> tuple[int, Any]:
        if self.bare and (body["type"], body.get("tif")) != ("LIMIT", "DAY"):
            return 400, {"code": "NOT_TAKEN"}
        name = "" if self.coded else body["client_order_id"]
        if name and any(row["client_order_id"] == name for row in self.orders.values()):
            return 409, {"code": "USED_ID"}
        row = self._book(body, name)
        if row["type"] == "MARKET":
            self.fill(row["id"])
        return 200, row

    def _one(self, rest: str, body: dict[str, Any]) -> dict[str, Any] | None:
        if rest:
            return self.orders.get(rest)
        name = body.get("client_order_id")
        return next((row for row in self.orders.values() if row["client_order_id"] == name), None)

    def _get_order(self, rest: str, body: dict[str, Any]) -> tuple[int, Any]:
        row = self._one(rest, body)
        return (404, {"code": "NO_ORDER"}) if row is None else (200, row)

    def _delete_order(self, rest: str, body: dict[str, Any]) -> tuple[int, Any]:
        row = self._one(rest, body)
        if row is None or row["status"] not in OPEN:
            return 404, {"code": "NO_ORDER"}
        row.update(status="CANCELED", updated=self._now())
        return 200, row

    def _get_orders(self, rest: str, body: dict[str, Any]) -> tuple[int, Any]:
        return 200, {"orders": list(self.orders.values())}

    def _get_fills(self, rest: str, body: dict[str, Any]) -> tuple[int, Any]:
        after, size = int(body.get("after", 0)), int(body.get("size", 100))
        rows = [row for row in self.fills if row["number"] > after]
        return 200, {"fills": rows[:size]}


# ----------------------------------------------------------------------------- the connector's side

_FIELDS = (
    FieldSpec("api_key", "API key", FieldKind.TEXT),
    FieldSpec("api_secret", "API secret", FieldKind.SECRET),
)
_CREDENTIALS = AuthStep("credentials", AuthKind.CREDENTIALS, "API key", fields=_FIELDS)
_CODE_FIELDS = (
    FieldSpec("method", "Method", FieldKind.SELECT, options=("mail", "app"), default="mail"),
    FieldSpec("code", "Code", FieldKind.OTP, required=False, pattern=r"^[0-9]{6}$"),
)
_CODE = AuthStep("otp", AuthKind.CHALLENGE, "One-time code", fields=_CODE_FIELDS)


def _money(raw: Any) -> Decimal:
    """A finite amount of the venue, or an error: no number is guessed."""
    try:
        found = Decimal(raw)
    except (InvalidOperation, TypeError, ValueError):
        found = Decimal("NaN")
    if not found.is_finite():
        raise VenueUnavailable("the venue sent an amount that is no number. Retry later.")
    return found


class _Venue(Connector):
    version = "1.0.0"
    description = "A venue that exists in tests only."
    contract_revision = 2
    #: The venue in a message: a live session shows only the texts that it knows.
    place: ClassVar[str] = "the venue"
    fields = _FIELDS
    auth_steps: ClassVar[tuple[AuthStep, ...]] = (_CREDENTIALS,)

    def __init__(self, config: ConnectorConfig, *args: Any, **kwargs: Any) -> None:
        super().__init__(config, *args, **kwargs)
        self._page_size = int(self.config.options.get("fills_page_size", "100"))
        self._key = self.config.fields.get("api_key", "")
        #: Read once by each connector.
        self._listed: list[Instrument] | None = None
        self._acks: dict[str, tuple[tuple[Any, ...], OrderAck]] = {}

    # -- requests --

    def _headers(self, method: str) -> dict[str, str]:
        return {"x-key": self._key}

    async def _ask(self, method: str, path: str, body: Any = None, order: str = "") -> Any:
        """One request. A write without a clear answer is ``ORDER_UNKNOWN``, a read an error."""
        self.require_connected()
        write = method in WRITES and path.startswith("/order")

        def unclear(why: str) -> Exception:
            text = f"{why}; the outcome is unknown. Reconcile at the venue {RECONCILE_WITH}"
            if write:
                return UnknownOrderState(text, client_order_id=order)
            return VenueUnavailable(f"{why}. Retry later.", retry_after=1.0)

        given: dict[str, Any] = {"json": body} if method == "POST" else {"params": body or {}}
        url = f"{self.resolve_base_url(self.environment)}{path}"
        headers = self.request_headers(self._headers(method))
        assert self._http is not None
        try:
            answer = await self._http.request(method, url, headers=headers, **given)
        except httpx.TransportError as error:
            raise unclear(f"could not reach {self.place} ({type(error).__name__})") from None
        try:
            found = answer.json()
        except ValueError:
            found = None
        if answer.status_code == 200:
            if not isinstance(found, dict):
                raise unclear("the venue's answer cannot be read")
            return found
        code = str(found.get("code")) if isinstance(found, dict) else ""
        self._refused(answer, code, write)
        if answer.status_code == 404 and code == "NO_ORDER":
            raise UnknownOrderState("the venue has no such open order.", client_order_id=order)
        if answer.status_code in (400, 409) and write:
            raise OrderRejected(f"the venue rejected the order ({code}).", venue_code=code)
        raise unclear(f"the venue is unavailable (HTTP {answer.status_code})")

    def _refused(self, answer: httpx.Response, code: str, write: bool) -> None:
        if answer.status_code == 401:
            raise AuthFailed("the venue refused the key or the code.")
        if answer.status_code == 429:
            after = float(answer.headers.get("retry-after", "1"))
            raise RateLimited("the venue's rate limit was reached.", retry_after=after)

    # -- the session --

    async def connect(self) -> None:
        if self._connected:
            return
        if self._http is None:
            raise no_client(self.id)
        self._mark_connected()

    async def close(self) -> None:
        self._mark_disconnected()

    def _take_keys(self, inputs: Mapping[str, str]) -> None:
        unknown = sorted(set(inputs) - {spec.name for spec in self.fields})
        missing = [spec.name for spec in self.fields if not inputs.get(spec.name)]
        if unknown or missing:
            raise ConnectorConfigError("give the API key and the secret.", field="credentials")
        self._key = inputs["api_key"]

    async def auth(self, inputs: dict[str, str]) -> AuthStep | None:
        self.require_connected()
        self._take_keys(inputs)
        await self._ask("GET", "/account")
        self._mark_authenticated()
        return None

    async def doctor(self) -> list[Check]:
        try:
            await self._ask("GET", "/account")
        except (AuthFailed, VenueUnavailable, RateLimited) as error:
            return [Check("credentials", False, str(error), "Sign in again.")]
        return [Check("credentials", True, "the venue accepts the key")]

    # -- reads --

    async def instruments(self) -> list[Instrument]:
        if self._listed is not None:
            return self._listed
        rows = (await self._ask("GET", "/instruments"))["instruments"]
        self._listed = [self._instrument_of(row) for row in rows]
        return self._listed

    @staticmethod
    def _instrument_of(row: Mapping[str, str]) -> Instrument:
        return Instrument(
            symbol=row["symbol"],
            base=row["symbol"].removesuffix(row["quote"]),
            quote=row["quote"],
            kind="spot",
            market="spot",
            tick_size=Decimal(row["tick"]),
            step_size=Decimal(row["step"]),
            min_qty=Decimal(row["step"]),
            max_qty=Decimal(row["most"]),
            min_notional=Decimal(0),
        )

    async def constraints(self, symbol: str) -> Constraints:
        return Constraints.from_instrument(await self.instrument(symbol))

    async def quote(self, symbol: str, *, at: datetime | None = None) -> Quote | None:
        row = await self._ask("GET", f"/quote/{symbol}")
        size = _money(row["size"])
        return Quote(symbol, _money(row["bid"]), _money(row["ask"]), size, size, at or self.now())

    def _ready(self) -> None:
        """Whether the account may be read: signed in."""
        self.require_authenticated()

    async def account(self) -> AccountSnapshot:
        self._ready()
        row = await self._ask("GET", "/account")
        cash, price = _money(row.get("cash")), _money(row.get("price"))
        held = tuple(
            Position(item["symbol"], qty, price, price, qty * price)
            for item in row["held"]
            if (qty := _money(item["qty"]))
        )
        worth = cash + sum((qty.qty * price for qty in held), Decimal(0))
        money = self.currency
        return AccountSnapshot("desk", self.environment, money, cash, worth, cash, held, self.now())

    currency: ClassVar[str]

    # -- orders --

    def _name_of(self, row: Mapping[str, Any]) -> str:
        """The core's id of an order or of a fill of one, else the venue's."""
        raise NotImplementedError

    def _state(self, row: Mapping[str, Any]) -> OrderState:
        try:
            status = OrderStatus(row["status"])
        except ValueError:
            status = OrderStatus.UNKNOWN
        except KeyError:
            raise VenueUnavailable("the venue sent an order that cannot be read.") from None
        limit, paid = row["limit_price"], row["price"]
        return OrderState(
            client_order_id=self._name_of(row),
            venue_order_id=row["id"],
            symbol=row["symbol"],
            side=Side(row["side"]),
            type=OrderType(row["type"]),
            qty=_money(row["qty"]),
            filled_qty=_money(row["filled"]),
            avg_fill_price=None if paid is None else _money(paid),
            limit_price=None if limit is None else _money(limit),
            status=status,
            updated_at=datetime.fromisoformat(row["updated"]),
        )

    async def _send_order(self, order: OrderRequest, extra: Mapping[str, str]) -> OrderAck:
        known = self._acks.get(order.client_order_id)
        if known is not None:
            if known[0] != order.content_key():
                raise DuplicateOrder(
                    f"client_order_id '{order.client_order_id}' was used for another order.",
                    client_order_id=order.client_order_id,
                )
            return replace(known[1], duplicate=True)
        check_constraints(await self.instrument(order.symbol), order)
        body = {
            "symbol": order.symbol,
            "side": order.side.value,
            "type": order.type.value,
            "qty": f"{order.qty:f}",
            "limit_price": None if order.limit_price is None else f"{order.limit_price:f}",
            **extra,
        }
        row = await self._ask("POST", "/order", body, order.client_order_id)
        if not row.get("id"):
            raise UnknownOrderState(
                f"the venue's answer to order '{order.client_order_id}' has no id. "
                f"Reconcile at the venue {RECONCILE_WITH}",
                client_order_id=order.client_order_id,
            )
        try:
            status = OrderStatus(row.get("status"))
        except ValueError:
            status = OrderStatus.UNKNOWN
        ack = OrderAck(order.client_order_id, str(row["id"]), status, self.now())
        self._acks[order.client_order_id] = (order.content_key(), ack)
        return ack

    async def _rows(self) -> list[dict[str, Any]]:
        rows = (await self._ask("GET", "/orders")).get("orders")
        if not isinstance(rows, list):
            raise VenueUnavailable("the venue's list of orders cannot be read. Retry later.")
        return rows

    async def open_orders(self) -> list[OrderState]:
        self._ready()
        rows = await self._rows()
        found = [self._state(row) for row in rows if row.get("status") not in _OVER]
        return sorted(found, key=lambda state: (state.updated_at, state.venue_order_id or ""))

    async def fills_since(self, cursor: str | None) -> FillsPage:
        self._ready()
        after = 0 if cursor is None else int(cursor.removeprefix("desk-"))
        asked = {"after": str(after), "size": str(self._page_size)}
        rows = (await self._ask("GET", "/fills", asked))["fills"]
        page = {row["number"]: row for row in rows if row["number"] > after}
        fills = tuple(self._fill(page[number]) for number in sorted(page))
        return FillsPage(fills, f"desk-{max(page)}" if page else cursor)

    #: The class of a fill of this venue.
    fill_class: ClassVar[type[Fill]] = Fill

    def _fill(self, row: Mapping[str, Any]) -> Fill:
        return self.fill_class(
            fill_id=f"{row['symbol']}:{row['number']}",
            client_order_id=self._name_of({**row, "id": row["order"]}),
            symbol=row["symbol"],
            side=Side(row["side"]),
            qty=_money(row["qty"]),
            price=_money(row["price"]),
            fee=_money(row["fee"]),
            fee_currency=self.currency,
            at=datetime.fromisoformat(row["at"]),
        )


_OVER = ("FILLED", "CANCELED", "REJECTED", "EXPIRED")
_DESK_TIME = timezone(timedelta(hours=7))


def _same(row: Mapping[str, Any], order: OrderRequest) -> bool:
    """Whether the venue's row says what was sent."""
    try:
        limit = row["limit_price"]
        found = (row["symbol"], row["side"], _money(row["qty"]))
    except KeyError:
        raise VenueUnavailable("the venue sent an order that cannot be read.") from None
    sent = (order.symbol, order.side.value, order.qty)
    return found == sent and (None if limit is None else _money(limit)) == order.limit_price


def _unclear(reason: str) -> UnknownOrderState:
    error = UnknownOrderState("what the venue lists does not tell what became of the order.")
    error.details["reason"] = reason
    return error


class KeyedVenue(_Venue):
    """A venue that keeps the client order id: up to ``id_limit`` characters, else a digest."""

    names_by_client_id = True
    currency = "USDT"
    id_limit: ClassVar[int] = 36
    capabilities = Capabilities(
        markets=("spot",),
        order_types=(OrderType.MARKET, OrderType.LIMIT),
        tifs=(TimeInForce.DAY, TimeInForce.GTC, TimeInForce.IOC),
        environments=(Environment.SANDBOX,),
        supports_partial_fill=True,
        supports_quote=True,
        instrument_source="venue",
    )

    def __init__(self, config: ConnectorConfig, *args: Any, **kwargs: Any) -> None:
        super().__init__(config, *args, **kwargs)
        self._names: dict[str, str] = {}
        self._shared: set[str] = set()

    @classmethod
    def sent_as(cls, order_id: str) -> str:
        """The id the venue gets for the core's ``order_id``."""
        if len(order_id) <= cls.id_limit and re.fullmatch(r"[A-Za-z0-9_-]+", order_id):
            return order_id
        return hashlib.sha256(order_id.encode()).hexdigest()[:32].upper()

    def _learn(self, order_id: str) -> None:
        if self._names.setdefault(self.sent_as(order_id), order_id) != order_id:
            self._shared.add(self.sent_as(order_id))

    def remember_orders(self, orders: Mapping[str, tuple[str, OrderRequest]]) -> None:
        for order_id in orders:
            self._learn(order_id)

    def _name_of(self, row: Mapping[str, Any]) -> str:
        name = (row.get("client_order_id") or "").strip()
        if not name:
            return str(row["id"])
        return name if name in self._shared else self._names.get(name, name)

    async def submit(self, order: OrderRequest) -> OrderAck:
        """Look for the id first, then send it."""
        self.require_authenticated()
        name = self.sent_as(order.client_order_id)
        if order.client_order_id not in self._acks:
            before = await self._lookup(name)
            if before is not None:
                state = self._state(before)
                stamp = state.updated_at
                ack = OrderAck(order.client_order_id, str(before["id"]), state.status, stamp)
                return replace(ack, duplicate=True)
        ack = await self._send_order(order, {"client_order_id": name})
        self._learn(order.client_order_id)
        return ack

    async def _lookup(self, name: str) -> dict[str, Any] | None:
        try:
            found: dict[str, Any] = await self._ask("GET", "/order", {"client_order_id": name})
        except UnknownOrderState:
            return None
        return found

    async def find_order(self, order: OrderRequest, sent_at: datetime) -> OrderState | None:
        self.require_authenticated()
        row = await self._lookup(self.sent_as(order.client_order_id))
        if row is None:
            return None
        if not _same(row, order):
            raise _unclear("other_order")
        return replace(self._state(row), client_order_id=order.client_order_id)

    async def cancel(self, client_order_id: str) -> None:
        """Look for the open order first, then cancel it."""
        name = await self._to_cancel(client_order_id)
        await self._ask("DELETE", "/order", {"client_order_id": name}, client_order_id)

    async def _to_cancel(self, client_order_id: str) -> str:
        """What the venue calls the open order, or the refusal of its cancel."""
        self.require_authenticated()
        name = self.sent_as(client_order_id)
        rows = await self._rows()
        if not any(r["client_order_id"] == name and r["status"] not in _OVER for r in rows):
            raise UnknownOrderState(
                f"the venue has no open order '{client_order_id}'.",
                client_order_id=client_order_id,
            )
        return name


class OrderFill(Fill):
    """A fill that was read from an order: the venue lists no executions."""

    def to_dict(self) -> dict[str, Any]:
        return {**super().to_dict(), "source": "order"}


class CodedVenue(_Venue):
    """A venue that keeps no client order id, and whose orders need the session of a code.

    It asks for the send times too, and the core must give them right before the orders.
    """

    currency = "VND"
    fill_class = OrderFill
    auth_steps = (_CREDENTIALS, _CODE, AuthStep("complete", AuthKind.COMPLETE, "Signed in"))
    capabilities = Capabilities(
        markets=("stock",),
        order_types=(OrderType.LIMIT,),
        tifs=(TimeInForce.DAY,),
        environments=(Environment.SANDBOX,),
        supports_partial_fill=True,
        supports_quote=True,
        instrument_source="venue",
    )

    def __init__(self, config: ConnectorConfig, *args: Any, **kwargs: Any) -> None:
        super().__init__(config, *args, **kwargs)
        self._session: tuple[str, datetime] | None = None
        self._method = ""
        #: The venue's number of an order, and the core's id and the order that was sent.
        self._sent: dict[str, tuple[str, OrderRequest]] = {}
        self._numbers: dict[str, str] = {}
        #: The send times it was told last; ``None`` while the core owes them.
        self._times: dict[str, datetime] | None = None

    def _headers(self, method: str) -> dict[str, str]:
        found = super()._headers(method)
        if method in WRITES and self._session is not None:
            found["x-session"] = self._session[0]
        return found

    def _refused(self, answer: httpx.Response, code: str, write: bool) -> None:
        if answer.status_code == 403:
            self._session = None
            self.set_pending(self._challenge())
            raise AuthRequired(
                self.next_step(),
                message="the venue refused the session. Complete the otp step again, then "
                f"reconcile at the venue {RECONCILE_WITH}",
            )
        super()._refused(answer, code, write)

    # -- the session --

    def _challenge(self) -> AuthStep:
        return replace(_CODE, expires_at=self.now() + CODE_LASTS)

    async def close(self) -> None:
        self._session = None
        await super().close()

    async def auth(self, inputs: dict[str, str]) -> AuthStep | None:
        self.require_connected()
        pending = self.next_step()
        if pending is None:
            return None
        if pending.kind is AuthKind.CREDENTIALS:
            self._take_keys(inputs)
            await self._ask("GET", "/account")
            self.set_pending(self._challenge())
            return self.next_step()
        if pending.expires_at is not None and self.now() > pending.expires_at:
            self.reset_pending()
            raise ChallengeExpired()
        if not inputs.get("code"):
            await self._ask("POST", "/code")
            self.set_pending(replace(self._challenge(), hint="A code was sent by mail."))
            return self.next_step()
        found = await self._ask("POST", "/session", {"code": inputs["code"]})
        self._session = (found["session"], self.now() + SESSION_LASTS)
        self._method = inputs.get("method", "mail")
        self._mark_authenticated()
        return None

    @property
    def session_expires_at(self) -> datetime | None:
        return None if self._session is None else self._session[1]

    def require_order_session(self) -> None:
        """The service asks before it reserves an id: a session that is over sends nothing."""
        self.require_authenticated()
        if self._session is not None and self.now() < self._session[1]:
            return
        self._session = None
        self.set_pending(self._challenge())
        raise AuthRequired(self.next_step(), message="the session is over. Do the otp step.")

    def _ready(self) -> None:
        self.require_order_session()

    def _mark(self) -> str:
        return hashlib.sha256(self._key.encode()).hexdigest()

    def export_session(self) -> tuple[dict[str, str], datetime] | None:
        if self._session is None or not self.authenticated:
            return None
        token, until = self._session
        return {"token": token, "key": self._mark(), "method": self._method}, until

    def restore_session(self, values: Mapping[str, Any], expires_at: datetime) -> bool:
        self.require_connected()
        token, key = values.get("token"), values.get("key")
        if isinstance(token, str) and token and key == self._mark():
            if self._session is not None and self._session[0] == token and self.authenticated:
                return True
            if timedelta(0) < expires_at - self.now() <= SESSION_LASTS:
                self._session = (token, expires_at)
                self._method = str(values.get("method") or "")
                self._mark_authenticated()
                return True
        self.drop_session()
        return False

    def drop_session(self) -> None:
        self._session = None
        if self.authenticated:
            self.reset_pending()

    # -- orders --

    def _told(self, call: str, given: dict[str, str]) -> None:
        if path := os.environ.get(TOLD_FILE):
            with open(path, "a", encoding="utf-8") as lines:
                lines.write(json.dumps([call, given]) + "\n")

    def remember_send_times(self, times: Mapping[str, datetime]) -> None:
        self._told("times", {name: at.isoformat() for name, at in times.items()})
        self._times = dict(times)

    def remember_orders(self, orders: Mapping[str, tuple[str, OrderRequest]]) -> None:
        self._told("orders", {name: number for name, (number, _) in orders.items()})
        assert self._times is not None, "the core gave the orders before their send times"
        self._times = None
        for order_id, (number, order) in orders.items():
            if order_id not in self._acks:
                self._note(order_id, number, order)

    def _note(self, order_id: str, number: str, order: OrderRequest) -> None:
        self._sent[number] = (order_id, order)
        self._numbers[order_id] = number

    def _name_of(self, row: Mapping[str, Any]) -> str:
        """The core's id while the venue's order is still the one that was sent."""
        order_id, order = self._sent.get(str(row["id"]), ("", None))
        if order is None or ("type" in row and not _same(row, order)):
            return f"desk-{row['id']}"
        return order_id

    def _more(self, order: OrderRequest) -> dict[str, str]:
        """What the wire of an order has besides."""
        return {}

    async def submit(self, order: OrderRequest) -> OrderAck:
        self.require_order_session()
        ack = await self._send_order(order, self._more(order))
        self._note(order.client_order_id, str(ack.venue_order_id), order)
        return ack

    async def cancel(self, client_order_id: str) -> None:
        number = await self._to_cancel(client_order_id)
        await self._ask("DELETE", f"/order/{number}", order=client_order_id)

    async def _to_cancel(self, client_order_id: str) -> str:
        self.require_order_session()
        number = self._numbers.get(client_order_id)
        if number is None or self._sent[number][0] != client_order_id:
            raise UnknownOrderState(
                f"order '{client_order_id}' has no number here.", client_order_id=client_order_id
            )
        row = await self._ask("GET", f"/order/{number}", order=client_order_id)
        if self._name_of(row) != client_order_id or row["status"] in _OVER:
            raise UnknownOrderState(
                f"the venue's order {number} is not the open order '{client_order_id}'. Nothing "
                "was cancelled.",
                client_order_id=client_order_id,
            )
        return number

    async def find_order(self, order: OrderRequest, sent_at: datetime) -> OrderState | None:
        """The order by its content, or ``ORDER_UNKNOWN`` when two could be it."""
        self.require_order_session()
        if self.now().astimezone(_DESK_TIME).date() != sent_at.astimezone(_DESK_TIME).date():
            raise _unclear("day_over")  # the list holds the orders of the day
        found = []
        for row in await self._rows():
            name = self._name_of(row)
            if name == order.client_order_id:
                return self._state(row)
            made = datetime.fromisoformat(row["created"])
            if name == f"desk-{row['id']}" and _same(row, order) and made >= sent_at:
                found.append(self._state(row))
        if len(found) > 1:
            raise _unclear("ambiguous")
        return replace(found[0], client_order_id=order.client_order_id) if found else None


@dataclass(frozen=True)
class Gap:
    """Why there is no market data for a symbol."""

    reason: str = "the sandbox has no market data"
    band_known: bool = False


class BareVenue(CodedVenue):
    """A venue that takes LIMIT day orders and says so. It has no list of its instruments and no market
    data: it knows one instrument at a time and reports the gap."""

    async def instruments(self) -> list[Instrument]:
        raise ConnectorConfigError(f"{self.place} has no list of instruments.", field="instruments")

    async def instrument(self, symbol: str) -> Instrument:
        row = (await self._ask("GET", f"/instrument/{symbol}"))["instrument"]
        if row is None:
            raise ConnectorConfigError(f"{self.place} has no symbol '{symbol}'.", field="symbol")
        return self._instrument_of(row)

    async def market_gap(self, symbol: str) -> Gap | None:
        return Gap() if self.environment is Environment.SANDBOX else None

    def _more(self, order: OrderRequest) -> dict[str, str]:
        return {"tif": order.tif.value}


class ChecksFirst:
    """Before a venue: it takes no reduce-only order, and says so before the order counts as sent."""

    REASON = "reduce_only is not available here"

    def _takes(self, order: OrderRequest) -> None:
        if order.reduce_only:
            problem = {"field": "reduce_only", "message": self.REASON}
            raise ConstraintViolation(self.REASON, field="reduce_only", problems=[problem])

    async def check_order(self: Any, order: OrderRequest) -> None:
        self._ready()
        self._takes(order)
        check_constraints(await self.instrument(order.symbol), order)
        await self._ask("GET", "/account")

    async def check_cancel(self: Any, client_order_id: str) -> None:
        await self._to_cancel(client_order_id)

    async def submit(self, order: OrderRequest) -> OrderAck:
        self._takes(order)
        ack: OrderAck = await super().submit(order)  # type: ignore[misc]
        return ack


# ------------------------------------------------------------------------------ under a table's id


def is_coded(connector_id: str) -> bool:
    return connector_id.startswith("dnse")


def venue_class(
    connector_id: str, *, checks: bool = False, bare: bool = False, **attributes: Any
) -> Any:
    """A new class for one id of the order table, with its one environment and its host.

    ``checks``: with the two optional checks before a send (Spec 33 section 5.6). ``bare``: a
    ``BareVenue``.
    """
    row = ORDER_ROWS.get(connector_id)
    environment = (row.environment if row is not None else None) or Environment.SANDBOX
    base = BareVenue if bare else CodedVenue if is_coded(connector_id) else KeyedVenue
    host = DEMO_ENDPOINTS.get(connector_id, f"{connector_id}.example.com")
    values: dict[str, Any] = {
        "id": connector_id,
        "name": f"{connector_id} double",
        "hosts": {environment: (host,)},
        "base_urls": {environment: f"https://{host}"},
        "place": {"binance": "Binance", "dnse": "DNSE"}.get(
            connector_id.split("-")[0], "the venue"
        ),
        "capabilities": replace(base.capabilities, environments=(environment,)),
        **attributes,
    }
    return type("VenueDouble", (ChecksFirst, base) if checks else (base,), values)


#: One class for each sandbox id of the table, for tests that do not change it.
CLASSES: dict[str, Any] = {
    name: venue_class(name, **({"id_limit": 32} if name.startswith("okx") else {}))
    for name in ("binance-demo", "binance-sandbox", "okx-sandbox", "bybit-sandbox", "dnse-sandbox")
}


class _Entry:
    """The entry point of the package that a row of the order table names."""

    def __init__(self, cls: Any) -> None:
        row = ORDER_ROWS.get(cls.id)
        package = row.package if row is not None else f"test.{cls.id}"
        self.name, self.value, self._cls = cls.id, f"{package}:Venue", cls
        self.dist = SimpleNamespace(
            name=package, version="1.0.0", metadata={"Name": package}, read_text=lambda _: ""
        )

    def load(self) -> Any:
        return self._cls


def serve(patch: Any, *classes: Any) -> None:
    """Serve these classes as the installed packages of their rows, and count each as proved.

    ``patch`` is a ``pytest.MonkeyPatch``. A class that is not one of them is proved as ever.
    """
    entries = [_Entry(cls) for cls in classes]
    problem = install_proof.problem

    def proof(cls: type, package: str, *given: Any) -> str | None:
        return None if cls in classes else problem(cls, package, *given)

    patch.setattr(registry, "_entry_points", lambda: entries)
    patch.setattr(install_proof, "problem", proof)


def serve_all(*connector_ids: str, checks: bool = False, bare: bool = False) -> None:
    """Serve the classes of these ids, or of every sandbox id, to the end of this process: for the
    program of a test, never for the test itself. ``checks`` and ``bare`` as in ``venue_class``."""
    names = connector_ids or tuple(CLASSES)
    own = checks or bare
    classes = (
        venue_class(name, checks=checks, bare=bare) if own else CLASSES[name] for name in names
    )
    serve(SimpleNamespace(setattr=setattr), *classes)


def on_the_wire(patch: Any, exchange: Exchange) -> None:
    """Every request that would leave this process reaches ``exchange`` instead."""

    async def answer(_: Any, request: httpx.Request) -> httpx.Response:
        return exchange.handler(request)

    patch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", answer)


def on_mock(connector_id: str, answer: Answer, **attributes: Any) -> Any:
    """A class of its own whose requests reach ``answer``, whatever client it is given."""
    base = venue_class(connector_id, **attributes)

    class OnMock(base):  # type: ignore[misc, valid-type]
        def __init__(self, config: Any, http: Any = None, clock: Any = None) -> None:
            http = httpx.AsyncClient(transport=httpx.MockTransport(answer))
            super().__init__(config, http=http, clock=clock)

    return OnMock


def client(exchange: Exchange) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(exchange.handler))


#: Python loads this module at the start of every process whose ``PYTHONPATH`` has its folder. Below
#: ``httpx`` the venue answers in place of the network, and the connectors are served as soon as the
#: process loads the registry. The process of a live session gets a short environment, so the path
#: is given to it here.
_SITE = """
import importlib.abc
import importlib.util
import os
import sys

import httpx


async def answer(self, request):
    import venue_double

    kind = {"coded": @CODED@, "fills": @FILLS@, "bare": @BARE@}
    return venue_double.answer_from(@BOOK@, @WIRE@, request, **kind)


def serve(module):
    import venue_double

    venue_double.serve_all(*@IDS@, checks=@CHECKS@, bare=@BARE@)


def tell_time(module):
    import venue_double

    venue_double.tell_time(module)


def pass_on(module):
    real, path = module.child_env, os.environ["PYTHONPATH"]
    module.child_env = lambda *given: {**real(*given), "PYTHONPATH": path}


class After(importlib.abc.MetaPathFinder):
    does = {
        "vector_trading.connectors.registry": serve,
        "vector_trading.connectors.service": tell_time,
        "vector_trading.services.live_process": pass_on,
    }

    def find_spec(self, name, path=None, target=None):
        then = self.does.pop(name, None)
        if then is None:
            return None
        spec = importlib.util.find_spec(name)
        real = spec.loader.exec_module

        def exec_module(module):
            real(module)
            then(module)

        spec.loader.exec_module = exec_module
        return spec


sys.meta_path.insert(0, After())
httpx.AsyncHTTPTransport.handle_async_request = answer
"""


def write_site(
    site: Path,
    book: Path,
    wire: Path,
    *connector_ids: str,
    fills: bool = False,
    checks: bool = False,
    bare: bool = False,
) -> str:
    """Make ``site`` the folder of a stand-in venue; the ``PYTHONPATH`` of a process that uses it.

    ``book`` holds the venue's orders between the processes and ``wire`` has one line for each
    request: its method, its host and its path. ``fills``: an open order whose price reaches the
    venue's is filled when somebody next reads the account or its lists. ``checks`` and ``bare`` as in
    ``venue_class``.
    """
    site.mkdir(parents=True, exist_ok=True)
    text = _SITE
    given = {
        "BOOK": str(book),
        "WIRE": str(wire),
        "CODED": any(is_coded(name) for name in connector_ids),
        "IDS": connector_ids,
        "FILLS": fills,
        "CHECKS": checks,
        "BARE": bare,
    }
    for name, value in given.items():
        text = text.replace(f"@{name}@", repr(value))
    (site / "sitecustomize.py").write_text(text, encoding="utf-8")
    here = Path(__file__).resolve().parent
    return os.pathsep.join([str(site), str(here), str(here.parents[1])])


def answer_from(
    book: str, wire: str, request: httpx.Request, *, coded: bool, fills: bool, bare: bool = False
) -> httpx.Response:
    """The answer of the venue whose state is the file ``book``."""
    with open(wire, "a", encoding="utf-8") as lines:
        lines.write(f"{request.method} {request.url.host} {request.url.path}\n")
    venue = Exchange(wall_clock, coded=coded, bare=bare)
    kept = Path(book)
    venue.settles = True
    if kept.exists():
        venue.load(kept)
    if fills and not request.url.path.startswith("/order/") and request.url.path != "/order":
        for row in venue.orders.values():
            if row["status"] == "NEW" and venue.reached(row):
                venue.fill(row["id"])
    try:
        return venue.handler(request)
    finally:
        venue.save(kept)
