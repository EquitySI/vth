"""Spec 35 sections 5 to 11: the runtime over the fake connector, no sleep and no network."""

from __future__ import annotations

import asyncio
import functools
import json
import logging
import stat
from collections.abc import Awaitable, Callable, Iterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, ClassVar

import pytest
from exec_algos import TEST_ALGOS, EvenSlices, in_core

from vector_trading.connectors.credentials import MemoryStore
from vector_trading.connectors.errors import UnknownOrderState
from vector_trading.connectors.fake import FakeConnector
from vector_trading.connectors.models import (
    Constraints,
    OrderType,
    Quote,
    Side,
    TimeInForce,
)
from vector_trading.connectors.service import ConnectorService
from vector_trading.services.execution import (
    Bar,
    Child,
    ExecutionNoProfile,
    ExecutionParam,
    ExecutionParentConflict,
    ExecutionRuntime,
    ExecutionSliceTooSmall,
    ExecutionUnfilled,
    FakeClock,
    Finish,
    ParentOrder,
    ParentState,
    PriceRule,
    Send,
    Slice,
    Snapshot,
    Window,
)
from vector_trading.services.execution import journal as journal_module
from vector_trading.services.execution import runtime as runtime_module
from vector_trading.services.execution.journal import ExecJournal, journal_path

T0 = datetime(2026, 1, 5, 9, 0, tzinfo=UTC)
CREDS = {"api_key": "public-key-1234", "api_secret": "secret-value-1234"}
TARGET = "fake:main"
CONSTRAINTS = Constraints(
    symbol="BTCUSDT",
    tick_size=Decimal("0.01"),
    step_size=Decimal("0.001"),
    min_qty=Decimal("0.001"),
    max_qty=Decimal("1000"),
    min_notional=Decimal("10"),
)
WINDOW = Window(T0, T0 + timedelta(minutes=30), timedelta(minutes=5))
TOUCH = Quote("BTCUSDT", Decimal("30990"), Decimal("31010"), Decimal("5"), Decimal("5"), T0)


@pytest.fixture(autouse=True)
def _algorithms() -> Iterator[None]:
    with in_core(*TEST_ALGOS):
        yield


class MemoryFake(FakeConnector):
    """The fake with its order book in memory, whatever the process environment says."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        kwargs["root"] = None
        super().__init__(*args, **kwargs)


class NoQuoteMemoryFake(MemoryFake):
    """A venue whose capability says it has no touch; the service never asks it."""

    capabilities = replace(FakeConnector.capabilities, supports_quote=False)

    async def quote(self, symbol: str, *, at: datetime | None = None) -> Quote | None:
        return None


class FixedSource:
    """A ``MarketSource`` with fixed constraints, touch, history and reference price."""

    def __init__(
        self,
        *,
        quote: Quote | None = None,
        reference: Decimal | None = Decimal("31000"),
        history: tuple[Bar, ...] = (),
        on_snapshot: Callable[[datetime], None] | None = None,
        constraints: Constraints = CONSTRAINTS,
    ) -> None:
        self.quote = quote
        self.reference = reference
        self._history = history
        self.on_snapshot = on_snapshot
        self.constraints_value = constraints
        self.history_calls = 0

    async def constraints(self, target: str, symbol: str) -> Constraints:
        del target, symbol
        return self.constraints_value

    async def history(self, target: str, symbol: str, *, before: datetime) -> tuple[Bar, ...]:
        del target, symbol
        self.history_calls += 1
        return tuple(item for item in self._history if item[0] < before)

    async def snapshot(self, target: str, symbol: str, at: datetime) -> Snapshot:
        del target, symbol
        if self.on_snapshot is not None:
            self.on_snapshot(at)
        quote = None if self.quote is None else replace(self.quote, at=at)
        return _snapshot(at, quote, self.reference, self._history)


def _snapshot(
    at: datetime, quote: Quote | None, reference: Decimal | None, history: tuple[Bar, ...]
) -> Snapshot:
    return Snapshot(
        at=at,
        constraints=CONSTRAINTS,
        quote=quote,
        history=tuple(item for item in history if item[0] < at),
        reference_price=reference,
    )


def sync(func: Callable[..., Awaitable[None]]) -> Callable[..., None]:
    @functools.wraps(func)
    def wrapper(*args: Any, **kwargs: Any) -> None:
        asyncio.run(func(*args, **kwargs))  # type: ignore[arg-type]

    return wrapper


async def make_service(
    home: Path,
    clock: FakeClock,
    *,
    service_cls: type[ConnectorService] = ConnectorService,
    max_order_value: Decimal = Decimal("10000"),
    venue_cls: type[MemoryFake] = MemoryFake,
) -> ConnectorService:
    service = service_cls(
        home,
        store=MemoryStore(),
        clock=clock,
        monotonic=lambda: 0.0,
        connectors={"fake": venue_cls},
        order_proof=lambda connector_id, cls: None,
    )
    service.add_account(
        TARGET,
        environment="sandbox",
        fields=CREDS,
        max_order_value=max_order_value,
        caps_currency="USDT",
    )
    await service.auth(TARGET)
    return service


def parent(algo: str = "even-slices", **changes: object) -> ParentOrder:
    values: dict[str, object] = {
        "parent_id": "exec-1",
        "account": TARGET,
        "symbol": "BTCUSDT",
        "side": Side.BUY,
        "qty": Decimal("0.3"),
        "limit_price": None,
        "window": WINDOW,
        "algo": algo,
        "options": {},
    }
    values.update(changes)
    return ParentOrder(**values)  # type: ignore[arg-type]


def runtime(service: ConnectorService, source: FixedSource, clock: FakeClock, home: Path):
    return ExecutionRuntime(service, source, clock, clock.sleep_until, home)


def vwap_history() -> tuple[Bar, ...]:
    """Four prior sessions with a heavier third bucket, for VWAP profile tests."""
    history: list[Bar] = []
    for day in range(4, 0, -1):
        start = datetime(2026, 1, 5, 9, 0, tzinfo=UTC) - timedelta(days=day)
        for index, volume in enumerate((1, 1, 10, 1, 1, 1)):
            history.append(
                (
                    start + timedelta(minutes=5 * (index + 1)),
                    Decimal("100"),
                    Decimal(str(volume)),
                )
            )
    return tuple(history)


def journal_rows(home: Path) -> list[dict[str, Any]]:
    path = journal_path(home, "fake", "main")
    return [json.loads(line) for line in path.read_text().splitlines()]


def audit_rows(service: ConnectorService) -> list[dict[str, Any]]:
    return service.audit(TARGET).read()


def writes(service: ConnectorService) -> int:
    venue: Any = service._open[TARGET]
    return int(venue.transport.writes)


@sync
async def test_dry_run_plans_and_sends_nothing(tmp_path: Path) -> None:
    clock = FakeClock(T0)
    service = await make_service(tmp_path, clock)
    report = await runtime(service, FixedSource(), clock, tmp_path).run(parent())
    assert report["state"] == "PLANNED"
    assert report["dry_run"] is True
    assert report["slices"][0]["plan_status"] == "would_submit"
    assert all(item["would_submit"] is True for item in report["slices"])
    assert all(item["order_status"] is None for item in report["slices"])
    assert writes(service) == 0
    assert all(row["dry_run"] is True and row["sent"] is False for row in audit_rows(service))
    rows = journal_rows(tmp_path)
    assert [row["row"] for row in rows] == ["plan", "run_started"]
    plan = rows[0]
    assert plan["content_hash"] == report["journal"]["plan_hash"]
    assert len(plan["content_hash"]) == 64
    assert plan["contract_revision"] == 2
    assert plan["window"] == {
        "start": "2026-01-05T09:00:00Z",
        "end": "2026-01-05T09:30:00Z",
        "interval": 300,
    }
    assert plan["slices"][0]["qty"] == "0.05"
    assert plan["slices"][0]["price"] is None
    assert plan["slices"][0]["weight"] is None


@sync
async def test_a_market_child_without_a_reference_price_is_refused(tmp_path: Path) -> None:
    """No touch and no closed bar: EXEC_PARAM, zero submits, and a report; never a made-up price."""
    clock = FakeClock(T0)
    service = await make_service(tmp_path, clock)
    order = parent("market", qty=Decimal("0.01"))
    source = FixedSource(reference=None)

    report = await runtime(service, source, clock, tmp_path).run(order, dry_run=False)
    assert report["state"] == "STOPPED"
    assert report["reference_price"] is None
    error = report["errors"][0]
    assert error["code"] == "EXEC_PARAM"
    assert error["details"]["field"] == "reference_price"
    assert error["details"]["value"] is None
    assert report["slices"][0]["plan_status"] == "not_sent"
    assert report["totals"]["sent"] == 0
    assert writes(service) == 0
    assert audit_rows(service) == []
    assert [row["row"] for row in journal_rows(tmp_path)] == [
        "plan",
        "run_started",
        "run_stopped",
    ]

    dry = await runtime(service, source, clock, tmp_path).run(order)
    assert dry["state"] == "PLANNED"
    assert dry["errors"][0]["code"] == "EXEC_PARAM"
    assert dry["errors"][0]["details"]["field"] == "reference_price"
    assert dry["slices"][0]["plan_status"] == "skipped"
    assert dry["totals"]["skipped"] == 1 and dry["totals"]["sent"] == 0
    assert writes(service) == 0


@sync
async def test_live_twap_fills_and_every_child_has_an_audit_row(tmp_path: Path) -> None:
    clock = FakeClock(T0)
    service = await make_service(tmp_path, clock)
    report = await runtime(service, FixedSource(), clock, tmp_path).run(parent(), dry_run=False)
    assert report["state"] == "DONE"
    assert Decimal(report["filled_qty"]) == Decimal("0.3")
    assert Decimal(report["unfilled_qty"]) == Decimal("0")
    assert report["totals"]["sent"] == 6
    assert writes(service) == 6
    submits = [row for row in audit_rows(service) if row["action"] == "submit"]
    assert len(submits) == 6
    assert all(row["sent"] is True for row in submits)
    assert [row["client_order_id"] for row in submits] == [
        f"exec-1-{index:04d}" for index in range(6)
    ]
    assert all(item["reference_price"] == "31000" for item in report["slices"])
    path = journal_path(tmp_path, "fake", "main")
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


@sync
async def test_a_limit_parent_rests_then_expires_and_cancels(tmp_path: Path) -> None:
    clock = FakeClock(T0)
    service = await make_service(tmp_path, clock)
    order = parent(
        "limit",
        qty=Decimal("0.3"),
        limit_price=Decimal("31000"),
        window=Window(T0, T0 + timedelta(minutes=5), timedelta(minutes=5)),
    )
    with pytest.raises(ExecutionUnfilled) as caught:
        await runtime(service, FixedSource(), clock, tmp_path).run(order, dry_run=False)
    report = caught.value.details
    assert caught.value.code == "EXEC_UNFILLED"
    assert report["schema"] == "vt.exec.run.v1"
    assert report["state"] == "EXPIRED"
    assert report["errors"][-1]["code"] == "EXEC_UNFILLED"
    assert report["filled_qty"] == "0"
    assert report["slices"][0]["order_status"] == "CANCELED"
    assert report["errors"][-1]["exit_code"] == 1
    assert set(report) >= {
        "schema",
        "parent_id",
        "attempt",
        "state",
        "algo",
        "profile",
        "connector",
        "account",
        "symbol",
        "side",
        "qty",
        "window",
        "filled_qty",
        "unfilled_qty",
        "reference_price",
        "halted",
        "dry_run",
        "slices",
        "totals",
        "errors",
        "journal",
    }
    assert report["totals"]["planned"] == 1
    assert len(report["journal"]["plan_hash"]) == 64
    actions = [row["action"] for row in audit_rows(service)]
    assert actions == ["submit", "cancel"]
    assert clock.now >= order.window.end


@sync
async def test_a_cancel_failure_stops_without_touching_a_slice_row(
    tmp_path: Path,
) -> None:
    from vector_trading.connectors.errors import VenueUnavailable

    class BadCancel(MemoryFake):
        async def cancel(self, client_order_id: str) -> None:
            raise VenueUnavailable("the fake venue cannot cancel.")

    clock = FakeClock(T0)
    service = await make_service(tmp_path, clock, venue_cls=BadCancel)
    order = parent(
        "limit",
        limit_price=Decimal("31000"),
        window=Window(T0, T0 + timedelta(minutes=5), timedelta(minutes=5)),
    )
    report = await runtime(service, FixedSource(), clock, tmp_path).run(order, dry_run=False)
    assert report["state"] == "STOPPED"
    assert report["errors"][-1]["code"] == "VENUE_UNAVAILABLE"
    assert all(item["plan_status"] == "sent" for item in report["slices"])


@sync
async def test_a_halt_between_slice_3_and_4_writes_nothing_after_it(tmp_path: Path) -> None:
    clock = FakeClock(T0)
    service = await make_service(tmp_path, clock)

    def halt(at: datetime) -> None:
        if at == order.window.start + timedelta(minutes=15):
            service.halt(TARGET, reason="mid-window")

    order = parent()
    source = FixedSource(on_snapshot=halt)
    report = await runtime(service, source, clock, tmp_path).run(order, dry_run=False)
    assert report["state"] == "STOPPED"
    assert report["halted"] is True
    assert report["errors"][0]["code"] == "CONNECTOR_HALTED"
    assert Decimal(report["filled_qty"]) == Decimal("0.15")
    assert writes(service) == 3
    submits = [row for row in audit_rows(service) if row["action"] == "submit"]
    assert [row["sent"] for row in submits] == [True, True, True, False]
    assert [item["plan_status"] for item in report["slices"]] == [
        "sent",
        "sent",
        "sent",
        "failed",
        "not_sent",
        "not_sent",
    ]
    rows = journal_rows(tmp_path)
    assert not any(row["row"] == "slice_failed" for row in rows)
    stopped = [row for row in rows if row["row"] == "run_stopped"]
    assert stopped and stopped[-1]["code"] == "CONNECTOR_HALTED"


@sync
async def test_a_duplicate_with_other_content_stops_on_its_own_journal_row(
    tmp_path: Path,
) -> None:
    clock = FakeClock(T0)
    service = await make_service(tmp_path, clock)
    engine = runtime(service, FixedSource(), clock, tmp_path)
    await engine.run(parent(), dry_run=False)
    sent = writes(service)
    journal_path(tmp_path, "fake", "main").unlink()
    report = await engine.run(parent(qty=Decimal("0.6")), dry_run=False)
    assert report["state"] == "STOPPED"
    assert report["errors"][0]["code"] == "ORDER_DUPLICATE"
    assert writes(service) == sent
    rows = journal_rows(tmp_path)
    assert not any(row["row"] == "slice_failed" for row in rows)
    stopped = [row for row in rows if row["row"] == "run_stopped"]
    assert stopped and stopped[-1]["code"] == "ORDER_DUPLICATE"


@sync
async def test_a_cap_refusal_skips_and_keeps_later_slices(tmp_path: Path) -> None:
    clock = FakeClock(T0)
    service = await make_service(tmp_path, clock, max_order_value=Decimal("150"))
    order = parent("weighted-slices", qty=Decimal("0.03"))
    # Bucket 2 carries ten times the volume, so its slice breaks the cap; the others do not.
    with pytest.raises(ExecutionUnfilled) as caught:
        await runtime(service, FixedSource(history=vwap_history()), clock, tmp_path).run(
            order, dry_run=False
        )
    report = caught.value.details
    statuses = [item["plan_status"] for item in report["slices"]]
    assert statuses[2] == "skipped"
    assert statuses[3] == "sent"
    assert statuses[4] == "sent"
    assert report["totals"]["skipped"] >= 1
    assert report["state"] == "EXPIRED"
    assert report["errors"][0]["code"] == "ORDER_CONSTRAINT"


@sync
async def test_a_vwap_dry_run_before_the_window_still_plans_the_profile(
    tmp_path: Path,
) -> None:
    clock = FakeClock(T0 - timedelta(hours=1))
    service = await make_service(tmp_path, clock)
    report = await runtime(service, FixedSource(history=vwap_history()), clock, tmp_path).run(
        parent("weighted-slices", qty=Decimal("0.03"))
    )
    assert report["state"] == "PLANNED"
    assert report["profile"] == "volume"
    assert all(item["plan_status"] == "would_submit" for item in report["slices"])
    assert writes(service) == 0
    plan = [row for row in journal_rows(tmp_path) if row["row"] == "plan"][0]
    weights = [Decimal(item["weight"]) for item in plan["slices"]]
    assert all(isinstance(item["weight"], str) for item in plan["slices"])
    assert sum(weights, Decimal("0")) == Decimal("1")
    assert plan["profile"] == "volume"


@sync
async def test_a_rerun_repeats_the_ids_as_duplicates(tmp_path: Path) -> None:
    clock = FakeClock(T0)
    service = await make_service(tmp_path, clock)
    engine = runtime(service, FixedSource(), clock, tmp_path)
    first = await engine.run(parent(), dry_run=False)
    assert first["state"] == "DONE"
    sent_writes = writes(service)
    second = await engine.run(parent(), dry_run=False)
    assert second["attempt"] == 2
    assert second["state"] == "DONE"
    assert all(item["duplicate"] for item in second["slices"])
    assert second["totals"]["duplicate"] == 6
    assert writes(service) == sent_writes
    assert second["journal"]["plan_hash"] == first["journal"]["plan_hash"]


@sync
async def test_a_truncated_plan_row_sends_nothing(tmp_path: Path) -> None:
    clock = FakeClock(T0)
    service = await make_service(tmp_path, clock)
    engine = runtime(service, FixedSource(), clock, tmp_path)
    await engine.run(parent())
    path = journal_path(tmp_path, "fake", "main")
    raw = path.read_bytes()
    first_newline = raw.index(b"\n")
    path.write_bytes(raw[: first_newline - 1] + raw[first_newline:])
    with pytest.raises(ExecutionParentConflict) as caught:
        await engine.run(parent(), dry_run=False)
    assert caught.value.details["reason"] == "plan_unreadable"
    assert caught.value.details["path"] == str(path)
    assert writes(service) == 0


@sync
async def test_an_unknown_journal_row_is_skipped_with_a_warning(
    tmp_path: Path, caplog: Any
) -> None:
    clock = FakeClock(T0)
    service = await make_service(tmp_path, clock)
    engine = runtime(service, FixedSource(), clock, tmp_path)
    await engine.run(parent())
    path = journal_path(tmp_path, "fake", "main")
    with path.open("a", encoding="utf-8") as handle:
        handle.write('{"schema":"future","row":"a-newer-row"}\n')
    with caplog.at_level("WARNING"):
        report = await engine.run(parent(), dry_run=False)
    assert report["state"] == "DONE"
    assert any("unknown row" in record.getMessage() for record in caplog.records)


@sync
async def test_a_plan_row_missing_a_required_field_sends_nothing(tmp_path: Path) -> None:
    clock = FakeClock(T0)
    service = await make_service(tmp_path, clock)
    engine = runtime(service, FixedSource(), clock, tmp_path)
    await engine.run(parent())
    path = journal_path(tmp_path, "fake", "main")
    rows = path.read_text().splitlines()
    plan = json.loads(rows[0])
    plan.pop("slices")
    rows[0] = json.dumps(plan, sort_keys=True, separators=(",", ":"))
    path.write_text("\n".join(rows) + "\n")
    with pytest.raises(ExecutionParentConflict) as caught:
        await engine.run(parent(), dry_run=False)
    assert caught.value.details["reason"] == "plan_unreadable"
    assert caught.value.details["line"] == 1
    assert writes(service) == 0


#: The journal of a ``twap`` parent whose process died after child 0 was sent, byte for byte as it
#: was written before the row ``slice_priced`` existed.
OLD_JOURNAL = (
    '{"account":"main","algo":"twap","at":"2026-01-05T09:00:00Z","attempt":1,"connector":"fake",'
    '"content_hash":"%s","contract_revision":1,"options":{},"parent_id":"exec-1","profile":"uniform",'
    '"qty":"0.2","row":"plan","schema":"vt.exec.journal.v1","side":"BUY","slices":['
    '{"due_at":"2026-01-05T09:00:00Z","index":0,"price":null,"price_rule":"market","qty":"0.1",'
    '"weight":null},{"due_at":"2026-01-05T09:05:00Z","index":1,"price":null,"price_rule":"market",'
    '"qty":"0.1","weight":null}],"symbol":"BTCUSDT","window":{"end":"2026-01-05T09:10:00Z",'
    '"interval":300,"start":"2026-01-05T09:00:00Z"}}\n'
    '{"at":"2026-01-05T09:00:00Z","attempt":1,"dry_run":false,"parent_id":"exec-1",'
    '"profile":"uniform","row":"run_started","schema":"vt.exec.journal.v1"}\n'
    '{"at":"2026-01-05T09:00:00Z","attempt":1,"client_order_id":"exec-1-0000","duplicate":false,'
    '"index":0,"order_status":"FILLED","parent_id":"exec-1","price":null,"qty":"0.1",'
    '"reference_price":"31000","row":"slice_sent","schema":"vt.exec.journal.v1"}\n'
)


@sync
async def test_a_journal_from_before_the_priced_row_still_loads(tmp_path: Path) -> None:
    clock = FakeClock(T0)
    service = await make_service(tmp_path, clock)
    engine = runtime(service, FixedSource(), clock, tmp_path)
    order = parent(
        "twap",
        qty=Decimal("0.2"),
        window=Window(T0, T0 + timedelta(minutes=10), timedelta(minutes=5)),
    )
    with in_core(EvenSlices("twap")):
        digest = (await engine.run(order))["journal"]["plan_hash"]
        path = journal_path(tmp_path, "fake", "main")
        path.write_text(OLD_JOURNAL % digest, encoding="utf-8")
        report = await engine.run(order, dry_run=False)
    assert (report["attempt"], report["state"]) == (2, "DONE")
    assert writes(service) == 2
    assert [row["row"] for row in journal_rows(tmp_path)][3:] == [
        "run_started",
        "slice_priced",
        "slice_sent",
        "slice_priced",
        "slice_sent",
        "run_done",
    ]


@sync
async def test_a_child_is_in_the_journal_as_priced_before_it_is_sent(tmp_path: Path) -> None:
    """The row is on disk when the service is asked, and it holds the whole order."""
    seen: list[dict[str, Any]] = []

    class Looking(MemoryFake):
        async def submit(self, request: Any) -> Any:
            seen.append(journal_rows(tmp_path)[-1])
            return await super().submit(request)

    clock = FakeClock(T0)
    service = await make_service(tmp_path, clock, venue_cls=Looking)
    order = parent("even-slices", limit_price=Decimal("31000.50"), qty=Decimal("0.6"))
    with pytest.raises(ExecutionUnfilled):
        await runtime(service, FixedSource(), clock, tmp_path).run(order, dry_run=False)
    assert len(seen) == 6
    fields = ("row", "index", "client_order_id", "qty", "price", "order_type", "tif")
    assert [seen[1][name] for name in fields] == [
        "slice_priced",
        1,
        "exec-1-0001",
        "0.1",
        "31000.50",
        "LIMIT",
        "IOC",
    ]


@pytest.mark.parametrize(
    "change",
    [
        {"index": 9},
        {"index": True},
        {"index": None},
        {"qty": "0.06"},
        {"qty": 0.05},
        {"qty": "many"},
        {"price": 31000},
        {"order_type": "LIMIT"},
        {"tif": "NEVER"},
    ],
    ids=str,
)
@sync
async def test_a_priced_row_that_is_no_child_of_the_plan_sends_nothing(
    tmp_path: Path, change: dict[str, Any]
) -> None:
    """What was handed over cannot be proven, so the rerun stops before it sends."""
    clock = FakeClock(T0)
    service = await make_service(tmp_path, clock)
    engine = runtime(service, FixedSource(), clock, tmp_path)
    await engine.run(parent())
    path = journal_path(tmp_path, "fake", "main")
    row = {
        "row": "slice_priced",
        "parent_id": "exec-1",
        "index": 0,
        "qty": "0.05",
        "price": None,
        "order_type": "MARKET",
        "tif": "DAY",
    }
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps({**row, **change}) + "\n")
    with pytest.raises(ExecutionParentConflict) as caught:
        await engine.run(parent(), dry_run=False)
    assert caught.value.details["reason"] == "plan_unreadable"
    assert caught.value.details["line"] == 3
    assert writes(service) == 0


def test_a_child_is_repeated_from_the_first_row_of_its_own_parent(tmp_path: Path) -> None:
    """One file holds every parent of the account."""
    slices = (Slice(0, T0, Decimal("0.3"), PriceRule.TOUCH_JOIN, None),)
    journal = ExecJournal(tmp_path / "one.exec.jsonl")
    for parent_id, price in (("other", "1"), ("exec-1", "2"), ("exec-1", "3")):
        journal.append(
            {
                "row": "slice_priced",
                "parent_id": parent_id,
                "index": 0,
                "qty": "0.3",
                "price": price,
                "order_type": "LIMIT",
                "tif": "GTC",
            }
        )
        journal.append(
            {
                "row": "slice_sent",
                "parent_id": parent_id,
                "client_order_id": f"{parent_id}-0000",
                "order_status": "NEW",
            }
        )
    rows = journal.read()
    assert journal.priced(rows, "exec-1", slices) == {
        0: Child(0, Decimal("0.3"), Decimal("2"), OrderType.LIMIT, TimeInForce.GTC)
    }
    assert journal.sent(rows, "exec-1") == {"exec-1-0000": "NEW"}


def test_a_row_is_whole_on_disk_when_a_write_takes_a_part(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = journal_module.os.write
    monkeypatch.setattr(journal_module.os, "write", lambda fd, data: real(fd, bytes(data)[:7]))
    journal = ExecJournal(tmp_path / "one.exec.jsonl")
    row = {"row": "run_done", "parent_id": "exec-1", "message": "a whole row, not seven bytes"}
    journal.append(row)
    assert journal.path.read_text() == json.dumps(row, sort_keys=True, separators=(",", ":")) + "\n"


@sync
async def test_no_touch_after_the_window_still_cancels_what_rests(tmp_path: Path) -> None:
    """Child 0 rests; the market data for child 1 comes after the window's end and has no touch. The
    run is over, not stopped, and child 0 does not outlive it (EXE-R11)."""
    clock = FakeClock(T0)
    service = await make_service(tmp_path, clock)
    source = FixedSource(quote=TOUCH)

    def late(at: datetime) -> None:
        if at >= T0 + timedelta(minutes=5):
            source.quote = None
            clock.set(T0 + timedelta(minutes=20))

    source.on_snapshot = late
    order = parent(
        "follow-touch",
        qty=Decimal("0.2"),
        window=Window(T0, T0 + timedelta(minutes=10), timedelta(minutes=5)),
    )
    with pytest.raises(ExecutionUnfilled) as caught:
        await runtime(service, source, clock, tmp_path).run(order, dry_run=False)
    assert submits(service) == ["exec-1-0000"]
    assert await service.open_orders(TARGET) == []
    assert caught.value.details["slices"][0]["order_status"] == "CANCELED"


class MinimalAlgo:
    """A structural algorithm with no optional planner: the runtime must use ``plan`` only."""

    name = "market"
    version = "1.0.0"
    options_schema: ClassVar[dict[str, str]] = {}
    contract_revision = 1

    def validate(self, parent: ParentOrder, constraints: Constraints) -> None:
        del parent, constraints

    def plan(self, parent: ParentOrder, constraints: Constraints) -> tuple[Slice, ...]:
        del constraints
        return (
            Slice(
                index=0,
                due_at=parent.window.start,
                qty=parent.qty,
                price_rule=PriceRule.MARKET,
                price=None,
            ),
        )

    def decide(self, snapshot: Snapshot, state: ParentState) -> Any:
        del snapshot
        if state.next_index >= 1:
            return Finish("plan-complete")
        return Send(
            Child(
                index=0,
                qty=state.parent.qty,
                price=None,
                order_type=OrderType.MARKET,
                tif=TimeInForce.DAY,
            )
        )


@sync
async def test_a_one_shot_dry_run_has_no_interval(tmp_path: Path) -> None:
    clock = FakeClock(T0)
    service = await make_service(tmp_path, clock)
    order = parent("market", window=Window(T0, T0 + timedelta(minutes=5)))
    report = await runtime(service, FixedSource(), clock, tmp_path).run(order)
    assert report["state"] == "PLANNED"
    assert report["window"]["interval"] is None
    assert report["slices"][0]["plan_status"] == "would_submit"
    plan = [row for row in journal_rows(tmp_path) if row["row"] == "plan"][0]
    assert plan["window"]["interval"] is None


@sync
async def test_an_algorithm_without_a_history_planner_uses_plan_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: Any
) -> None:
    clock = FakeClock(T0)
    service = await make_service(tmp_path, clock)
    source = FixedSource()
    monkeypatch.setattr(runtime_module, "get_algo", lambda name: MinimalAlgo())
    order = parent("market", window=Window(T0, T0 + timedelta(minutes=5)))
    with caplog.at_level(logging.WARNING):
        report = await runtime(service, source, clock, tmp_path).run(order)
    assert report["state"] == "PLANNED"
    assert report["slices"][0]["plan_status"] == "would_submit"
    assert source.history_calls == 0
    assert caplog.records == []


@sync
async def test_a_none_history_planner_falls_back_to_plan_and_refuses(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class NoProfileAlgo(MinimalAlgo):
        name = "vwap"
        plan_with_history = None

        def plan(self, parent: ParentOrder, constraints: Constraints) -> tuple[Slice, ...]:
            del constraints
            raise ExecutionNoProfile(
                "algorithm 'vwap' has no profile; use --fallback twap.",
                details={
                    "symbol": parent.symbol,
                    "sessions": 0,
                    "empty_buckets": [],
                },
            )

    clock = FakeClock(T0)
    service = await make_service(tmp_path, clock)
    source = FixedSource()
    monkeypatch.setattr(runtime_module, "get_algo", lambda name: NoProfileAlgo())
    order = parent("vwap", window=Window(T0, T0 + timedelta(minutes=30)))
    with pytest.raises(ExecutionNoProfile) as caught:
        await runtime(service, source, clock, tmp_path).run(order)
    assert caught.value.code == "EXEC_NO_PROFILE"
    assert source.history_calls == 0


@sync
async def test_the_same_parent_id_with_other_content_conflicts(tmp_path: Path) -> None:
    clock = FakeClock(T0)
    service = await make_service(tmp_path, clock)
    engine = runtime(service, FixedSource(), clock, tmp_path)
    await engine.run(parent())
    with pytest.raises(ExecutionParentConflict) as caught:
        await engine.run(parent(qty=Decimal("0.6")), dry_run=False)
    assert caught.value.details["reason"] == "content_mismatch"
    assert writes(service) == 0


@sync
async def test_reference_price_is_recorded_per_child(tmp_path: Path) -> None:
    clock = FakeClock(T0)
    service = await make_service(tmp_path, clock)
    report = await runtime(service, FixedSource(), clock, tmp_path).run(
        parent("market", window=Window(T0, T0 + timedelta(minutes=5), timedelta(minutes=5))),
        dry_run=False,
    )
    assert report["state"] == "DONE"
    assert report["slices"][0]["reference_price"] == "31000"
    assert report["reference_price"] == "31000"
    row = [item for item in journal_rows(tmp_path) if item["row"] == "slice_sent"][0]
    assert row["reference_price"] == "31000"


@sync
async def test_execution_runtime_only_calls_service(tmp_path: Path) -> None:
    """Removing the ``service.submit`` call and reaching the venue directly turns this red."""

    class Exploding(ConnectorService):
        async def submit(self, *args: Any, **kwargs: Any) -> Any:
            raise RuntimeError("service.submit reached")

    clock = FakeClock(T0)
    service = await make_service(tmp_path, clock, service_cls=Exploding)
    engine = runtime(service, FixedSource(), clock, tmp_path)
    with pytest.raises(RuntimeError, match=r"service\.submit reached"):
        await engine.run(parent(), dry_run=False)
    assert writes(service) == 0


def test_runtime_and_algos_import_no_connector_door() -> None:
    root = Path(__file__).resolve().parents[2] / "vector_trading" / "services" / "execution"
    files = [root / "runtime.py", *sorted((root / "algos").glob("*.py"))]
    forbidden = (
        "vector_trading.connectors.base",
        "vector_trading.connectors.fake",
        "vector_trading.connectors.venues",
        "import httpx",
        "vector_trading.connectors.service",
    )
    for path in files:
        if path.name == "runtime.py":
            continue  # the runtime holds the service handle by design; it imports no venue
        text = path.read_text()
        for marker in forbidden:
            assert marker not in text, f"{path.name} imports {marker}"


@sync
async def test_a_one_shot_market_below_min_notional_reports_a_stop(tmp_path: Path) -> None:
    clock = FakeClock(T0)
    service = await make_service(tmp_path, clock)
    order = parent(
        "market",
        qty=Decimal("0.001"),
        window=Window(T0, T0 + timedelta(minutes=5)),
    )
    report = await runtime(service, FixedSource(reference=Decimal("100")), clock, tmp_path).run(
        order, dry_run=False
    )
    assert report["state"] == "STOPPED"
    assert report["errors"][0]["code"] == "EXEC_SLICE_TOO_SMALL"
    details = report["errors"][0]["details"]
    assert details["n"] == 1
    assert details["qty"] == "0.001"
    assert details["max_n"] >= 0
    assert details["min_notional"] == "10"
    assert writes(service) == 0


@sync
async def test_a_halt_does_not_cancel_a_resting_child(tmp_path: Path) -> None:
    clock = FakeClock(T0)
    service = await make_service(tmp_path, clock)
    quote = Quote(
        "BTCUSDT",
        bid=Decimal("30999.95"),
        ask=Decimal("31000.05"),
        bid_size=Decimal("1"),
        ask_size=Decimal("1"),
        at=T0,
    )

    def halt(at: datetime) -> None:
        if at == T0 + timedelta(minutes=5):
            service.halt(TARGET, reason="mid-window")

    order = parent(
        "follow-touch",
        window=Window(T0, T0 + timedelta(minutes=10), timedelta(minutes=5)),
    )
    report = await runtime(
        service, FixedSource(quote=quote, on_snapshot=halt), clock, tmp_path
    ).run(order, dry_run=False)
    assert report["state"] == "STOPPED"
    assert report["halted"] is True
    assert writes(service) == 1
    actions = [row["action"] for row in audit_rows(service)]
    assert actions == ["submit", "submit"]
    assert "cancel" not in actions
    resting = report["slices"][0]
    assert resting["client_order_id"] == "exec-1-0000"
    assert resting["plan_status"] == "sent"
    assert resting["order_status"] == "NEW"
    assert resting["filled_qty"] == "0"


def submits(service: ConnectorService) -> list[str]:
    """The ids the connector service was asked to submit."""
    return [row["client_order_id"] for row in audit_rows(service) if row["action"] == "submit"]


@sync
async def test_slow_market_data_past_the_window_end_sends_nothing(tmp_path: Path) -> None:
    """The window ends at 09:10 and the market data takes 20 minutes: no order at 09:20."""
    clock = FakeClock(T0)
    service = await make_service(tmp_path, clock)
    source = FixedSource(on_snapshot=lambda at: clock.set(T0 + timedelta(minutes=20)))
    order = parent("market", window=Window(T0, T0 + timedelta(minutes=10)))
    with pytest.raises(ExecutionUnfilled) as caught:
        await runtime(service, source, clock, tmp_path).run(order, dry_run=False)
    report = caught.value.details
    assert submits(service) == []
    assert writes(service) == 0
    assert (report["state"], report["filled_qty"], report["unfilled_qty"]) == (
        "EXPIRED",
        "0",
        "0.3",
    )
    assert report["slices"][0]["plan_status"] == "not_sent"
    assert report["totals"]["not_sent"] == 1
    assert [row["row"] for row in journal_rows(tmp_path)] == ["plan", "run_started", "run_expired"]


@pytest.mark.parametrize(("seconds", "sent"), [(599, 1), (600, 0), (601, 0)])
@sync
async def test_a_child_goes_out_only_before_the_window_end(
    tmp_path: Path, seconds: int, sent: int
) -> None:
    clock = FakeClock(T0)
    service = await make_service(tmp_path, clock)
    source = FixedSource(on_snapshot=lambda at: clock.set(T0 + timedelta(seconds=seconds)))
    order = parent("market", window=Window(T0, T0 + timedelta(minutes=10)))
    try:
        report = await runtime(service, source, clock, tmp_path).run(order, dry_run=False)
    except ExecutionUnfilled as error:
        report = error.details
    assert len(submits(service)) == writes(service) == sent
    assert report["state"] == ("DONE" if sent else "EXPIRED")


@sync
async def test_a_slow_algorithm_past_the_window_end_keeps_what_was_filled(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Child 0 is filled, then the algorithm thinks past the end about child 1."""
    clock = FakeClock(T0)
    service = await make_service(tmp_path, clock)
    even = EvenSlices()

    class Slow:
        def __getattr__(self, name: str) -> Any:
            return getattr(even, name)

        def decide(self, snapshot: Snapshot, state: ParentState) -> Any:
            decision = even.decide(snapshot, state)
            if state.next_index == 1 and isinstance(decision, Send):
                clock.advance(minutes=20)
            return decision

    monkeypatch.setattr(runtime_module, "get_algo", lambda name: Slow())
    order = parent(window=Window(T0, T0 + timedelta(minutes=10), timedelta(minutes=5)))
    with pytest.raises(ExecutionUnfilled) as caught:
        await runtime(service, FixedSource(), clock, tmp_path).run(order, dry_run=False)
    report = caught.value.details
    assert submits(service) == ["exec-1-0000"]
    assert report["state"] == "EXPIRED"
    assert Decimal(report["filled_qty"]) == Decimal("0.15")
    assert Decimal(report["unfilled_qty"]) == Decimal("0.15")
    assert [item["plan_status"] for item in report["slices"]] == ["sent", "not_sent"]


@sync
async def test_a_slow_cancel_past_the_window_end_holds_the_next_child_back(tmp_path: Path) -> None:
    """Child 0 rests. Its cancel before child 1 is answered after the end."""
    clock = FakeClock(T0)

    class SlowCancel(MemoryFake):
        async def cancel(self, client_order_id: str) -> None:
            clock.advance(minutes=20)
            await super().cancel(client_order_id)

    service = await make_service(tmp_path, clock, venue_cls=SlowCancel)
    quote = Quote(
        "BTCUSDT",
        bid=Decimal("30999.95"),
        ask=Decimal("31000.05"),
        bid_size=Decimal("1"),
        ask_size=Decimal("1"),
        at=T0,
    )
    order = parent(
        "follow-touch",
        window=Window(T0, T0 + timedelta(minutes=10), timedelta(minutes=5)),
    )
    with pytest.raises(ExecutionUnfilled) as caught:
        await runtime(service, FixedSource(quote=quote), clock, tmp_path).run(order, dry_run=False)
    report = caught.value.details
    assert [row["action"] for row in audit_rows(service)] == ["submit", "cancel"]
    assert (report["state"], report["filled_qty"]) == ("EXPIRED", "0")
    assert [item["plan_status"] for item in report["slices"]] == ["sent", "not_sent"]
    assert report["slices"][0]["order_status"] == "CANCELED"
    assert await service.open_orders(TARGET) == []


@sync
async def test_a_float_quote_age_is_refused(tmp_path: Path) -> None:
    clock = FakeClock(T0)
    service = await make_service(tmp_path, clock)
    with pytest.raises(TypeError, match="floats are refused"):
        ExecutionRuntime(
            service,
            FixedSource(),
            clock,
            clock.sleep_until,
            tmp_path,
            max_quote_age_seconds=5.0,
        )
    engine = ExecutionRuntime(
        service,
        FixedSource(),
        clock,
        clock.sleep_until,
        tmp_path,
        max_quote_age_seconds=timedelta(seconds=5),
    )
    report = await engine.run(parent("market", window=Window(T0, T0 + timedelta(minutes=5))))
    assert report["state"] == "PLANNED"


@sync
async def test_a_dry_run_counts_would_submit_where_a_live_run_counts_sent(
    tmp_path: Path,
) -> None:
    clock = FakeClock(T0)
    service = await make_service(tmp_path, clock)
    engine = runtime(service, FixedSource(), clock, tmp_path)
    dry = await engine.run(parent())
    live = await engine.run(parent(), dry_run=False)
    assert dry["state"] == "PLANNED"
    assert live["state"] == "DONE"
    keep = ("index", "due_at", "qty", "price_rule", "price")
    assert [{key: item[key] for key in keep} for item in dry["slices"]] == [
        {key: item[key] for key in keep} for item in live["slices"]
    ]
    assert dry["totals"]["sent"] == 0
    assert dry["totals"]["would_submit"] == 6
    assert live["totals"]["sent"] == 6
    assert live["totals"]["would_submit"] == 0
    assert writes(service) == 6


@sync
async def test_a_best_bid_ask_without_a_touch_refuses_with_zero_sends(tmp_path: Path) -> None:
    clock = FakeClock(T0)
    service = await make_service(tmp_path, clock)
    order = parent(
        "follow-touch",
        window=Window(T0, T0 + timedelta(minutes=5), timedelta(minutes=5)),
    )
    report = await runtime(service, FixedSource(quote=None), clock, tmp_path).run(
        order, dry_run=False
    )
    assert report["state"] == "STOPPED"
    assert report["errors"][0]["code"] == "EXEC_NO_QUOTE"
    assert report["errors"][0]["details"]["reason"] == "missing"
    assert writes(service) == 0
    assert audit_rows(service) == []
    stopped = [row for row in journal_rows(tmp_path) if row["row"] == "run_stopped"]
    assert stopped and stopped[-1]["code"] == "EXEC_NO_QUOTE"


@sync
async def test_a_connector_without_a_touch_is_unsupported_with_zero_sends(
    tmp_path: Path,
) -> None:
    clock = FakeClock(T0)
    service = await make_service(tmp_path, clock, venue_cls=NoQuoteMemoryFake)
    order = parent(
        "follow-touch",
        window=Window(T0, T0 + timedelta(minutes=5), timedelta(minutes=5)),
    )
    report = await runtime(service, FixedSource(quote=None), clock, tmp_path).run(
        order, dry_run=False
    )
    assert report["state"] == "STOPPED"
    assert report["errors"][0]["details"]["reason"] == "unsupported"
    assert writes(service) == 0


@sync
async def test_a_stale_touch_is_a_no_quote_refusal(tmp_path: Path) -> None:
    clock = FakeClock(T0)
    service = await make_service(tmp_path, clock)
    quote = Quote(
        "BTCUSDT",
        bid=Decimal("30999.95"),
        ask=Decimal("31000.05"),
        bid_size=Decimal("1"),
        ask_size=Decimal("1"),
        at=T0 - timedelta(seconds=30),
    )

    class StaleSource(FixedSource):
        async def snapshot(self, target: str, symbol: str, at: datetime) -> Snapshot:
            del target, symbol
            return _snapshot(at, quote, Decimal("31000"), ())

    order = parent(
        "follow-touch",
        window=Window(T0, T0 + timedelta(minutes=5), timedelta(minutes=5)),
    )
    report = await runtime(service, StaleSource(), clock, tmp_path).run(order, dry_run=False)
    assert report["state"] == "STOPPED"
    assert report["errors"][0]["details"]["reason"] == "stale"
    assert writes(service) == 0


@sync
async def test_a_slice_too_small_is_refused_before_the_plan_row(tmp_path: Path) -> None:
    clock = FakeClock(T0)
    service = await make_service(tmp_path, clock)
    engine = runtime(service, FixedSource(), clock, tmp_path)
    with pytest.raises(ExecutionSliceTooSmall):
        await engine.run(parent(qty=Decimal("0.005")), dry_run=False)
    assert not journal_path(tmp_path, "fake", "main").exists()
    assert writes(service) == 0


@sync
async def test_an_unknown_algorithm_is_exec_param(tmp_path: Path) -> None:
    clock = FakeClock(T0)
    service = await make_service(tmp_path, clock)
    with pytest.raises(ExecutionParam) as caught:
        await runtime(service, FixedSource(), clock, tmp_path).run(parent("nope"))
    assert caught.value.details["field"] == "algo"


@sync
async def test_a_dry_run_of_a_plan_that_was_sent_shows_duplicates_and_no_error(
    tmp_path: Path,
) -> None:
    clock = FakeClock(T0)
    service = await make_service(tmp_path, clock)
    engine = runtime(service, FixedSource(), clock, tmp_path)
    assert (await engine.run(parent(), dry_run=False))["state"] == "DONE"
    sent, rows = writes(service), len(audit_rows(service))
    dry = await engine.run(parent())
    assert dry["errors"] == []
    assert {row["plan_status"] for row in dry["slices"]} == {"duplicate"}
    assert {(row["duplicate"], row["would_submit"]) for row in dry["slices"]} == {(True, False)}
    assert (dry["totals"]["duplicate"], dry["totals"]["would_submit"]) == (6, 0)
    assert dry["totals"]["skipped"] == 0
    assert writes(service) == sent
    assert not any(row["sent"] for row in audit_rows(service)[rows:])


@sync
async def test_a_used_id_with_another_problem_is_still_an_error(tmp_path: Path) -> None:
    clock = FakeClock(T0)
    service = await make_service(tmp_path, clock)
    engine = runtime(service, FixedSource(), clock, tmp_path)
    await engine.run(parent(), dry_run=False)
    service.halt(TARGET, reason="a test")
    dry = await engine.run(parent())
    assert {row["plan_status"] for row in dry["slices"]} == {"skipped"}
    assert len(dry["errors"]) == len(dry["slices"])


# ---------------------------------------------------------------------- LIMIT day orders only


class DayVenue(MemoryFake):
    """The fake as a venue that declares LIMIT and DAY only."""

    capabilities = replace(
        FakeConnector.capabilities, order_types=(OrderType.LIMIT,), tifs=(TimeInForce.DAY,)
    )


class FilledBeforeTheCancel(DayVenue):
    async def cancel(self, client_order_id: str) -> None:
        self._fill_one([client_order_id])
        await super().cancel(client_order_id)


class LostCancel(DayVenue):
    async def cancel(self, client_order_id: str) -> None:
        raise UnknownOrderState("no answer", client_order_id=client_order_id)


TWO = Window(T0, T0 + timedelta(minutes=10), timedelta(minutes=5))


async def day_run(
    home: Path,
    order: ParentOrder,
    *,
    venue_cls: type[MemoryFake] = DayVenue,
    dry_run: bool = False,
) -> tuple[ConnectorService, dict[str, Any], list[str]]:
    """The service, the report and the lines for the person of one run."""
    clock, words = FakeClock(T0), []
    service = await make_service(home, clock, venue_cls=venue_cls)
    engine = ExecutionRuntime(
        service, FixedSource(), clock, clock.sleep_until, home, notify=words.append
    )
    try:
        report = await engine.run(order, dry_run=dry_run)
    except ExecutionUnfilled as error:
        report = error.details
    return service, report, words


def forms_sent(service: ConnectorService) -> list[tuple[str, ...]]:
    """The type, the time in force, the quantity and the limit price of each order sent."""
    requests = [row["request"] for row in audit_rows(service) if row["action"] == "submit"]
    return [tuple(str(one[k]) for k in ("type", "tif", "qty", "limit_price")) for one in requests]


@sync
async def test_a_venue_with_day_orders_only_gets_day_orders_one_at_a_time(tmp_path: Path) -> None:
    order = parent(limit_price=Decimal("30000"), window=TWO)
    service, report, words = await day_run(tmp_path, order)
    assert forms_sent(service) == [("LIMIT", "DAY", "0.15", "30000")] * 2
    assert [row["action"] for row in audit_rows(service)] == ["submit", "cancel"] * 2
    assert (report["state"], report["filled_qty"]) == ("EXPIRED", "0")
    assert [row["tif"] for row in journal_rows(tmp_path) if row["row"] == "slice_priced"] == [
        "DAY",
        "DAY",
    ]
    assert len(words) == 1, "said once"
    assert "day orders are used" in words[0]
    assert "cancelled before the next slice" in words[0]


@sync
async def test_a_halt_between_two_day_orders_sends_and_cancels_nothing_more(tmp_path: Path) -> None:
    clock = FakeClock(T0)
    service = await make_service(tmp_path, clock, venue_cls=DayVenue)

    def halt(at: datetime) -> None:
        if at == T0 + timedelta(minutes=5):
            service.halt(TARGET, reason="mid-window")

    order = parent(limit_price=Decimal("30000"), window=TWO)
    source = FixedSource(on_snapshot=halt)
    report = await runtime(service, source, clock, tmp_path).run(order, dry_run=False)
    assert (report["state"], report["halted"]) == ("STOPPED", True)
    assert report["errors"][0]["code"] == "CONNECTOR_HALTED"
    assert writes(service) == 1
    assert report["slices"][0]["order_status"] == "NEW"


@sync
async def test_a_day_order_filled_before_its_cancel_lets_the_next_slice_go(tmp_path: Path) -> None:
    order = parent(limit_price=Decimal("30000"), window=TWO)
    service, report, _ = await day_run(tmp_path, order, venue_cls=FilledBeforeTheCancel)
    assert len(forms_sent(service)) == 2
    assert (report["state"], report["filled_qty"]) == ("DONE", "0.30")


@sync
async def test_a_day_order_whose_cancel_is_lost_holds_the_next_slice_back(tmp_path: Path) -> None:
    order = parent(limit_price=Decimal("30000"), window=TWO)
    service, report, _ = await day_run(tmp_path, order, venue_cls=LostCancel)
    assert len(forms_sent(service)) == 1
    assert (report["state"], report["errors"][0]["code"]) == ("STOPPED", "ORDER_UNKNOWN")


class FillOrKill(EvenSlices):
    """Asks for FOK, which no day order can stand in for."""

    def decide(self, snapshot: Snapshot, state: ParentState) -> Any:
        decision = super().decide(snapshot, state)
        if not isinstance(decision, Send):
            return decision
        return Send(replace(decision.child, tif=TimeInForce.FOK))


@pytest.mark.parametrize("dry_run", [True, False], ids=["dry", "live"])
@sync
async def test_a_time_in_force_without_a_stand_in_is_not_sent(
    tmp_path: Path, dry_run: bool
) -> None:
    order = parent("kill", limit_price=Decimal("30000"), window=TWO)
    with in_core(FillOrKill("kill")):
        service, report, words = await day_run(tmp_path, order, dry_run=dry_run)
    error = report["errors"][0]
    assert error["code"] == "EXEC_PARAM"
    assert error["details"].items() >= {"field": "tif", "value": "FOK"}.items()
    assert "takes DAY only" in error["message"]
    assert (writes(service), forms_sent(service), words) == (0, [], [])


@pytest.mark.parametrize("dry_run", [True, False], ids=["dry", "live"])
@pytest.mark.parametrize("algo", ["market", "even-slices"])
@sync
async def test_a_market_plan_on_a_venue_without_market_ends_before_the_plan_row(
    tmp_path: Path, algo: str, dry_run: bool
) -> None:
    with pytest.raises(ExecutionParam) as caught:
        await day_run(tmp_path, parent(algo, window=TWO), dry_run=dry_run)
    assert str(caught.value) == "this venue takes LIMIT orders only: give --limit-price"
    assert caught.value.details["field"] == "limit_price"
    assert not journal_path(tmp_path, "fake", "main").exists()


@sync
async def test_market_with_a_price_runs_as_limit_only_where_there_is_no_market(
    tmp_path: Path,
) -> None:
    order = parent("market", side=Side.SELL, limit_price=Decimal("32000"), window=TWO)
    service, report, words = await day_run(tmp_path / "day", order)
    assert report["algo"] == "limit"
    assert forms_sent(service) == [("LIMIT", "DAY", "0.3", "32000")]
    assert "runs as 'limit'" in words[0]
    with pytest.raises(ExecutionParam, match="does not take --limit-price"):
        await day_run(tmp_path / "all", order, venue_cls=MemoryFake)


@sync
async def test_a_venue_with_every_time_in_force_is_asked_as_before(tmp_path: Path) -> None:
    order = parent(limit_price=Decimal("30000"), window=TWO)
    service, _, words = await day_run(tmp_path, order, venue_cls=MemoryFake)
    assert forms_sent(service) == [("LIMIT", "IOC", "0.15", "30000")] * 2
    assert words == []
