"""The system invariants I1 to I8 and I10 on the real stack (Spec 20 sections 4 and 13, Spec 25
sections 11 and 13, Spec 22 section 5: the invariant suite is never cut).

The stack is the real one: the playbook alphas of ``alphas/`` are read from the alpha registry,
every operator from the ``ta`` registry (the list ``vth ta list`` prints), and they run on the
sample datasets through the Python API, the Rust engine and the ``vth`` command. The tests that
need a fresh process (I7, the registry listings) start one. Nothing reaches a network, a venue or
a credential.

Each invariant is a ``check_*`` function that takes plain tables and returns the problems it finds,
so the same function runs on a real result and, in a ``test_*_can_fail`` test, on a copy with one
deliberate defect. The accounting of I1 is a second, independent replay of the fills written from
Spec 08 section 3.5; the engine's own numbers are only compared with it.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import random
import subprocess
import sys
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import polars as pl
import pytest

pytest.importorskip(
    "vector_trading._core", reason="the Rust extension is not built (see crates/vt-py)"
)

import vector_trading as vt
from vector_trading import _core, ta
from vector_trading.host import registry

pytestmark = pytest.mark.integration

ROOT = Path(__file__).resolve().parents[2]
ALPHAS_DIR = ROOT / "alphas"
VN30_PANEL = ROOT / "data" / "sample_vn30_panel.parquet"
PUBLIC_API = Path(__file__).with_name("public_api.txt")

Table = dict[str, list[Any]]
Problems = list[str]

#: The tolerance of I1 (Spec 20 section 4): relative, to the larger of the two values compared
#: and of the initial cash, so a PnL that is near zero is not compared to itself digit by digit.
REL = 1e-6
#: Fractions of a lot below this count as a whole number of lots.
LOT_SLACK = 1e-6
EPS = 1e-9


# -- the registries, read once ----------------------------------------------------------------


def _registered_alphas() -> tuple[list[str], dict[str, str]]:
    """The names the alpha registry holds after loading ``alphas/``, and the files that failed."""
    registry.clear()
    ta.clear_custom()
    failed = registry.discover_alphas(ALPHAS_DIR)
    names = [spec.name for spec in registry.list_alphas()]
    registry.clear()
    ta.clear_custom()
    return names, failed


ALPHAS, ALPHA_LOAD_ERRORS = _registered_alphas()
OPERATORS: list[dict[str, Any]] = [s for s in _core.ta.list_operators() if "inputs" in s]


# -- the real stack: a home with the sample, the alphas directory, the vth command ---------------


def cli_env(home: Path, **extra: str) -> dict[str, str]:
    env = {
        k: v
        for k, v in os.environ.items()
        if k not in ("VT_HOME", "VT_ALPHAS_DIR", "VT_CONNECTORS", "VT_DEBUG", "POLARS_MAX_THREADS")
    }
    env.update({"VT_HOME": str(home), "VT_ALPHAS_DIR": str(ALPHAS_DIR), **extra})
    return env


def vth(home: Path, *args: str, **extra_env: str) -> subprocess.CompletedProcess[str]:
    """One ``vth`` command in a fresh process."""
    return subprocess.run(
        [sys.executable, "-c", "from vector_trading.cli.main import main; main()", *args],
        capture_output=True,
        text=True,
        env=cli_env(home, **extra_env),
        timeout=300,
        check=False,
    )


def vth_json(home: Path, *args: str, **extra_env: str) -> Any:
    out = vth(home, *args, "--json", **extra_env)
    assert out.returncode == 0, out.stdout + out.stderr
    return json.loads(out.stdout)["data"]


@dataclass(frozen=True)
class Scenario:
    """A dataset, a market profile and the settings that make the invariants bind."""

    dataset: str
    profile: str
    config: dict[str, Any]
    risk: dict[str, Any] = field(default_factory=dict)
    instruments: dict[str, Any] | None = None


def _instruments(rows: dict[str, dict[str, Any]]) -> dict[str, Any]:
    columns = ["symbol", *sorted({k for row in rows.values() for k in row})]
    return {"columns": columns, "rows": rows}


#: Spot, long only, leverage 1; a perpetual with shorts, leverage 3, every cap, a stop, a breaker
#: and coarse per-symbol steps; a stock panel with board lots, filled at the next close.
SCENARIOS: dict[str, Scenario] = {
    "spot": Scenario("sample", "binance_spot", {"check": False}),
    "perp": Scenario(
        "sample",
        "binance_perp",
        {"check": False},
        risk={
            "max_gross_leverage": 1.2,
            "max_asset_weight": 0.5,
            "max_sector_weight": 0.8,
            "stop_loss_pct": 0.03,
            "max_portfolio_dd_pct": 0.2,
        },
        instruments=_instruments(
            {
                "BTCUSDT": {"lot_size": 0.01, "min_qty": 0.05, "min_notional": 60.0, "sector": "a"},
                "ETHUSDT": {"lot_size": 0.1, "min_qty": 0.3, "min_notional": 5.0, "sector": "a"},
                "BNBUSDT": {"lot_size": 0.5, "min_qty": 1.0, "min_notional": 40.0, "sector": "b"},
                "SOLUSDT": {"lot_size": 1.0, "min_qty": 2.0, "min_notional": 5.0, "sector": "b"},
                "XRPUSDT": {"lot_size": 0.25, "min_qty": 0.25, "min_notional": 5.0, "sector": "b"},
            }
        ),
    ),
    "stock": Scenario(
        "vn30",
        "vn_stock_hose",
        {"check": False, "initial_cash": 1e9, "fill_at": "NEXT_CLOSE"},
    ),
}


@dataclass(frozen=True)
class Bars:
    """The raw bars of a panel: the bar times, and per time the open and close of each symbol."""

    times: list[datetime]
    open: dict[datetime, dict[str, float]]
    close: dict[datetime, dict[str, float]]


def bars_of(frame: Any) -> Bars:
    opens: dict[datetime, dict[str, float]] = {}
    closes: dict[datetime, dict[str, float]] = {}
    cols = [frame[c].to_list() for c in ("datetime", "symbol", "open", "close")]
    for when, symbol, opened, closed in zip(*cols, strict=True):
        opens.setdefault(when, {})[symbol] = opened
        closes.setdefault(when, {})[symbol] = closed
    return Bars(sorted(closes), opens, closes)


@dataclass
class Run:
    """One backtest, as plain tables."""

    alpha: str
    scenario: str
    bars: Bars
    equity: Table
    trades: Table
    positions: Table
    profile: dict[str, Any]
    risk: dict[str, Any]
    config: dict[str, Any]
    sectors: dict[str, str]
    sizes: dict[str, dict[str, float]]
    rejections: Table = field(default_factory=dict)

    def rule(self, symbol: str) -> tuple[float, float, float]:
        """``(lot_size, min_qty, min_notional)`` of a symbol: the table, then the profile."""
        own = self.sizes.get(symbol, {})
        return tuple(  # type: ignore[return-value]
            own.get(key, self.profile[key]) for key in ("lot_size", "min_qty", "min_notional")
        )


def run_of(
    result: Any, frame: Any, alpha: str, scenario: str, instruments: Mapping[str, Any] | None
) -> Run:
    rows = (instruments or {}).get("rows", {})
    return Run(
        alpha=alpha,
        scenario=scenario,
        bars=bars_of(frame),
        equity=dict(result.equity),
        trades=dict(result.trades),
        positions=dict(result.positions or {}),
        rejections=dict(result.rejections),
        profile=result.profile.to_dict(),
        risk=result.risk.to_dict(),
        config=result.config.to_dict(),
        sectors={s: r["sector"] for s, r in rows.items() if "sector" in r},
        sizes={s: {k: v for k, v in r.items() if k != "sector"} for s, r in rows.items()},
    )


@dataclass
class Stack:
    """The home, the frames and the runs of this module; one per process."""

    home: Path
    frames: dict[str, Any]
    runs: dict[tuple[str, str], Run] = field(default_factory=dict)

    def run(self, alpha: str, scenario: str) -> Run:
        key = (alpha, scenario)
        if key not in self.runs:
            spec = SCENARIOS[scenario]
            frame = self.frames[spec.dataset]
            result = vt.backtest(
                frame,
                alpha,
                profile=spec.profile,
                config=spec.config,
                risk=spec.risk,
                instruments=spec.instruments,
            )
            self.runs[key] = run_of(result, frame, alpha, scenario, spec.instruments)
        return self.runs[key]


@pytest.fixture(scope="module")
def stack(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Stack]:
    home = tmp_path_factory.mktemp("invariants_home")
    sample = vth_json(home, "data", "sample")  # the CLI writes the sample dataset
    assert sample["rows"] > 0
    with pytest.MonkeyPatch.context() as patch:
        for name, value in cli_env(home).items():
            patch.setenv(name, value)
        registry.clear()
        ta.clear_custom()
        frames = {
            "sample": vt.load_data(home / "data" / "sample_panel.parquet"),
            "vn30": vt.load_data(VN30_PANEL),
        }
        yield Stack(home, frames)
        registry.clear()
        ta.clear_custom()


# -- the replay of the fills: Spec 08 section 3.5 -------------------------------------------------


@dataclass
class Ledger:
    """Cash, positions at average cost, realized PnL and fees, replayed from the fills."""

    cash: float
    qty: dict[str, float] = field(default_factory=dict)
    avg: dict[str, float] = field(default_factory=dict)
    realized: float = 0.0
    fees: float = 0.0

    def apply(self, symbol: str, dq: float, price: float, fee: float) -> None:
        q0 = self.qty.get(symbol, 0.0)
        a0 = self.avg.get(symbol, 0.0)
        q1 = q0 + dq
        if q0 == 0.0 or q0 * dq > 0.0:
            avg = (q0 * a0 + dq * price) / q1
        elif abs(dq) <= abs(q0):
            self.realized += -dq * (price - a0)
            avg = a0
        else:
            self.realized += q0 * (price - a0)
            avg = price
        if abs(q1) <= EPS * max(abs(q0), abs(dq)):
            q1, avg = 0.0, 0.0
        self.qty[symbol], self.avg[symbol] = q1, avg
        self.cash -= dq * price + fee
        self.fees += fee

    def value(self, prices: Mapping[str, float]) -> float:
        return sum(q * prices[s] for s, q in self.qty.items() if q != 0.0)

    def gross(self, prices: Mapping[str, float]) -> float:
        return sum(abs(q) * prices[s] for s, q in self.qty.items() if q != 0.0)

    def unrealized(self, prices: Mapping[str, float]) -> float:
        return sum(q * (prices[s] - self.avg[s]) for s, q in self.qty.items() if q != 0.0)


@dataclass(frozen=True)
class Fill:
    """A fill with the position of its symbol just before and just after it."""

    when: datetime
    symbol: str
    dq: float
    qty: float
    price: float
    value: float
    reason: str
    before: float
    after: float


@dataclass(frozen=True)
class Step:
    """The state of the account on one bar: after that bar's fills, marked at the close."""

    when: datetime
    cash: float
    value: float
    equity: float
    realized: float
    unrealized: float
    fees: float
    positions: dict[str, float]


def replay(
    run: Run,
    trades: Table | None = None,
    on_fills: Callable[[datetime, Ledger, Mapping[str, float], float], None] | None = None,
) -> tuple[list[Step], list[Fill]]:
    """Apply the fills of ``trades`` (default: the run's) bar by bar and mark at the raw close.

    A symbol without a bar is valued at its last known close. ``on_fills`` sees the ledger right
    after a bar's fills, with the closes of the previous bar (``{}`` on the first) and the gross
    exposure marked at them before the fills: on a gap-free panel a fill at the next open is a
    fill at those prices.
    """
    table = trades if trades is not None else run.trades
    by_time: dict[datetime, list[int]] = {}
    for i, when in enumerate(table["datetime"]):
        by_time.setdefault(when, []).append(i)
    ledger = Ledger(run.config["initial_cash"])
    last: dict[str, float] = {}
    gross_before = 0.0
    steps: list[Step] = []
    fills: list[Fill] = []
    for when in run.bars.times:
        for i in by_time.get(when, []):
            symbol = table["symbol"][i]
            sign = 1.0 if table["side"][i] == "BUY" else -1.0
            qty, price, fee = table["qty"][i], table["price"][i], table["fee"][i]
            before = ledger.qty.get(symbol, 0.0)
            ledger.apply(symbol, sign * qty, price, fee)
            fills.append(
                Fill(when, symbol, sign * qty, qty, price, table["value"][i], table["reason"][i],
                     before, ledger.qty[symbol])
            )  # fmt: skip
        if on_fills is not None and by_time.get(when):
            on_fills(when, ledger, dict(last), gross_before)
        last.update(run.bars.close[when])
        value = ledger.value(last)
        gross_before = ledger.gross(last)
        steps.append(
            Step(
                when,
                ledger.cash,
                value,
                ledger.cash + value,
                ledger.realized,
                ledger.unrealized(last),
                ledger.fees,
                {s: q for s, q in ledger.qty.items() if q != 0.0},
            )
        )
    return steps, fills


def close(a: float, b: float, scale: float) -> bool:
    return abs(a - b) <= REL * max(abs(a), abs(b), scale)


# -- I1: the accounting identity --------------------------------------------------------------


def check_i1(run: Run, equity: Table | None = None, trades: Table | None = None) -> Problems:
    """Equity is cash plus the signed value of the positions, and ``equity - initial_cash`` is
    realized plus unrealized PnL minus fees, on every bar, within 1e-6 relative.

    The cash and the positions come from an independent replay of the fills; the engine's equity
    table is compared with it, and the trades' own ``pnl`` column with the replayed realized PnL.
    """
    table = equity if equity is not None else run.equity
    cash0 = run.config["initial_cash"]
    steps, _ = replay(run, trades)
    found: Problems = []
    if table["datetime"] != [s.when for s in steps]:
        return [f"I1 {run.alpha}/{run.scenario}: the equity table has other bar times"]
    for i, step in enumerate(steps):
        for name, mine, theirs in (
            ("cash", step.cash, table["cash"][i]),
            ("positions_value", step.value, table["positions_value"][i]),
            ("equity", step.equity, table["equity"][i]),
        ):
            if not close(mine, theirs, cash0):
                found.append(f"I1 {run.alpha}/{run.scenario} {step.when}: {name} {theirs} != {mine}")
        if not close(table["cash"][i] + table["positions_value"][i], table["equity"][i], cash0):
            found.append(f"I1 {run.alpha}/{run.scenario} {step.when}: equity is not cash + value")
        gain = step.realized + step.unrealized - step.fees
        if not close(table["equity"][i] - cash0, gain, cash0):
            found.append(
                f"I1 {run.alpha}/{run.scenario} {step.when}: equity - cash0 = "
                f"{table['equity'][i] - cash0} but realized + unrealized - fees = {gain}"
            )
    t = trades if trades is not None else run.trades
    paid = sum(p for p in t["pnl"] if p is not None)
    opening_fees = sum(f for p, f in zip(t["pnl"], t["fee"], strict=True) if p is None)
    if steps and not close(paid - opening_fees, steps[-1].realized - steps[-1].fees, cash0):
        found.append(f"I1 {run.alpha}/{run.scenario}: the pnl column does not add up to realized")
    return found[:5]


# -- I2: no future fill ----------------------------------------------------------------------


def check_i2(run: Run, trades: Table | None = None) -> Problems:
    """A fill comes after the decision of its order.

    A rebalance fill at bar ``T`` belongs to the decision of the previous bar ``D`` (a row of the
    positions frame at ``D``): ``D < T``, and the net quantity it trades moves the position toward
    that decision's target. A stop or breaker fill needs a position that is open at ``T``.
    """
    times = run.bars.times
    previous = {t: times[i - 1] for i, t in enumerate(times) if i > 0}
    weight = {
        (when, s): w
        for when, s, w in zip(
            run.positions["datetime"], run.positions["symbol"], run.positions["target_weight"],
            strict=True,
        )
    }  # fmt: skip
    price = dict(zip(zip(run.positions["datetime"], run.positions["symbol"], strict=True),
                     run.positions["price"], strict=True))  # fmt: skip
    equity = dict(zip(run.equity["datetime"], run.equity["equity"], strict=True))
    _, fills = replay(run, trades)
    found: Problems = []
    net: dict[tuple[datetime, str], list[float]] = {}  # (T, symbol): [start position, net dq]
    for fill in fills:
        label = f"I2 {run.alpha}/{run.scenario} {fill.when} {fill.symbol}"
        if fill.when not in previous:
            found.append(f"{label}: a fill on the first bar has no earlier decision")
            continue
        if fill.reason == "REBALANCE":
            net.setdefault((fill.when, fill.symbol), [fill.before, 0.0])[1] += fill.dq
        elif fill.before == 0.0:
            found.append(f"{label}: {fill.reason} fill with no open position")
    for (when, symbol), (start, dq) in net.items():
        decided = previous[when]
        if (decided, symbol) not in weight:
            found.append(f"I2 {run.alpha}/{run.scenario} {when} {symbol}: no decision at {decided}")
            continue
        wanted = weight[decided, symbol] * equity[decided] / price[decided, symbol] - start
        if wanted * dq <= 0.0:
            found.append(
                f"I2 {run.alpha}/{run.scenario} {when} {symbol}: trades {dq} where the decision "
                f"at {decided} wanted {wanted}"
            )
    return found[:5]


# -- I5: the trading rules --------------------------------------------------------------------


def whole_lots(qty: float, lot: float) -> bool:
    lots = qty / lot
    return abs(lots - round(lots)) <= max(LOT_SLACK, 4096 * 2.0**-52 * lots)


def decision_prices(run: Run) -> dict[tuple[datetime, str], float]:
    return dict(
        zip(
            zip(run.positions["datetime"], run.positions["symbol"], strict=True),
            run.positions["price"],
            strict=True,
        )
    )


def check_i5(run: Run, trades: Table | None = None, equity: Table | None = None) -> Problems:
    """Steps, floors and, without shorts at leverage 1, no negative cash or position.

    A traded quantity is a whole number of lots or exactly the position it closes (the step rule
    of #395). A fill that does not close its position is at least the minimum quantity, and its
    order at least the minimum notional at the decision price (the price the reconciler sized it
    at); a stop or a breaker only ever closes.
    """
    found: Problems = []
    steps, fills = replay(run, trades)
    times = run.bars.times
    previous = {t: times[i - 1] for i, t in enumerate(times) if i > 0}
    decided = decision_prices(run)
    for fill in fills:
        lot, min_qty, min_notional = run.rule(fill.symbol)
        label = f"I5 {run.alpha}/{run.scenario} {fill.when} {fill.symbol} {fill.dq}"
        closes = fill.before != 0.0 and fill.after == 0.0
        if not closes and not whole_lots(fill.qty, lot):
            found.append(f"{label}: not a whole number of lots of {lot} and not a full close")
        if closes and not (whole_lots(fill.qty, lot) or close(fill.qty, abs(fill.before), 0.0)):
            found.append(f"{label}: closes {fill.before} with {fill.qty}")
        if closes:
            continue
        if fill.reason != "REBALANCE":
            found.append(f"{label}: a {fill.reason} fill that does not close the position")
            continue
        if fill.qty < min_qty * (1 - EPS):
            found.append(f"{label}: below the minimum quantity {min_qty}")
        notional = fill.qty * decided.get((previous.get(fill.when), fill.symbol), fill.price)
        if notional < min_notional * (1 - EPS):
            found.append(f"{label}: order value {notional} below the minimum notional {min_notional}")
    if not run.profile["allow_short"] and run.profile["max_leverage"] <= 1.0:
        table = equity if equity is not None else run.equity
        for i, step in enumerate(steps):
            if table["cash"][i] < -EPS * run.config["initial_cash"]:
                found.append(f"I5 {run.alpha}/{run.scenario} {step.when}: cash {table['cash'][i]}")
            for symbol, q in step.positions.items():
                if q < -EPS:
                    found.append(f"I5 {run.alpha}/{run.scenario} {step.when}: {symbol} short {q}")
    return found[:5]


def check_leverage_bound(
    run: Run, trades: Table | None = None, leverage: float | None = None
) -> tuple[Problems, int, int]:
    """After fills at the decision price, gross exposure is at most the larger of
    ``equity * leverage`` and the gross exposure before the decision (Spec 08 section 3.4).

    The run must be gap-free: the open of each bar is the close of the one before, with no
    slippage, so a fill at the next open is a fill at the decision price. Returns the problems,
    the number of bars that had fills and how many of them ended within 5% of the bound.
    """
    limit = leverage if leverage is not None else min(
        run.profile["max_leverage"], run.risk["max_gross_leverage"]
    )
    fee_rate = run.profile["taker_fee_bps"] / 1e4
    assert limit * fee_rate < 1.0, "the bound is stated only while max_leverage * fee_rate < 1"
    found: Problems = []
    checked = tight = 0

    def at_decision_price(
        when: datetime, ledger: Ledger, prices: Mapping[str, float], gross_before: float
    ) -> None:
        nonlocal checked, tight
        if not prices:
            return
        checked += 1
        equity = ledger.cash + ledger.value(prices)
        gross = ledger.gross(prices)
        ceiling = max(equity * limit, gross_before)
        tight += gross >= 0.95 * ceiling
        if gross > ceiling * (1 + EPS):
            found.append(
                f"I5 leverage {run.alpha}/{run.scenario} {when}: gross {gross} after the fills, "
                f"above max(equity {equity} x {limit}, {gross_before} before)"
            )

    replay(run, trades, at_decision_price)
    return found[:5], checked, tight


# -- I6: the caps; I8: the positions frame ----------------------------------------------------


def check_i6(run: Run, positions: Table | None = None) -> Problems:
    """After the weight pipeline every enabled cap holds, the position mode holds, a stopped or
    halted symbol has no weight, and no weight is larger in absolute value than the raw one."""
    table = positions if positions is not None else run.positions
    risk = run.risk
    mode = risk["position_mode"] or ("LONG_SHORT" if run.profile["allow_short"] else "LONG_ONLY")
    gross_cap = risk["max_gross_leverage"]
    by_time: dict[datetime, list[int]] = {}
    for i, when in enumerate(table["datetime"]):
        by_time.setdefault(when, []).append(i)
    found: Problems = []

    def bad(when: datetime, symbol: str, text: str) -> None:
        found.append(f"I6 {run.alpha}/{run.scenario} {when} {symbol}: {text}")

    for when, rows in by_time.items():
        sector_sum: dict[str, float] = {}
        gross = net = 0.0
        for i in rows:
            symbol, target = table["symbol"][i], table["target_weight"][i]
            raw = table["raw_weight"][i]
            raw = 0.0 if raw is None or math.isnan(raw) else raw
            gross, net = gross + abs(target), net + target
            if abs(target) > abs(raw) * (1 + EPS) + 1e-12:
                bad(when, symbol, f"target {target} is larger than raw {raw}")
            cap = risk["max_asset_weight"]
            if cap is not None and abs(target) > cap + 1e-12:
                bad(when, symbol, f"target {target} is over the asset cap {cap}")
            if mode == "LONG_ONLY" and target < -1e-12:
                bad(when, symbol, f"short target {target} in LONG_ONLY")
            if mode == "SHORT_ONLY" and target > 1e-12:
                bad(when, symbol, f"long target {target} in SHORT_ONLY")
            if table["rule"][i] in ("STOPPED", "HALTED") and target != 0.0:
                bad(when, symbol, f"target {target} under {table['rule'][i]}")
            if symbol in run.sectors:
                sector = run.sectors[symbol]
                sector_sum[sector] = sector_sum.get(sector, 0.0) + abs(target)
        if gross > gross_cap * (1 + EPS):
            bad(when, "*", f"gross {gross} is over max_gross_leverage {gross_cap}")
        cap = risk["max_sector_weight"]
        for sector, total in sector_sum.items():
            if cap is not None and total > cap * (1 + EPS):
                bad(when, sector, f"sector weight {total} is over the cap {cap}")
        if mode == "LONG_SHORT_BALANCED" and abs(net) > EPS:
            bad(when, "*", f"net weight {net} in LONG_SHORT_BALANCED")
    return found[:5]


def check_i8(run: Run, positions: Table | None = None) -> Problems:
    """``price_time <= datetime`` on every row of the positions frame, and ``price`` is the raw
    close of the bar at ``price_time``."""
    table = positions if positions is not None else run.positions
    found: Problems = []
    for i, when in enumerate(table["datetime"]):
        symbol, seen = table["symbol"][i], table["price_time"][i]
        label = f"I8 {run.alpha}/{run.scenario} {when} {symbol}"
        if seen > when:
            found.append(f"{label}: price_time {seen} is after the decision time")
        elif run.bars.close.get(seen, {}).get(symbol) != table["price"][i]:
            found.append(f"{label}: price {table['price'][i]} is not the close at {seen}")
    return found[:5]


LEDGER_CHECKS: dict[str, Callable[[Run], Problems]] = {
    "I1": check_i1,
    "I2": check_i2,
    "I5": check_i5,
    "I6": check_i6,
    "I8": check_i8,
}


@pytest.mark.parametrize("alpha", ALPHAS)
def test_the_ledger_invariants_hold_for_every_playbook_alpha(stack: Stack, alpha: str) -> None:
    """I1, I2, I5, I6 and I8 for one alpha in each scenario: spot, perpetual and stock."""
    problems: Problems = []
    for scenario in SCENARIOS:
        run = stack.run(alpha, scenario)
        for check in LEDGER_CHECKS.values():
            problems += check(run)
    assert not problems, "\n".join(problems)


def test_every_scenario_exercises_the_rules_it_checks(stack: Stack) -> None:
    """The ledger invariants are not vacuous: across the alphas each scenario trades, the
    perpetual one goes short, hits its caps, its stop and its breaker, and rejects orders."""
    seen: dict[str, dict[str, int]] = {name: {} for name in SCENARIOS}

    def count(scenario: str, key: str, n: int) -> None:
        seen[scenario][key] = seen[scenario].get(key, 0) + n

    for scenario in SCENARIOS:
        for alpha in ALPHAS:
            run = stack.run(alpha, scenario)
            _, fills = replay(run)
            count(scenario, "alphas that trade", 1 if fills else 0)
            count(scenario, "fills", len(fills))
            count(scenario, "short fills", sum(1 for f in fills if f.after < 0.0))
            count(scenario, "full closes", sum(1 for f in fills if f.after == 0.0))
            count(scenario, "stop fills", sum(1 for f in fills if f.reason != "REBALANCE"))
            count(scenario, "rejections", len(run.rejections.get("code", [])))
            for rule in ("ASSET_CAP", "SECTOR_CAP", "GROSS_SCALE", "MODE_CLIP", "HALTED"):
                count(scenario, rule, run.positions["rule"].count(rule))
    for scenario, counts in seen.items():
        assert counts["alphas that trade"] >= 8, (scenario, counts)
        assert counts["fills"] >= 5000 and counts["full closes"] >= 100, (scenario, counts)
    perp = seen["perp"]
    for key in ("short fills", "stop fills", "ASSET_CAP", "SECTOR_CAP", "GROSS_SCALE", "HALTED"):
        assert perp[key] > 0, (key, perp)
    assert seen["spot"]["MODE_CLIP"] > 0 and seen["stock"]["rejections"] > 0, seen


# -- I5, the buying power: the leverage bound on a gap-free panel --------------------------------


def gap_free_panel(seed: int, symbols: int = 4, bars: int = 240) -> Any:
    """Random walks in which each bar opens at the previous close, with a random target weight in
    a ``weight`` column (raw gross up to 4 times equity, long and short, and many zeros)."""
    rng = random.Random(seed)
    start = datetime(2026, 1, 1, tzinfo=UTC)
    columns: dict[str, list[Any]] = {
        k: [] for k in ("datetime", "symbol", "open", "high", "low", "close", "volume", "weight")
    }
    for s in range(symbols):
        close = rng.uniform(20.0, 400.0)
        for b in range(1, bars + 1):
            opened, close = close, close * math.exp(rng.gauss(0.0, 0.02))
            columns["datetime"].append(start + timedelta(hours=b))
            columns["symbol"].append(f"S{s}")
            columns["open"].append(opened)
            columns["high"].append(max(opened, close) * 1.002)
            columns["low"].append(min(opened, close) * 0.998)
            columns["close"].append(close)
            columns["volume"].append(1e9)
            columns["weight"].append(0.0 if rng.random() < 0.3 else rng.uniform(-2.0, 2.0))
    order = sorted(range(len(columns["symbol"])), key=lambda i: (columns["symbol"][i], i))
    return _core._panel_from_columns({k: [v[i] for i in order] for k, v in columns.items()}, "1h")


def gap_free_run(seed: int, leverage: float, fee_bps: float) -> Run:
    profile = {
        "market_id": "gap_free",
        "currency": "USDT",
        "timezone": "UTC",
        "trading_sessions": ["00:00-24:00"],
        "trading_days_per_year": 365,
        "allow_short": True,
        "max_leverage": leverage,
        "lot_size": 0.001,
        "min_notional": 5.0,
        "taker_fee_bps": fee_bps,
    }
    frame = gap_free_panel(seed)
    result = _core.simulate(
        frame,
        frame["weight"] * 1.0,
        _core.MarketProfile(**profile),
        config=_core.BacktestConfig(slippage_bps=0.0, check=False),
        risk=_core.RiskConfig(max_gross_leverage=leverage, position_mode="LONG_SHORT"),
    )
    return run_of(result, frame, f"seed{seed}", f"L{leverage}/{fee_bps}bps", None)


GAP_FREE = [(seed, lev, fee) for seed in range(4) for lev in (1.0, 3.0, 5.0) for fee in (10, 100)]


@pytest.mark.parametrize(("seed", "leverage", "fee_bps"), GAP_FREE)
def test_i5_gross_exposure_after_fills_at_the_decision_price_stays_under_the_bound(
    seed: int, leverage: float, fee_bps: float
) -> None:
    run = gap_free_run(seed, leverage, fee_bps)
    problems, checked, tight = check_leverage_bound(run)
    assert checked > 100, "the bound was checked on too few bars to mean anything"
    assert tight > 10, "the buying power never came close to the bound, so it was not tested"
    assert not problems, "\n".join(problems)
    assert not check_i1(run) and not check_i5(run) and not check_i6(run)


# -- every ledger check can fail: one deliberate defect each -----------------------------------


def with_value(table: Table, column: str, index: int, value: Any) -> Table:
    """A copy of ``table`` with one cell changed."""
    copy = {k: list(v) for k, v in table.items()}
    copy[column][index] = value
    return copy


def first_index(table: Table, wanted: Callable[[int], bool]) -> int:
    return next(i for i in range(len(table["symbol"])) if wanted(i))


@pytest.fixture(scope="module")
def perp(stack: Stack) -> Run:
    run = stack.run("demo_trend", "perp")
    for check in LEDGER_CHECKS.values():
        assert not check(run), "the run the defects are put into must be clean"
    return run


def test_i1_fails_when_the_fees_or_the_equity_do_not_add_up(perp: Run) -> None:
    fees = list(perp.trades["fee"])
    fees[10] *= 1.5
    assert check_i1(perp, trades={**perp.trades, "fee": fees})
    assert check_i1(perp, equity=with_value(perp.equity, "equity", 500, perp.equity["equity"][500] + 1.0))
    assert check_i1(perp, equity=with_value(perp.equity, "cash", 500, 0.0))


def test_i2_fails_for_a_fill_on_the_decision_bar_or_against_the_decision(perp: Run) -> None:
    rebalance = first_index(perp.trades, lambda i: perp.trades["reason"][i] == "REBALANCE")
    opposite = "SELL" if perp.trades["side"][rebalance] == "BUY" else "BUY"
    assert check_i2(perp, trades=with_value(perp.trades, "side", rebalance, opposite))
    early = with_value(perp.trades, "datetime", rebalance, perp.bars.times[0])
    assert check_i2(perp, trades=early)
    stop = first_index(perp.trades, lambda i: perp.trades["reason"][i] != "REBALANCE")
    assert check_i2(perp, trades=with_value(perp.trades, "datetime", stop, perp.bars.times[0]))


def test_i5_fails_off_the_step_below_the_floors_and_for_negative_cash(
    perp: Run, stack: Stack
) -> None:
    closing = {(f.when, f.symbol) for f in replay(perp)[1] if f.after == 0.0}
    opening = first_index(
        perp.trades,
        lambda i: (perp.trades["datetime"][i], perp.trades["symbol"][i]) not in closing,
    )
    off_step = perp.trades["qty"][opening] * 1.00037
    assert check_i5(perp, trades=with_value(perp.trades, "qty", opening, off_step))
    strict = {s: {"min_qty": 1e6} for s in perp.bars.close[perp.bars.times[0]]}
    assert check_i5(replace(perp, sizes=strict))
    spot = stack.run("demo_trend", "spot")
    assert not check_i5(spot)
    assert check_i5(spot, equity=with_value(spot.equity, "cash", 300, -1.0))
    assert check_i5(spot, trades=with_value(spot.trades, "side", 0, "SELL"))  # a short, no cash


def test_the_leverage_bound_fails_for_fills_larger_than_the_buying_power() -> None:
    run = gap_free_run(0, 3.0, 10)
    assert not check_leverage_bound(run)[0]
    bigger = {**run.trades, "qty": [q * 1.2 for q in run.trades["qty"]]}
    assert check_leverage_bound(run, trades=bigger)[0]


def test_i6_fails_for_a_weight_over_a_cap_or_over_its_raw_value(perp: Run) -> None:
    held = first_index(perp.positions, lambda i: abs(perp.positions["target_weight"][i]) > 0.1)
    over_cap = with_value(perp.positions, "target_weight", held, 0.9)
    assert check_i6(perp, positions=over_cap)
    raw = with_value(perp.positions, "raw_weight", held, 0.01)
    assert check_i6(perp, positions=raw)
    unbalanced = {**perp.positions, "target_weight": [0.05] * len(perp.positions["symbol"])}
    assert check_i6(perp, positions=unbalanced)  # gross and sector sums over the caps


def test_i8_fails_when_a_price_comes_from_after_the_decision(perp: Run) -> None:
    later = perp.positions["datetime"][7] + timedelta(hours=1)
    assert check_i8(perp, positions=with_value(perp.positions, "price_time", 7, later))
    assert check_i8(perp, positions=with_value(perp.positions, "price", 7, 1.0))
