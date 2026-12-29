"""Spec 35 section 8: ``market``, ``limit`` and the shared helpers of the slicing algorithms, on a
scripted source, no sleep and no network. ``exec_algos`` has the algorithms that slice."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from exec_algos import TEST_ALGOS, in_core

from vector_trading.connectors.models import (
    Constraints,
    OrderType,
    Quote,
    Side,
    TimeInForce,
)
from vector_trading.services.execution import (
    ExecutionNoProfile,
    ExecutionParam,
    ExecutionSliceTooSmall,
    ParentOrder,
    PriceRule,
    Refuse,
    Send,
    Slice,
    Snapshot,
    Wait,
    Window,
    run_algo,
)
from vector_trading.services.execution.algos import get_algo, history_planner
from vector_trading.services.execution.models import Finish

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
ONE_SLICE = Window(T0, T0 + timedelta(minutes=5), timedelta(minutes=5))
QUOTE = Quote(
    "BTCUSDT",
    bid=Decimal("100.005"),
    ask=Decimal("100.015"),
    bid_size=Decimal("1"),
    ask_size=Decimal("1"),
    at=T0,
)


@pytest.fixture(autouse=True)
def _algorithms() -> Iterator[None]:
    with in_core(*TEST_ALGOS):
        yield


def parent(algo: str, **changes: object) -> ParentOrder:
    values: dict[str, object] = {
        "parent_id": f"{algo}-1",
        "account": "fake:main",
        "symbol": "BTCUSDT",
        "side": Side.BUY,
        "qty": Decimal("1"),
        "limit_price": None,
        "window": WINDOW,
        "algo": algo,
        "options": {},
    }
    values.update(changes)
    return ParentOrder(**values)  # type: ignore[arg-type]


def snapshot(
    at: datetime = T0,
    *,
    quote: Quote | None = None,
    reference: Decimal | None = Decimal("31000"),
    history: tuple[tuple[datetime, Decimal, Decimal], ...] = (),
) -> Snapshot:
    return Snapshot(at, CONSTRAINTS, quote, history, reference)


def vwap_plan(
    order: ParentOrder, history: tuple[tuple[datetime, Decimal, Decimal], ...]
) -> tuple[Slice, ...]:
    """The declared optional planner of the algorithm that weighs its slices."""
    planner = get_algo("weighted-slices").plan_with_history
    assert planner is not None
    return planner(order, CONSTRAINTS, history)


def sessions(volumes: tuple[Decimal, ...]) -> tuple[tuple[datetime, Decimal, Decimal], ...]:
    """Four prior UTC days with one bar per bucket at 09:05, 09:10, ... ."""
    bars: list[tuple[datetime, Decimal, Decimal]] = []
    for day in range(4, 0, -1):
        start = datetime(2026, 1, 5, 9, 0, tzinfo=UTC) - timedelta(days=day)
        for index, volume in enumerate(volumes):
            bars.append((start + timedelta(minutes=5 * (index + 1)), Decimal("100"), volume))
    return tuple(bars)


def test_market_is_one_slice_at_the_start_and_refuses_a_limit() -> None:
    algo = get_algo("market")
    order = parent("market", window=ONE_SLICE)
    slices = algo.plan(order, CONSTRAINTS)
    assert len(slices) == 1
    assert slices[0].due_at == T0
    assert slices[0].price_rule is PriceRule.MARKET
    decisions = run_algo(algo, order, [snapshot()])
    assert isinstance(decisions[0], Send)
    assert decisions[0].child.order_type is OrderType.MARKET
    assert decisions[0].child.tif is TimeInForce.DAY
    with pytest.raises(ExecutionParam) as caught:
        algo.validate(parent("market", window=ONE_SLICE, limit_price=Decimal("31000")), CONSTRAINTS)
    assert caught.value.details["field"] == "limit_price"


def test_market_without_a_reference_price_is_refused() -> None:
    """A MARKET child needs a computed value; the algorithm never invents one."""
    decision = run_algo(
        get_algo("market"), parent("market", window=ONE_SLICE), [snapshot(reference=None)]
    )[0]
    assert isinstance(decision, Refuse)
    assert decision.code == "EXEC_PARAM"
    assert "reference price" in decision.message


def test_market_and_limit_accept_a_window_without_an_interval() -> None:
    one_shot = Window(T0, T0 + timedelta(minutes=5))
    market = parent("market", window=one_shot)
    assert get_algo("market").plan(market, CONSTRAINTS)[0].due_at == T0
    market_decision = run_algo(get_algo("market"), market, [snapshot()])[0]
    assert isinstance(market_decision, Send)
    assert market_decision.child.order_type is OrderType.MARKET

    limit = parent("limit", window=one_shot, limit_price=Decimal("31000"))
    assert get_algo("limit").plan(limit, CONSTRAINTS)[0].price == Decimal("31000")
    limit_decision = run_algo(get_algo("limit"), limit, [snapshot()])[0]
    assert isinstance(limit_decision, Send)
    assert limit_decision.child.tif is TimeInForce.GTC


@pytest.mark.parametrize("name", ["even-slices", "weighted-slices", "follow-touch"])
def test_slicing_algorithms_require_an_interval(name: str) -> None:
    order = parent(name, window=Window(T0, T0 + timedelta(minutes=30)))
    with pytest.raises(ExecutionParam) as caught:
        get_algo(name).validate(order, CONSTRAINTS)
    assert caught.value.code == "EXEC_PARAM"
    assert caught.value.details["field"] == "interval"
    assert f"algorithm '{name}'" in str(caught.value)
    assert "--interval" in str(caught.value)


def test_market_and_limit_ignore_a_supplied_interval() -> None:
    window = Window(T0, T0 + timedelta(hours=1), timedelta(minutes=5))
    market = parent("market", window=window)
    algo = get_algo("market")
    algo.validate(market, CONSTRAINTS)
    slices = algo.plan(market, CONSTRAINTS)
    assert len(slices) == 1
    assert slices[0].due_at == T0
    assert isinstance(run_algo(algo, market, [snapshot()])[0], Send)

    limit = parent("limit", window=window, limit_price=Decimal("31000"))
    limit_algo = get_algo("limit")
    limit_algo.validate(limit, CONSTRAINTS)
    assert len(limit_algo.plan(limit, CONSTRAINTS)) == 1
    assert isinstance(run_algo(limit_algo, limit, [snapshot()])[0], Send)


def test_limit_requires_its_price_and_rests_gtc() -> None:
    algo = get_algo("limit")
    with pytest.raises(ExecutionParam) as caught:
        algo.validate(parent("limit", window=ONE_SLICE), CONSTRAINTS)
    assert caught.value.details["field"] == "limit_price"
    order = parent("limit", window=ONE_SLICE, limit_price=Decimal("31000"))
    decision = run_algo(algo, order, [snapshot()])[0]
    assert isinstance(decision, Send)
    assert decision.child.order_type is OrderType.LIMIT
    assert decision.child.price == Decimal("31000")
    assert decision.child.tif is TimeInForce.GTC


def test_twap_slices_sum_exactly_and_put_the_remainder_last() -> None:
    order = parent("even-slices")
    slices = get_algo("even-slices").plan(order, CONSTRAINTS)
    assert [item.due_at for item in slices] == [T0 + timedelta(minutes=5 * i) for i in range(6)]
    assert [item.qty for item in slices] == [
        Decimal("0.166"),
        Decimal("0.166"),
        Decimal("0.166"),
        Decimal("0.166"),
        Decimal("0.166"),
        Decimal("0.170"),
    ]
    assert sum((item.qty for item in slices), Decimal("0")) == order.qty
    decisions = run_algo(
        get_algo("even-slices"),
        order,
        [snapshot(T0 + timedelta(minutes=5 * i)) for i in range(6)],
    )
    assert all(isinstance(item, Send) for item in decisions)


def test_twap_with_a_parent_limit_is_a_limit_ioc() -> None:
    order = parent("even-slices", limit_price=Decimal("31000"))
    decision = run_algo(get_algo("even-slices"), order, [snapshot()])[0]
    assert isinstance(decision, Send)
    assert decision.child.order_type is OrderType.LIMIT
    assert decision.child.price == Decimal("31000")
    assert decision.child.tif is TimeInForce.IOC


def test_qty_off_the_step_names_both_neighbours() -> None:
    with pytest.raises(ExecutionParam) as caught:
        get_algo("even-slices").validate(parent("even-slices", qty=Decimal("1.0005")), CONSTRAINTS)
    assert caught.value.details["field"] == "qty"
    assert "1.000" in str(caught.value)
    assert "1.001" in str(caught.value)


def test_a_slice_below_min_qty_names_the_largest_workable_n() -> None:
    with pytest.raises(ExecutionSliceTooSmall) as caught:
        get_algo("even-slices").plan(parent("even-slices", qty=Decimal("0.005")), CONSTRAINTS)
    assert caught.value.code == "EXEC_SLICE_TOO_SMALL"
    assert caught.value.details["n"] == 6
    assert caught.value.details["max_n"] == 5
    assert caught.value.details["qty"] == "0.000"


def test_a_slice_below_min_notional_refuses_before_submitting() -> None:
    order = parent("market", window=ONE_SLICE, qty=Decimal("0.001"))
    decisions = run_algo(get_algo("market"), order, [snapshot(reference=Decimal("100"))])
    assert isinstance(decisions[0], Refuse)
    assert decisions[0].code == "EXEC_SLICE_TOO_SMALL"


def test_wait_is_never_in_the_past() -> None:
    order = parent("even-slices")
    early = snapshot(T0 - timedelta(seconds=1))
    decisions = run_algo(get_algo("even-slices"), order, [early])
    assert isinstance(decisions[0], Wait)
    assert decisions[0].until == T0


def test_finish_when_the_plan_is_complete_or_the_window_ends() -> None:
    algo = get_algo("even-slices")
    order = parent("even-slices")
    done = run_algo(
        algo,
        order,
        [snapshot(T0 + timedelta(minutes=5 * i)) for i in range(6)]
        + [snapshot(T0 + timedelta(minutes=25))],
    )
    assert isinstance(done[-1], Finish)
    assert done[-1].reason == "plan-complete"


def test_vwap_weights_follow_the_prior_sessions() -> None:
    order = parent("weighted-slices")
    history = sessions((Decimal("10"),) * 6)
    slices = vwap_plan(order, history)
    assert all(item.price_rule is PriceRule.MARKET for item in slices)
    assert sum((item.weight for item in slices if item.weight), Decimal("0")) == Decimal("1")
    assert sum((item.qty for item in slices), Decimal("0")) == order.qty
    assert get_algo("weighted-slices").profile(order, history) == "volume"
    snapshot_with_history = snapshot(history=history)
    decisions = run_algo(get_algo("weighted-slices"), order, [snapshot_with_history])
    assert isinstance(decisions[0], Send)


def test_vwap_ignores_the_current_session_and_reads_only_prior_days() -> None:
    order = parent("weighted-slices")
    history = sessions((Decimal("10"),) * 6)
    noisy = (*history, (T0 - timedelta(hours=1), Decimal("100"), Decimal("1000000")))
    assert vwap_plan(order, history) == (
        get_algo("weighted-slices").plan_with_history(order, CONSTRAINTS, noisy)
    )


def test_vwap_refuses_fewer_than_three_sessions() -> None:
    order = parent("weighted-slices")
    two = sessions((Decimal("10"),) * 6)[12:]
    with pytest.raises(ExecutionNoProfile) as caught:
        get_algo("weighted-slices").plan_with_history(order, CONSTRAINTS, two)
    assert caught.value.details == {"symbol": "BTCUSDT", "sessions": 2, "empty_buckets": []}


def test_vwap_names_empty_buckets() -> None:
    order = parent("weighted-slices")
    partial = sessions((Decimal("10"), Decimal("10")))  # buckets 2..5 have no bar
    with pytest.raises(ExecutionNoProfile) as caught:
        get_algo("weighted-slices").plan_with_history(order, CONSTRAINTS, partial)
    assert caught.value.details["empty_buckets"] == [2, 3, 4, 5]


def test_vwap_fallback_twap_is_explicit_and_uniform() -> None:
    order = parent("weighted-slices", options={"fallback": "twap"})
    slices = get_algo("weighted-slices").plan_with_history(order, CONSTRAINTS, ())
    weights = [item.weight for item in slices]
    assert all(item is not None for item in weights)
    assert sum((item for item in weights if item is not None), Decimal("0")) == Decimal("1")
    assert get_algo("weighted-slices").profile(order, ()) == "uniform"
    decisions = run_algo(get_algo("weighted-slices"), order, [snapshot()])
    assert isinstance(decisions[0], Send)


def test_vwap_rejects_an_implicit_fallback() -> None:
    with pytest.raises(ExecutionNoProfile):
        vwap_plan(parent("weighted-slices"), ())
    with pytest.raises(ExecutionParam) as caught:
        get_algo("weighted-slices").validate(
            parent("weighted-slices", options={"fallback": "market"}), CONSTRAINTS
        )
    assert caught.value.details["field"] == "fallback"


def test_vwap_lookback_is_bounded() -> None:
    with pytest.raises(ExecutionParam) as caught:
        get_algo("weighted-slices").validate(
            parent("weighted-slices", options={"lookback_days": 21}), CONSTRAINTS
        )
    assert caught.value.details["field"] == "lookback_days"


@pytest.mark.parametrize(
    ("side", "touch", "limit", "price", "rule", "tif"),
    [
        (Side.BUY, "join", None, Decimal("100.00"), PriceRule.TOUCH_JOIN, TimeInForce.GTC),
        (Side.SELL, "join", None, Decimal("100.02"), PriceRule.TOUCH_JOIN, TimeInForce.GTC),
        (Side.BUY, "take", None, Decimal("100.02"), PriceRule.TOUCH_TAKE, TimeInForce.IOC),
        (Side.SELL, "take", None, Decimal("100.00"), PriceRule.TOUCH_TAKE, TimeInForce.IOC),
        (
            Side.BUY,
            "take",
            Decimal("100.00"),
            Decimal("100.00"),
            PriceRule.TOUCH_CLAMPED,
            TimeInForce.IOC,
        ),
    ],
)
def test_best_bid_ask_joins_takes_and_clamps_on_the_tick(
    side: Side,
    touch: str,
    limit: Decimal | None,
    price: Decimal,
    rule: PriceRule,
    tif: TimeInForce,
) -> None:
    order = parent(
        "follow-touch",
        side=side,
        limit_price=limit,
        options={"touch": touch},
        window=Window(T0, T0 + timedelta(minutes=5), timedelta(minutes=5)),
        qty=Decimal("1"),
    )
    algo = get_algo("follow-touch")
    slices = algo.plan(order, CONSTRAINTS)
    assert slices[0].price_rule is rule
    decision = run_algo(algo, order, [snapshot(quote=QUOTE)])[0]
    assert isinstance(decision, Send)
    assert decision.child.order_type is OrderType.LIMIT
    assert decision.child.price == price
    assert decision.child.tif is tif


def test_best_bid_ask_refuses_without_a_touch() -> None:
    order = parent("follow-touch")
    decisions = run_algo(get_algo("follow-touch"), order, [snapshot()])
    assert isinstance(decisions[0], Refuse)
    assert decisions[0].code == "EXEC_NO_QUOTE"


def test_best_bid_ask_refuses_an_inverted_touch() -> None:
    order = parent("follow-touch")
    inverted = Quote(
        "BTCUSDT",
        bid=Decimal("100.02"),
        ask=Decimal("100.00"),
        bid_size=Decimal("1"),
        ask_size=Decimal("1"),
        at=T0,
    )
    decisions = run_algo(get_algo("follow-touch"), order, [snapshot(quote=inverted)])
    assert isinstance(decisions[0], Refuse)
    assert decisions[0].code == "EXEC_NO_QUOTE"


def test_every_builtin_plans_the_whole_parent() -> None:
    for name in ("market", "limit", *(algo.name for algo in TEST_ALGOS)):
        order = parent(
            name,
            window=ONE_SLICE if name in {"market", "limit"} else WINDOW,
            limit_price=Decimal("31000") if name == "limit" else None,
            options={"fallback": "twap"} if name == "weighted-slices" else {},
        )
        algo = get_algo(name)
        algo.validate(order, CONSTRAINTS)
        planner = history_planner(algo)
        plan = (
            planner(order, CONSTRAINTS, ())
            if planner is not None
            else algo.plan(order, CONSTRAINTS)
        )
        assert sum((item.qty for item in plan), Decimal("0")) == order.qty


def test_a_param_reaches_a_built_in_option_as_its_own_flag_would() -> None:
    from vector_trading.cli.commands.exec import param_options

    assert param_options(get_algo("weighted-slices"), ["lookback_days=7"], {}) == {
        "lookback_days": 7
    }
    assert param_options(get_algo("weighted-slices"), ["fallback=twap"], {}) == {"fallback": "twap"}
    assert param_options(get_algo("follow-touch"), ["touch=take"], {}) == {"touch": "take"}
    assert param_options(get_algo("even-slices"), [], {}) == {}
    order = parent(
        "weighted-slices", options=param_options(get_algo("weighted-slices"), ["fallback=twap"], {})
    )
    get_algo("weighted-slices").validate(order, CONSTRAINTS)


@pytest.mark.parametrize(
    ("name", "items", "given", "field", "words"),
    [
        ("even-slices", ["touch=join"], {}, "touch", "Known options: none"),
        ("market", ["lookback_days=5"], {}, "lookback_days", "has no option"),
        ("weighted-slices", ["lookback_days=7.5"], {}, "lookback_days", "must be an int"),
        ("weighted-slices", ["lookback_days=true"], {}, "lookback_days", "must be an int"),
        ("weighted-slices", ["lookback_days=five"], {}, "lookback_days", "must be an int"),
        ("weighted-slices", ["fallback="], {}, "fallback", "needs a value"),
        (
            "weighted-slices",
            ["lookback_days=5"],
            {"lookback_days": 5},
            "lookback_days",
            "more than once",
        ),
        ("follow-touch", ["touch=join", "touch=take"], {}, "touch", "more than once"),
    ],
)
def test_a_param_the_algorithm_does_not_declare_as_given_is_exec_param(
    name: str, items: list[str], given: dict[str, object], field: str, words: str
) -> None:
    from vector_trading.cli.commands.exec import param_options

    with pytest.raises(ExecutionParam, match=words) as caught:
        param_options(get_algo(name), items, given)
    assert caught.value.details["field"] == field


@pytest.mark.parametrize("item", ["lookback_days", "=5", ""])
def test_a_param_without_a_name_and_an_equals_sign_is_a_config_error(item: str) -> None:
    from vector_trading.cli.commands.exec import param_options
    from vector_trading.errors import ConfigError

    with pytest.raises(ConfigError, match="must look like name=value"):
        param_options(get_algo("weighted-slices"), [item], {})


def test_a_param_out_of_the_algorithms_range_is_refused_by_validate() -> None:
    from vector_trading.cli.commands.exec import param_options

    options = param_options(get_algo("weighted-slices"), ["lookback_days=21"], {})
    with pytest.raises(ExecutionParam) as caught:
        get_algo("weighted-slices").validate(
            parent("weighted-slices", options=options), CONSTRAINTS
        )
    assert caught.value.details["field"] == "lookback_days"
