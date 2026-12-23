"""Spec 35 section 3: frozen models, Decimal only, aware UTC and the four decisions."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from vector_trading.connectors.models import Constraints, OrderType, Quote, Side, TimeInForce
from vector_trading.services.execution.errors import (
    ExecutionNoQuote,
    ExecutionParam,
    ExecutionParentConflict,
    ExecutionPluginError,
    ExecutionSliceTooSmall,
    ExecutionUnfilled,
)
from vector_trading.services.execution.models import (
    Child,
    ChildState,
    Finish,
    ParentOrder,
    ParentState,
    PriceRule,
    Refuse,
    Send,
    Slice,
    Snapshot,
    Wait,
    Window,
    iso_z,
)
from vector_trading.services.execution.plan import (
    ceil_to_step,
    content_hash,
    floor_to_step,
    largest_workable_n,
    quantize_tick,
)

T0 = datetime(2026, 1, 5, 9, 0, tzinfo=UTC)
CONSTRAINTS = Constraints(
    symbol="BTCUSDT",
    tick_size=Decimal("0.01"),
    step_size=Decimal("0.001"),
    min_qty=Decimal("0.001"),
    max_qty=Decimal("1000"),
    min_notional=Decimal("10"),
)
WINDOW = Window(T0, T0 + timedelta(minutes=30), timedelta(minutes=5))


def _parent(**changes: object) -> ParentOrder:
    values: dict[str, object] = {
        "parent_id": "p-1",
        "account": "fake:main",
        "symbol": "BTCUSDT",
        "side": Side.BUY,
        "qty": Decimal("1"),
        "limit_price": None,
        "window": WINDOW,
        "algo": "twap",
        "options": {},
    }
    values.update(changes)
    return ParentOrder(**values)  # type: ignore[arg-type]


def test_a_float_is_refused_everywhere_money_appears() -> None:
    with pytest.raises(TypeError, match="floats are rejected"):
        _parent(qty=1.0)
    with pytest.raises(TypeError, match="floats are rejected"):
        _parent(limit_price=31000.0)
    with pytest.raises(TypeError, match="floats"):
        Slice(0, T0, 0.5, PriceRule.MARKET, None)
    with pytest.raises(TypeError, match="floats"):
        Child(0, 0.5, None, OrderType.MARKET, TimeInForce.DAY)
    with pytest.raises(TypeError, match="floats"):
        Snapshot(T0, CONSTRAINTS, None, (), 1.0)
    with pytest.raises(TypeError, match="float"):
        _parent(options={"lookback_days": 1.5})


def test_window_requires_aware_utc_and_a_positive_interval() -> None:
    with pytest.raises(ValueError, match="timezone-aware UTC"):
        Window(T0.replace(tzinfo=None), T0 + timedelta(hours=1), timedelta(minutes=5))
    with pytest.raises(ValueError, match="must be after"):
        Window(T0, T0, timedelta(minutes=5))
    with pytest.raises(ValueError, match="interval must be > 0"):
        Window(T0, T0 + timedelta(hours=1), timedelta(0))
    assert WINDOW.slices == 6
    assert WINDOW.to_dict() == {
        "start": "2026-01-05T09:00:00Z",
        "end": "2026-01-05T09:30:00Z",
        "interval": 300,
    }


def test_window_interval_is_optional_and_named_when_missing() -> None:
    one_shot = Window(T0, T0 + timedelta(hours=1))
    assert one_shot.interval is None
    assert one_shot.to_dict() == {
        "start": "2026-01-05T09:00:00Z",
        "end": "2026-01-05T10:00:00Z",
        "interval": None,
    }
    with pytest.raises(ExecutionParam) as counting:
        _ = one_shot.slices
    assert counting.value.details["field"] == "interval"
    with pytest.raises(ExecutionParam) as named:
        one_shot.require_interval("twap")
    assert named.value.details["field"] == "interval"
    assert "algorithm 'twap' needs --interval" in str(named.value)
    with pytest.raises(ValueError, match="must be > 0"):
        Window(T0, T0 + timedelta(hours=1), timedelta(0))


def test_parent_identity_and_documents() -> None:
    parent = _parent()
    document = parent.to_dict()
    assert document["qty"] == "1"
    assert document["limit_price"] is None
    assert document["window"]["start"] == "2026-01-05T09:00:00Z"
    assert document["side"] == "BUY"
    with pytest.raises(ValueError, match="parent_id"):
        _parent(parent_id="Bad Id")
    with pytest.raises(ValueError, match="<connector>:<account>"):
        _parent(account="main")
    assert iso_z(T0) == "2026-01-05T09:00:00Z"


def test_options_are_frozen_json_native_and_a_float_is_refused() -> None:
    parent = _parent(options={"fallback": "twap", "lookback_days": 5})
    assert dict(parent.options) == {"fallback": "twap", "lookback_days": 5}
    with pytest.raises(TypeError):
        parent.options["fallback"] = "x"  # type: ignore[index]


def test_snapshot_refuses_a_future_quote_and_unordered_history() -> None:
    quote = Quote(
        "BTCUSDT",
        Decimal("30999"),
        Decimal("31001"),
        Decimal("1"),
        Decimal("1"),
        T0 + timedelta(seconds=1),
    )
    with pytest.raises(ValueError, match="after the snapshot"):
        Snapshot(T0, CONSTRAINTS, quote, (), Decimal("31000"))
    later = T0 + timedelta(minutes=1)
    with pytest.raises(ValueError, match="strictly ordered"):
        Snapshot(
            later,
            CONSTRAINTS,
            None,
            (
                (T0 + timedelta(seconds=30), Decimal("1"), Decimal("1")),
                (T0, Decimal("1"), Decimal("1")),
            ),
            Decimal("31000"),
        )
    with pytest.raises(ValueError, match="not before"):
        Snapshot(T0, CONSTRAINTS, None, ((T0, Decimal("1"), Decimal("1")),), Decimal("31000"))


def test_state_and_child_state_round_trip() -> None:
    child = Child(0, Decimal("0.5"), None, OrderType.MARKET, TimeInForce.DAY)
    child_state = ChildState(0, "p-1-0000", Decimal("0.5"), None, "NEW")
    state = ParentState(
        parent=_parent(),
        attempt=1,
        children=(child_state,),
        filled_qty=Decimal("0.1"),
        remaining_qty=Decimal("0.9"),
        next_index=1,
    )
    assert child.to_dict()["order_type"] == "MARKET"
    assert state.to_dict()["children"][0]["client_order_id"] == "p-1-0000"
    assert state.to_dict()["next_index"] == 1


def test_the_four_decisions_have_json_forms() -> None:
    child = Child(0, Decimal("1"), Decimal("31000"), OrderType.LIMIT, TimeInForce.GTC)
    assert Send(child).to_dict()["decision"] == "send"
    assert Wait(T0 + timedelta(minutes=5)).to_dict()["until"] == "2026-01-05T09:05:00Z"
    assert Finish("plan-complete").to_dict()["decision"] == "finish"
    assert Refuse("EXEC_NO_QUOTE", "no touch").to_dict()["code"] == "EXEC_NO_QUOTE"
    with pytest.raises(ValueError, match="timezone-aware UTC"):
        Wait(T0.replace(tzinfo=None))


def test_rounding_helpers() -> None:
    assert floor_to_step(Decimal("1.0057"), Decimal("0.001")) == Decimal("1.005")
    assert ceil_to_step(Decimal("1.0051"), Decimal("0.001")) == Decimal("1.006")
    assert quantize_tick(Decimal("31000.005"), Decimal("0.01")) == Decimal("31000.01")
    assert (
        largest_workable_n(
            qty=Decimal("1"),
            step=Decimal("0.001"),
            min_qty=Decimal("0.001"),
            min_notional=Decimal("100"),
            reference_price=Decimal("1000"),
            n=100,
        )
        == 10
    )


@pytest.mark.parametrize(
    ("qty", "step", "min_qty", "min_notional", "price", "n", "expected"),
    [
        ("3000", "1", "1.5", "0", None, 2_000, 1_500),
        ("30000", "1", "1.5", "0", None, 20_000, 15_000),  # 5,000 counts below the first guess
        ("2", "1", "0", "0", None, 3, 2),  # no minimum: a slice is still one step
        ("2", "1", "0", "0", None, 2, 2),
        ("30000", "1", "0", "1.5", "1", 20_000, 15_000),
        ("10", "1", "0", "10", "3", 9, 2),  # 4 x 3 clears 10, 3 x 3 does not
        ("1", "0.001", "0.001", "0", "1000", 100, 100),
        ("1", "1", "2", "0", None, 5, 0),
        ("1", "1", "0", "100", "10", 5, 0),
        ("5", "1", "1", "0", None, 0, 0),
        # One unit of the 28th digit decides: the division is never rounded.
        ("7", "1", "0", "3.000000000000000000000000001", "1", 7, 1),
    ],
)
def test_the_largest_workable_count(
    qty: str, step: str, min_qty: str, min_notional: str, price: str | None, n: int, expected: int
) -> None:
    got = largest_workable_n(
        qty=Decimal(qty),
        step=Decimal(step),
        min_qty=Decimal(min_qty),
        min_notional=Decimal(min_notional),
        reference_price=None if price is None else Decimal(price),
        n=n,
    )
    assert got == expected


def test_the_largest_workable_count_needs_a_step() -> None:
    with pytest.raises(ValueError, match="step must be > 0"):
        largest_workable_n(
            qty=Decimal("1"),
            step=Decimal("0"),
            min_qty=Decimal("0"),
            min_notional=Decimal("0"),
            reference_price=None,
            n=1,
        )


def test_content_hash_is_deterministic_and_names_the_plan() -> None:
    parent = _parent()
    slices = (Slice(0, T0, Decimal("1"), PriceRule.MARKET, None),)
    digest = content_hash(parent, slices)
    assert len(digest) == 64
    assert digest == content_hash(parent, slices)
    other = _parent(qty=Decimal("2"))
    assert content_hash(other, (Slice(0, T0, Decimal("2"), PriceRule.MARKET, None),)) != digest


def test_every_exec_error_exits_one_with_json_details() -> None:
    for error in (
        ExecutionParam("bad", details={"field": "qty", "value": "1"}),
        ExecutionNoQuote("no touch", details={"symbol": "X", "reason": "missing"}),
        ExecutionSliceTooSmall("small", details={"qty": "1", "n": 2, "max_n": 1}),
        ExecutionParentConflict("conflict", details={"reason": "plan_unreadable"}),
        ExecutionPluginError("plugin", details={"package": "x"}),
        ExecutionUnfilled("short", details={"filled_qty": "0"}),
    ):
        assert error.exit_code == 1
        assert error.to_dict()["exit_code"] == 1
        assert error.to_dict()["code"].startswith("EXEC_")


def test_an_unknown_option_is_an_exec_param_naming_it() -> None:
    from vector_trading.services.execution.algos.twap import TwapAlgo

    with pytest.raises(ExecutionParam) as caught:
        TwapAlgo().validate(_parent(options={"nope": 1}), CONSTRAINTS)
    assert caught.value.details["field"] == "nope"
