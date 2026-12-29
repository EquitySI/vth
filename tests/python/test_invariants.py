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

import moved_profiles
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


# Runs argv[1:] as the command line of a new terminal: the child leads its session and the
# foreground process group of a new pseudo-terminal, as a person's own call (``runs export
# --out`` works only there). What the child prints is passed on.
TERMINAL = """\
import os, pty, sys
pid, fd = pty.fork()
if pid == 0:
    os.execv(sys.argv[1], sys.argv[1:])
while True:
    try:
        chunk = os.read(fd, 65536)
    except OSError:
        break
    if not chunk:
        break
    os.write(1, chunk)
sys.exit(os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]))
"""


def vth_typed(home: Path, *args: str, **extra_env: str) -> subprocess.CompletedProcess[str]:
    """One ``vth`` command typed on a new terminal (:data:`TERMINAL`)."""
    main = [sys.executable, "-c", "from vector_trading.cli.main import main; main()"]
    return subprocess.run(
        [sys.executable, "-c", TERMINAL, *main, *args],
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
    moved_profiles.put(home / "profiles", "binance_perp", "vn_stock_hose")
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
                found.append(
                    f"I1 {run.alpha}/{run.scenario} {step.when}: {name} {theirs} != {mine}"
                )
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
            found.append(
                f"{label}: order value {notional} below the minimum notional {min_notional}"
            )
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
    limit = (
        leverage
        if leverage is not None
        else min(run.profile["max_leverage"], run.risk["max_gross_leverage"])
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
    rng = random.Random(seed)  # noqa: S311 - seeded test data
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
    assert check_i1(
        perp, equity=with_value(perp.equity, "equity", 500, perp.equity["equity"][500] + 1.0)
    )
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


# -- I3: no future data -----------------------------------------------------------------------

#: The sample's first 1,500 hourly bars; the run ends at this bar and the rest is the future.
END_BAR = 900
GARBAGE_BARS = 60


def outputs(result: Any) -> dict[str, Any]:
    """Everything a backtest returns that depends on the data."""
    return {
        "equity": dict(result.equity),
        "trades": dict(result.trades),
        "positions": dict(result.positions or {}),
        "rejections": dict(result.rejections),
        "metrics": dict(result.metrics),
        "events": list(result.events),
        "diagnostics": {k: v for k, v in result.diagnostics.items() if k != "bars"},
    }


def garbage_after(path: Path, end: datetime, target: Path, seed: int) -> Path:
    """The panel at ``path`` cut at ``end``, then ``GARBAGE_BARS`` arbitrary bars after it: wild
    prices and volumes in every symbol, and a symbol that exists only in the future."""
    rng = random.Random(seed)  # noqa: S311 - seeded test data
    base = pl.read_parquet(path)
    time_type = base.schema["datetime"]
    if time_type.time_zone is None:  # type: ignore[union-attr]
        end = end.replace(tzinfo=None)
    kept = base.filter(pl.col("datetime") <= end)
    step = timedelta(hours=1)
    rows: list[dict[str, Any]] = []
    for symbol in [*sorted(kept["symbol"].unique().to_list()), "ZZZUSDT"]:
        price = rng.uniform(1.0, 1000.0)
        for n in range(1, GARBAGE_BARS + 1):
            opened, price = price, price * rng.choice((0.2, 0.7, 1.0, 1.4, 5.0))
            high, low = max(opened, price) * 1.5, min(opened, price) * 0.5
            rows.append(
                {
                    "datetime": end + n * step, "symbol": symbol, "open": opened, "high": high,
                    "low": low, "close": price, "volume": rng.uniform(0.0, 1e9),
                }
            )  # fmt: skip
    future = pl.DataFrame(rows).with_columns(pl.col("datetime").cast(time_type))
    pl.concat([kept, future]).sort(["symbol", "datetime"]).write_parquet(target)
    return target


@pytest.fixture(scope="module")
def i3_panels(stack: Stack) -> tuple[datetime, Any, Any]:
    """The cut-off bar, the sample cut there, and the sample cut there with garbage after it."""
    sample = stack.frames["sample"]
    end = sorted(set(sample["datetime"].to_list()))[END_BAR]
    cut = sample.slice_time(None, end)
    path = stack.home / "data" / "sample_panel.parquet"
    noisy = vt.load_data(garbage_after(path, end, stack.home / "garbage.parquet", seed=3))
    return end, cut, noisy


@pytest.mark.parametrize("alpha", ALPHAS)
def test_i3_bars_appended_after_the_end_change_nothing(
    stack: Stack, i3_panels: tuple[datetime, Any, Any], alpha: str
) -> None:
    end, cut, noisy = i3_panels
    full = stack.frames["sample"]
    config = {"check": False, "end": end}
    runs = {
        "real future": vt.backtest(full, alpha, config=config),
        "garbage future": vt.backtest(noisy, alpha, config=config),
        "no future": vt.backtest(cut, alpha, config={"check": False}),
    }
    expected = outputs(runs["no future"])
    for name in ("real future", "garbage future"):
        assert outputs(runs[name]) == expected, name


def test_i3_the_garbage_would_show_if_it_were_read(stack: Stack, i3_panels: Any) -> None:
    """The control: without ``end`` the same alpha on the same panels gives other results, so the
    equality of the test above is a statement about ``end``, not about harmless data."""
    end, cut, noisy = i3_panels
    alpha = "demo_trend"
    with_garbage = outputs(vt.backtest(noisy, alpha, config={"check": False}))
    without = outputs(vt.backtest(cut, alpha, config={"check": False}))
    assert without["trades"]["qty"], "the run must trade for the comparison to mean anything"
    assert with_garbage["equity"]["datetime"][-1] > end
    assert with_garbage["trades"] != without["trades"]
    assert with_garbage["metrics"] != without["metrics"]


# -- I4: the prefix property of every operator and every playbook alpha ---------------------------

PREFIX_ATOL, PREFIX_RTOL = 1e-9, 1e-6  # the defaults of ``vth check``
#: The bars at which the panel is cut: very short prefixes, where windows are not full, and long.
CUTS = (2, 7, 31, 120, 480, 1100)


def operator_inputs(spec: Mapping[str, Any], frame: Any) -> list[Any]:
    """One argument for each input an operator names: a column of the panel, a derived series, or
    the panel itself."""
    derived: dict[str, Callable[[Any], Any]] = {
        "x": lambda f: f["close"],
        "s": lambda f: f["close"],
        "y": lambda f: f["volume"],
        "benchmark": lambda f: f["volume"],
        "group": lambda f: f["close"] * 0.0,
        "a": lambda f: f["open"],
        "b": lambda f: f["close"],
        "cond": lambda f: f["close"] > f["open"],
        "entry": lambda f: f["close"] > f["open"],
        "exit": lambda f: f["close"] < f["open"],
        "anchor": lambda f: f["close"] > f["open"],
        "df_or_dt": lambda f: f,
    }
    return [derived[name](frame) if name in derived else frame[name] for name in spec["inputs"]]


def operator_params(spec: Mapping[str, Any]) -> dict[str, Any]:
    """The parameters an operator cannot do without: the ones the registry lists with no default
    (``n``, ``symbol``) and the annualizing keyword the operators require."""
    extra = {"n": 2, "symbol": "BTCUSDT", "periods_per_year": 365.0}
    return {p["name"]: extra[p["name"]] for p in spec["params"] if p["name"] in extra}


def flat(output: Any) -> list[list[Any]]:
    """The columns an operator returns, as lists, one list per output."""
    return [s.to_list() for s in (output if isinstance(output, tuple) else (output,))]


def same(a: Any, b: Any) -> bool:
    if a is None or b is None:
        return a is b
    if isinstance(a, float) and isinstance(b, float):
        if math.isnan(a) or math.isnan(b):
            return math.isnan(a) and math.isnan(b)
        return math.isclose(a, b, rel_tol=PREFIX_RTOL, abs_tol=PREFIX_ATOL)
    return bool(a == b)


def prefix_mismatches(
    call: Callable[[Any], Any], frame: Any, cuts: Sequence[int] = CUTS
) -> Problems:
    """Apply ``call`` to the whole panel and to the panel cut after each bar in ``cuts``; the
    rows of a cut must equal the same rows of the whole (Spec 06 section 3)."""
    times = [t for t in frame["datetime"].to_list()]
    bar_times = sorted(set(times))
    whole = flat(call(frame))
    found: Problems = []
    for cut in cuts:
        when = bar_times[min(cut, len(bar_times) - 1)]
        rows = [i for i, t in enumerate(times) if t <= when]
        part = flat(call(frame.slice_time(None, when)))
        for k, (full, cut_out) in enumerate(zip(whole, part, strict=True)):
            if len(cut_out) != len(rows):
                found.append(f"output {k} has {len(cut_out)} rows after a cut at {when}")
                continue
            for i, got in zip(rows, cut_out, strict=True):
                if not same(full[i], got):
                    found.append(
                        f"output {k} row {i}: {full[i]} whole, {got} after a cut at {when}"
                    )
                    break
    return found


@pytest.mark.parametrize("spec", OPERATORS, ids=[s["name"] for s in OPERATORS])
def test_i4_every_registered_operator_passes_the_prefix_test(
    stack: Stack, spec: Mapping[str, Any]
) -> None:
    frame = stack.frames["sample"]
    op = getattr(ta, spec["name"])
    params = operator_params(spec)

    def call(f: Any) -> Any:
        return op(*operator_inputs(spec, f), **params)

    assert any(v is not None and v == v for col in flat(call(frame)) for v in col), "all null"
    problems = prefix_mismatches(call, frame)
    assert not problems, f"{spec['name']} reads later bars:\n" + "\n".join(problems[:5])


def test_i4_the_operator_list_is_the_one_vth_ta_list_prints(stack: Stack) -> None:
    listed = vth_json(stack.home, "ta", "list")["items"]
    assert sorted(i["name"] for i in listed) == sorted(s["name"] for s in OPERATORS)
    assert len(OPERATORS) > 100
    for item in listed:  # an operator the helpers cannot feed would be silently skipped
        spec = next(s for s in OPERATORS if s["name"] == item["name"])
        assert item["inputs"] == spec["inputs"]


def test_i4_the_prefix_test_can_fail(stack: Stack) -> None:
    """A custom operator that returns the number of rows it sees reads the future."""

    def row_count(x: Any) -> Any:
        return x * 0.0 + float(len(x))

    ta.register_ta("ts_row_count")(row_count)
    try:
        problems = prefix_mismatches(lambda f: ta.ts_row_count(f["close"]), stack.frames["sample"])
    finally:
        ta.clear_custom()
    assert problems


@pytest.mark.parametrize("alpha", ALPHAS)
def test_i4_every_playbook_alpha_passes_the_prefix_test(stack: Stack, alpha: str) -> None:
    report = vt.check_alpha(stack.frames["sample"], alpha, samples=12, lookback=False)
    assert report.prefix_status == "PASS", report.message
    assert report.prefix_bars_tested >= 10 and not report.prefix_mismatches


LEAKY_ALPHA = """from vector_trading import DataFrame, Series, register_alpha, ta


def row_count(x: Series) -> Series:
    return x * 0.0 + float(len(x))


if 'ts_row_count' not in ta.CUSTOM:
    ta.register_ta('ts_row_count')(row_count)


@register_alpha(name='leaky')
def leaky(df: DataFrame) -> Series:
    return ta.ts_row_count(df['close'])
"""


def test_i4_the_alpha_check_can_fail(
    stack: Stack, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "leaky.py").write_text(LEAKY_ALPHA)
    monkeypatch.setenv("VT_ALPHAS_DIR", str(tmp_path))
    registry.clear()
    try:
        report = vt.check_alpha(stack.frames["sample"], "leaky", samples=12, lookback=False)
    finally:
        registry.clear()
        ta.clear_custom()
    assert report.prefix_status == "FAIL" and report.prefix_mismatches


def test_i4_the_alpha_list_is_the_one_vth_alphas_list_prints(stack: Stack) -> None:
    assert not ALPHA_LOAD_ERRORS, ALPHA_LOAD_ERRORS
    listed = vth_json(stack.home, "alphas", "list")["items"]
    assert sorted(a["name"] for a in listed) == sorted(ALPHAS)
    assert all(a["error"] is None for a in listed)
    assert len(ALPHAS) >= len(list(ALPHAS_DIR.glob("*.py")))  # no file registers nothing


# -- I7: determinism ---------------------------------------------------------------------------

#: Runs every alpha in a fresh process and writes what ``BacktestResult.to_parquet`` writes.
WRITE_RUNS = """
import json, sys
from pathlib import Path
import vector_trading as vt

out, data, setup, *alphas = sys.argv[1:]
setup = json.loads(setup)
frame = vt.load_data(data)
for name in alphas:
    result = vt.backtest(
        frame, name, profile=setup["profile"], config=setup["config"], risk=setup["risk"],
        instruments=setup["instruments"],
    )
    result.to_parquet(Path(out) / name)
"""


def digests(directory: Path) -> dict[str, str]:
    return {
        str(path.relative_to(directory)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(directory.rglob("*"))
        if path.is_file()
    }


def write_runs(
    stack: Stack, out: Path, scenario: str, alphas: Sequence[str], **env: str
) -> dict[str, str]:
    spec = SCENARIOS[scenario]
    setup = {
        "profile": spec.profile,
        "config": spec.config,
        "risk": spec.risk,
        "instruments": spec.instruments,
    }
    data = stack.home / "data" / "sample_panel.parquet"
    done = subprocess.run(
        [sys.executable, "-c", WRITE_RUNS, str(out), str(data), json.dumps(setup), *alphas],
        capture_output=True,
        text=True,
        env=cli_env(stack.home, **env),
        timeout=600,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    return digests(out)


def test_i7_two_runs_write_byte_identical_parquet_and_json(stack: Stack, tmp_path: Path) -> None:
    """Every alpha, in a fresh process each time: ``equity``, ``trades`` and ``positions`` as
    Parquet and ``result.json``, with the default thread count and with ``POLARS_MAX_THREADS=1``."""
    first = write_runs(stack, tmp_path / "a", "perp", ALPHAS)
    again = write_runs(stack, tmp_path / "b", "perp", ALPHAS)
    one_thread = write_runs(stack, tmp_path / "c", "perp", ALPHAS, POLARS_MAX_THREADS="1")
    assert len(first) == 4 * len(ALPHAS)
    assert first == again, "two identical runs differ"
    assert first == one_thread, "the thread count changes the output"


def test_i7_the_comparison_can_fail(stack: Stack, tmp_path: Path) -> None:
    """Another slippage is another run: its files must not hash like the first run's."""
    first = write_runs(stack, tmp_path / "a", "spot", ["demo_trend"])
    spec = SCENARIOS["spot"]
    other = {**SCENARIOS, "spot": replace(spec, config={**spec.config, "slippage_bps": 6.0})}
    saved = dict(SCENARIOS)
    SCENARIOS.update(other)
    try:
        changed = write_runs(stack, tmp_path / "b", "spot", ["demo_trend"])
    finally:
        SCENARIOS.update(saved)
    assert first != changed
    assert first["demo_trend/equity.parquet"] != changed["demo_trend/equity.parquet"]


#: The fields of ``vth backtest --json`` that name this run or measure its wall time (the run id,
#: the duration of the command and the milliseconds the alpha took); everything else is data.
RUN_FIELDS = ("run_id", "duration_ms")


def data_of(document: dict[str, Any]) -> dict[str, Any]:
    kept = {k: v for k, v in document.items() if k not in RUN_FIELDS}
    kept["diagnostics"] = {k: v for k, v in document["diagnostics"].items() if k != "alpha_ms"}
    return kept


CLI_RISK = json.dumps({"max_gross_leverage": 1.2, "max_asset_weight": 0.5, "stop_loss_pct": 0.03})


def cli_backtest(home: Path, alpha: str, **env: str) -> tuple[dict[str, Any], dict[str, bytes]]:
    """``vth backtest --json`` and the three tables of the stored run, exported as Parquet."""
    args = ["backtest", "-a", alpha, "-d", "sample_panel", "-p", "binance_perp", "--rerun"]
    data = vth_json(home, *args, "--risk", CLI_RISK, **env)
    tables: dict[str, bytes] = {}
    for what in ("equity", "trades", "positions"):
        target = home / f"{data['run_id']}_{what}.parquet"
        out = vth_typed(
            home, "runs", "export", data["run_id"], "--what", what, "-o", str(target), **env
        )
        assert out.returncode == 0, out.stdout + out.stderr
        tables[what] = target.read_bytes()
    return data_of(data), tables


@pytest.mark.parametrize("alpha", ["cs_momentum", "demo_trend"])
def test_i7_the_command_gives_the_same_json_and_parquet_every_time(
    stack: Stack, alpha: str
) -> None:
    home = stack.home
    first = cli_backtest(home, alpha)
    again = cli_backtest(home, alpha)
    one_thread = cli_backtest(home, alpha, POLARS_MAX_THREADS="1")
    assert first[0]["trades_count"] > 0
    for name, other in (("a second run", again), ("one thread", one_thread)):
        assert json.dumps(first[0], sort_keys=True) == json.dumps(other[0], sort_keys=True), name
        assert first[1] == other[1], name


def test_i7_the_json_comparison_can_fail(stack: Stack) -> None:
    first = cli_backtest(stack.home, "demo_trend")
    data = vth_json(
        stack.home, "backtest", "-a", "demo_trend", "-d", "sample_panel", "-p", "binance_perp",
        "--rerun", "--risk", CLI_RISK, "--slippage-bps", "6",
    )  # fmt: skip
    assert data_of(data) != first[0]


# -- I10: the public API -----------------------------------------------------------------------


def api_differences(exported: Sequence[str], stored: Sequence[str]) -> Problems:
    found = [
        f"exported but not in public_api.txt: {n}" for n in sorted(set(exported) - set(stored))
    ]
    found += [
        f"in public_api.txt but not exported: {n}" for n in sorted(set(stored) - set(exported))
    ]
    found += [f"listed twice: {n}" for n in sorted({n for n in exported if exported.count(n) > 1})]
    return found


def test_i10_the_exported_names_equal_the_stored_list() -> None:
    stored = PUBLIC_API.read_text(encoding="utf-8").splitlines()
    assert stored == sorted(stored), "public_api.txt is one name per line, sorted"
    assert api_differences(list(vt.__all__), stored) == []
    for name in stored:  # every stored name is importable, including the lazy ones
        assert getattr(vt, name) is not None, name


def test_i10_the_comparison_can_fail() -> None:
    names = list(vt.__all__)
    assert api_differences(names, names[1:])  # a name was added and not stored
    assert api_differences(names[1:], names)  # a name was removed and still stored
    assert api_differences([*names, names[0]], names)  # a name listed twice
