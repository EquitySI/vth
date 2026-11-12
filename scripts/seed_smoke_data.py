#!/usr/bin/env python3
"""Apply the snapshot-store schema and fill it with synthetic smoke data.

Purpose: let UI developers work on the runs, run-detail, optimize and compare pages before the
backend CLI exists. Everything inserted here is SYNTHETIC. It was not produced by the engine, its
trades and equity curves are only loosely tied together, and none of it says anything about any
strategy. Every seeded run has a note that starts with "[smoke]".

Usage:
    python scripts/seed_smoke_data.py                    # schema + smoke data into ./alpha.sqlite3
    python scripts/seed_smoke_data.py --schema-only      # only apply the migrations
    python scripts/seed_smoke_data.py --reset            # remove earlier smoke runs, then reseed
    python scripts/seed_smoke_data.py --purge            # remove smoke runs only
    python scripts/seed_smoke_data.py --format json      # artifacts as JSON (no polars needed)

Uses only the standard library; Polars (if importable) is used to write real `parquet+zstd`
artifacts. Output is deterministic (seed 7) except for the `applied_at` of the migrations.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import math
import random
import sqlite3
import sys
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
MIGRATIONS_DIR = ROOT / "vector_trading" / "store" / "migrations"
SMOKE_PREFIX = "[smoke] "
ENGINE_VERSION = "0.1.0"
SEED = 7
METRIC_KEYS = (
    "total_return",
    "cagr",
    "annual_volatility",
    "sharpe_ratio",
    "sortino_ratio",
    "max_drawdown",
    "max_drawdown_days",
    "calmar_ratio",
    "var_95",
    "trades",
    "round_trips",
    "win_rate",
    "profit_factor",
    "avg_win_loss_ratio",
    "turnover",
    "avg_gross_exposure",
    "avg_net_exposure",
    "fees_paid",
    "fee_rate",
)


def out(text: str) -> None:
    sys.stdout.write(text + "\n")


def iso(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def canon(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def clean(value: Any) -> Any:
    """JSON-safe: NaN and infinity become None, floats are rounded for readable rows."""
    if isinstance(value, float):
        return None if (math.isnan(value) or math.isinf(value)) else round(value, 8)
    if isinstance(value, dict):
        return {k: clean(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [clean(v) for v in value]
    return value


# --------------------------------------------------------------------------------------------
# Reference data: datasets, profiles, alphas
# --------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Dataset:
    path: str
    interval: str
    bars: int
    symbols: tuple[str, ...]
    last_end: datetime

    @property
    def step(self) -> timedelta:
        return timedelta(hours=1) if self.interval == "1h" else timedelta(days=1)

    @property
    def bars_per_year(self) -> float:
        return 8760.0 if self.interval == "1h" else 365.0

    @property
    def fingerprint(self) -> str:
        return "vt1:" + sha("smoke-dataset:" + self.path)

    def times(self) -> list[datetime]:
        first = self.last_end - self.step * (self.bars - 1)
        return [first + self.step * i for i in range(self.bars)]


HOURLY = Dataset(
    "data/sample_crypto_panel.parquet",
    "1h",
    4320,
    tuple(f"SYM{i:02d}USDT" for i in range(1, 9)),
    datetime(2025, 6, 30, 0, 0, tzinfo=UTC),
)
DAILY = Dataset(
    "data/sample_crypto_daily.parquet",
    "1d",
    720,
    tuple(f"SYM{i:02d}USDT" for i in range(1, 6)),
    datetime(2025, 7, 1, 0, 0, tzinfo=UTC),
)

BINANCE_SPOT = {
    "market_id": "binance_spot",
    "description": "Binance spot market, default fee tier, USDT quote",
    "currency": "USDT",
    "timezone": "UTC",
    "trading_sessions": ["00:00-24:00"],
    "weekmask": "1111111",
    "holidays": [],
    "trading_days_per_year": 365,
    "allow_short": False,
    "max_leverage": 1.0,
    "lot_size": 0.00001,
    "min_qty": 0.00001,
    "min_notional": 5.0,
    "tick_size": 0.01,
    "taker_fee_bps": 10.0,
    "maker_fee_bps": 10.0,
}
LONGSHORT = {
    **BINANCE_SPOT,
    "market_id": "binance_spot_longshort",
    "description": "Research profile that allows free short positions (not realistic)",
    "allow_short": True,
    "max_leverage": 2.0,
}
PROFILES = {"binance_spot": BINANCE_SPOT, "binance_spot_longshort": LONGSHORT}

ALPHAS: dict[str, dict[str, Any]] = {
    "sample_momentum": {"lookback": 20, "ema_span": 50, "top_pct": 0.2},
    "cs_momentum": {"lookback": 20, "ema_span": 50, "top_n": 5},
    "trend_atr": {"fast_span": 10, "slow_span": 30, "atr_period": 14, "atr_window": 20},
    "quantile_reversion": {"window": 30, "depth": 1.0},
    "liquidity_reversal": {"amihud_window": 20, "ret_window": 5},
    "iqr_breakout": {"window": 30, "k": 1.0},
}


def alpha_sha(name: str) -> str:
    return sha("smoke-alpha-source:" + name)


BACKTEST_CONFIG = {
    "initial_cash": 10000.0,
    "fill_at": "next_open",
    "slippage_bps": 5.0,
    "max_volume_pct": None,
    "rebalance_tolerance_pct": 0.0025,
    "cash_buffer_pct": 0.002,
    "start": None,
    "end": None,
    "risk_free_rate": 0.0,
    "check": True,
    "check_samples": 5,
    "record_positions": True,
}
RISK_DEFAULT = {
    "position_mode": None,
    "max_gross_leverage": 1.0,
    "max_asset_weight": None,
    "max_sector_weight": None,
    "stop_loss_pct": None,
    "take_profit_pct": None,
    "trailing_stop_pct": None,
    "atr_stop_mult": None,
    "atr_stop_period": 14,
    "max_holding_bars": None,
    "stop_cooldown_bars": 0,
    "stop_execution": "INTRABAR",
    "max_portfolio_dd_pct": None,
    "daily_loss_limit_pct": None,
}

# --------------------------------------------------------------------------------------------
# Synthetic market, equity, trades, positions
# --------------------------------------------------------------------------------------------


def make_prices(rng: random.Random, ds: Dataset) -> dict[str, list[float]]:
    """Per-symbol close series: geometric random walk with a shared market factor."""
    sd = 0.55 / math.sqrt(ds.bars_per_year)
    mu = 0.10 / ds.bars_per_year
    market = [rng.gauss(mu, sd * 0.7) for _ in range(ds.bars)]
    prices: dict[str, list[float]] = {}
    for symbol in ds.symbols:
        price = math.exp(rng.uniform(math.log(0.5), math.log(60000)))
        series = []
        for i in range(ds.bars):
            price *= math.exp(market[i] + rng.gauss(0, sd * 0.7))
            series.append(price)
        prices[symbol] = series
    return prices


@dataclass
class Sim:
    """One simulated period: equity rows, fills, and the exposure path."""

    times: list[datetime]
    equity: list[dict[str, Any]]
    trades: list[dict[str, Any]]
    initial: float
    interval: timedelta
    events: list[dict[str, Any]] = field(default_factory=list)


def simulate_equity(
    rng: random.Random,
    times: list[datetime],
    initial: float,
    ann_mu: float,
    ann_sigma: float,
    bars_per_year: float,
    mode: str = "long",
    avg_gross: float = 0.7,
) -> list[dict[str, Any]]:
    mu_b = ann_mu / bars_per_year
    sd_b = ann_sigma / math.sqrt(bars_per_year)
    n = len(times)
    equity = initial
    peak = initial
    gross = net = 0.0
    left = 0
    rows = []
    for i in range(n):
        cost = 0.0
        if left <= 0:
            left = rng.randint(max(2, n // 60), max(4, n // 12))
            old_gross = gross
            if mode == "longshort":
                gross = rng.choice([1.0, 1.4, 1.8])
                net = rng.uniform(-0.05, 0.05)
            else:
                gross = 1.0 if rng.random() < avg_gross else 0.0
                net = gross
            cost = 0.0015 * abs(gross - old_gross)
        left -= 1
        ret = rng.gauss(mu_b, sd_b)
        exposure = net if mode == "long" else 1.0 if gross else 0.0
        equity *= max(0.05, 1.0 + exposure * ret - cost)
        peak = max(peak, equity)
        positions_value = net * equity
        rows.append(
            {
                "datetime": times[i],
                "cash": equity - positions_value,
                "positions_value": positions_value,
                "equity": equity,
                "drawdown": equity / peak - 1.0,
                "gross_exposure": gross,
                "net_exposure": net,
            }
        )
    return rows


def simulate_trades(
    rng: random.Random,
    times: list[datetime],
    closes: dict[str, list[float]],
    equity: list[dict[str, Any]],
    n_fills: int,
    long_short: bool,
    stops: bool,
    offset: int = 0,
) -> list[dict[str, Any]]:
    """Round trips: an opening fill (pnl null) and a closing fill (pnl net of the closing fee)."""
    n = len(times)
    symbols = sorted(closes)
    fills: list[dict[str, Any]] = []
    if n < 4:
        return fills
    for _ in range(n_fills // 2):
        i = rng.randrange(1, n - 2)
        j = min(n - 1, i + rng.randint(2, max(3, n // 15)))
        symbol = rng.choice(symbols)
        short = long_short and rng.random() < 0.4
        px_in = closes[symbol][offset + i]
        px_out = closes[symbol][offset + j]
        slip = 0.0005
        entry = px_in * (1 - slip if short else 1 + slip)
        exit_ = px_out * (1 + slip if short else 1 - slip)
        qty = round(equity[i]["equity"] * rng.uniform(0.05, 0.25) / entry, 5)
        if qty <= 0:
            continue
        fee_in = qty * entry * 10 / 10000
        fee_out = qty * exit_ * 10 / 10000
        direction = -1.0 if short else 1.0
        pnl = (exit_ - entry) * qty * direction - fee_out
        reason = "REBALANCE"
        if stops and rng.random() < 0.25:
            reason = rng.choice(["STOP_LOSS", "TRAILING_STOP", "TAKE_PROFIT"])
        fills.append(
            {
                "datetime": times[i + 1],
                "symbol": symbol,
                "side": "SELL" if short else "BUY",
                "qty": qty,
                "price": entry,
                "value": qty * entry,
                "fee": fee_in,
                "pnl": None,
                "reason": "REBALANCE",
            }
        )
        fills.append(
            {
                "datetime": times[j],
                "symbol": symbol,
                "side": "BUY" if short else "SELL",
                "qty": qty,
                "price": exit_,
                "value": qty * exit_,
                "fee": fee_out,
                "pnl": pnl,
                "reason": reason,
            }
        )
    fills.sort(key=lambda f: (f["datetime"], f["symbol"]))
    return fills


def positions_rows(
    rng: random.Random,
    times: list[datetime],
    closes: dict[str, list[float]],
    equity: list[dict[str, Any]],
    long_short: bool,
    offset: int = 0,
) -> list[dict[str, Any]]:
    """Positions frame: raw and target weights per (datetime, symbol)."""
    symbols = sorted(closes)
    rows = []
    held = {s: 0.0 for s in symbols}
    for i, moment in enumerate(times):
        if i % max(3, len(times) // 80) == 0:
            for s in symbols:
                if long_short:
                    held[s] = rng.choice([-1.0, 0.0, 1.0])
                else:
                    held[s] = 1.0 if rng.random() < 0.4 else 0.0
        gross_raw = sum(abs(v) for v in held.values())
        limit = 2.0 if long_short else 1.0
        scale = limit / gross_raw if gross_raw > limit else 1.0
        active = equity[i]["gross_exposure"] > 0
        for s in symbols:
            raw = held[s]
            target = raw * scale if active else 0.0
            rule = "GROSS_SCALE" if (active and scale < 1.0 and raw) else "NONE"
            rows.append(
                {
                    "datetime": moment,
                    "symbol": s,
                    "raw_weight": raw,
                    "target_weight": target,
                    "price": closes[s][offset + i],
                    "price_time": moment,
                    "rule": rule,
                }
            )
    return rows


# --------------------------------------------------------------------------------------------
# Metrics (definitions of specs/10_BACKTEST_ENGINE.md section 5)
# --------------------------------------------------------------------------------------------


def percentile(values: list[float], q: float) -> float:
    ordered = sorted(values)
    pos = (len(ordered) - 1) * q
    lo, hi = math.floor(pos), math.ceil(pos)
    return ordered[lo] + (ordered[hi] - ordered[lo]) * (pos - lo)


def compute_metrics(sim: Sim, days_per_year: float = 365.0) -> dict[str, Any]:
    eq = sim.equity
    initial = sim.initial
    daily: dict[Any, tuple[datetime, float]] = {}
    for row in eq:
        key = (row["datetime"] - sim.interval).date()
        daily[key] = (row["datetime"], row["equity"])
    dates = sorted(daily)
    values = [daily[d][1] for d in dates]
    returns = [values[k] / values[k - 1] - 1.0 for k in range(1, len(values))]
    returns = [values[0] / initial - 1.0, *returns]
    end_equity = eq[-1]["equity"]
    span_days = max(
        1e-9, (eq[-1]["datetime"] - (eq[0]["datetime"] - sim.interval)).total_seconds() / 86400
    )
    enough = len(returns) >= 20
    mean_r = sum(returns) / len(returns)
    std = math.sqrt(sum((r - mean_r) ** 2 for r in returns) / (len(returns) - 1)) if enough else 0
    down = math.sqrt(sum(min(r, 0.0) ** 2 for r in returns) / len(returns))
    peak = initial
    worst = 0.0
    peak_date = dates[0]
    longest = 0
    for d, v in zip(dates, values, strict=True):
        if v >= peak:
            longest = max(longest, (d - peak_date).days)
            peak, peak_date = v, d
        worst = min(worst, v / peak - 1.0)
    if values[-1] < peak:
        longest = max(longest, (dates[-1] - peak_date).days)
    cagr = (end_equity / initial) ** (365.25 / span_days) - 1.0
    fills = sim.trades
    closes = [f["pnl"] for f in fills if f["pnl"] is not None]
    wins = [p for p in closes if p > 0]
    losses = [p for p in closes if p <= 0]
    traded = sum(abs(f["value"]) for f in fills)
    mean_eq = sum(r["equity"] for r in eq) / len(eq)
    fees = sum(f["fee"] for f in fills)
    sharpe = mean_r / std * math.sqrt(days_per_year) if enough and std > 0 else None
    sortino = mean_r / down * math.sqrt(days_per_year) if enough and down > 0 else None
    return {
        "total_return": end_equity / initial - 1.0,
        "cagr": cagr,
        "annual_volatility": std * math.sqrt(days_per_year) if enough else None,
        "sharpe_ratio": sharpe,
        "sortino_ratio": sortino,
        "max_drawdown": worst,
        "max_drawdown_days": longest,
        "calmar_ratio": cagr / abs(worst) if enough and worst < 0 else None,
        "var_95": percentile(returns, 0.05) if enough else None,
        "trades": len(fills),
        "round_trips": len(closes),
        "win_rate": len(wins) / len(closes) if closes else None,
        "profit_factor": sum(wins) / abs(sum(losses)) if wins and losses and sum(losses) else None,
        "avg_win_loss_ratio": (sum(wins) / len(wins)) / abs(sum(losses) / len(losses))
        if wins and losses and sum(losses)
        else None,
        "turnover": traded / (2 * mean_eq) * (365.25 / span_days),
        "avg_gross_exposure": sum(r["gross_exposure"] for r in eq) / len(eq),
        "avg_net_exposure": sum(r["net_exposure"] for r in eq) / len(eq),
        "fees_paid": fees,
        "fee_rate": fees / initial,
    }


def spearman(xs: list[float], ys: list[float]) -> float | None:
    def ranks(values: list[float]) -> list[float]:
        order = sorted(range(len(values)), key=lambda k: values[k])
        out_ranks = [0.0] * len(values)
        k = 0
        while k < len(order):
            m = k
            while m + 1 < len(order) and values[order[m + 1]] == values[order[k]]:
                m += 1
            for t in range(k, m + 1):
                out_ranks[order[t]] = (k + m) / 2 + 1
            k = m + 1
        return out_ranks

    if len(xs) < 3:
        return None
    rx, ry = ranks(xs), ranks(ys)
    mx, my = sum(rx) / len(rx), sum(ry) / len(ry)
    num = sum((a - mx) * (b - my) for a, b in zip(rx, ry, strict=True))
    den = math.sqrt(sum((a - mx) ** 2 for a in rx) * sum((b - my) ** 2 for b in ry))
    return num / den if den else None


# --------------------------------------------------------------------------------------------
# Artifact encoding
# --------------------------------------------------------------------------------------------

COLUMNS = {
    "equity": [
        "datetime",
        "cash",
        "positions_value",
        "equity",
        "drawdown",
        "gross_exposure",
        "net_exposure",
    ],
    "trades": ["datetime", "symbol", "side", "qty", "price", "value", "fee", "pnl", "reason"],
    "positions": [
        "datetime",
        "symbol",
        "raw_weight",
        "target_weight",
        "price",
        "price_time",
        "rule",
    ],
}


def encode_table(kind: str, rows: list[dict[str, Any]], fmt: str) -> tuple[str, bytes]:
    cols = COLUMNS[kind]
    if fmt == "parquet":
        import polars as pl

        data = {c: [r[c] for r in rows] for c in cols}
        frame = pl.DataFrame(data)
        for c in ("datetime", "price_time"):
            if c in cols:
                frame = frame.with_columns(pl.col(c).cast(pl.Datetime("ns", "UTC")))
        if kind == "trades":
            frame = frame.with_columns(pl.col("pnl").cast(pl.Float64))
        buf = io.BytesIO()
        frame.write_parquet(buf, compression="zstd")
        return "parquet+zstd", buf.getvalue()
    body = {
        "columns": cols,
        "rows": [
            [iso(r[c]) if isinstance(r[c], datetime) else clean(r[c]) for c in cols] for r in rows
        ],
    }
    return "json", json.dumps(body, separators=(",", ":")).encode()


def downsample(rows: list[dict[str, Any]], points: int = 500) -> list[list[Any]]:
    n = len(rows)
    idx = (
        sorted({round(k * (n - 1) / (points - 1)) for k in range(points)})
        if n > points
        else list(range(n))
    )
    return [
        [iso(rows[i]["datetime"]), clean(rows[i]["equity"]), clean(rows[i]["drawdown"])]
        for i in idx
    ]


def assumptions(
    profile: dict[str, Any], risk: dict[str, Any], checked: bool, bars: int
) -> list[str]:
    mode = "long-short" if profile["allow_short"] else "long-only"
    check = f"PASS on {bars} bars" if checked else "skipped (--no-check)"
    return [
        f"Assumptions: profile {profile['market_id']}, fills at next open, slippage 5.0 bps, "
        f"fee {profile['taker_fee_bps']:.1f} bps,",
        f"{mode}, leverage {risk['max_gross_leverage']:.1f}, min order value "
        f"{profile['min_notional']:.1f} {profile['currency']} "
        "(per-symbol values from the instruments table).",
        "No taxes, funding, borrow cost, margin calls or price limits are modelled. "
        "Shorts (if enabled) are free to hold.",
        f"Look-ahead pre-check: {check}.",
    ]


# --------------------------------------------------------------------------------------------
# Run builders
# --------------------------------------------------------------------------------------------


@dataclass
class Ctx:
    rng: random.Random
    fmt: str
    prices: dict[str, dict[str, list[float]]]
    clock: datetime
    conn: sqlite3.Connection
    counts: dict[str, int] = field(default_factory=lambda: {"runs": 0, "steps": 0, "artifacts": 0})

    def next_created_at(self, hours_back: float) -> str:
        return iso(self.clock - timedelta(hours=hours_back))


def run_id_for(key: str) -> str:
    return sha("smoke-run:" + key)[:16]


def params_hash(params: dict[str, Any]) -> str:
    return sha(canon(params))[:16]


def insert_run(ctx: Ctx, row: dict[str, Any]) -> None:
    cols = ", ".join(row)
    marks = ", ".join("?" for _ in row)
    ctx.conn.execute(f"INSERT INTO runs ({cols}) VALUES ({marks})", list(row.values()))  # noqa: S608
    ctx.counts["runs"] += 1


def insert_step(
    ctx: Ctx,
    run_id: str,
    idx: int,
    params: dict[str, Any],
    *,
    rank: int | None,
    eligible: bool,
    error: str | None,
    seconds: float,
    metrics: dict[str, Any] | None,
    test_metrics: dict[str, Any] | None,
) -> None:
    m = metrics or {}
    t = test_metrics or {}
    ctx.conn.execute(
        """INSERT INTO run_steps (run_id, idx, params_hash, params_json, error, eligible, rank,
            seconds, sharpe_ratio, sortino_ratio, calmar_ratio, cagr, total_return,
            annual_volatility, max_drawdown, win_rate, profit_factor, trades, turnover, fee_rate,
            metrics_json, test_sharpe_ratio, test_cagr, test_total_return, test_max_drawdown,
            test_trades, test_metrics_json)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            run_id,
            idx,
            params_hash(params),
            canon(params),
            error,
            int(eligible),
            rank,
            round(seconds, 3),
            m.get("sharpe_ratio"),
            m.get("sortino_ratio"),
            m.get("calmar_ratio"),
            m.get("cagr"),
            m.get("total_return"),
            m.get("annual_volatility"),
            m.get("max_drawdown"),
            m.get("win_rate"),
            m.get("profit_factor"),
            m.get("trades"),
            m.get("turnover"),
            m.get("fee_rate"),
            canon(clean(m)) if m else "{}",
            t.get("sharpe_ratio"),
            t.get("cagr"),
            t.get("total_return"),
            t.get("max_drawdown"),
            t.get("trades"),
            canon(clean(t)) if test_metrics else None,
        ),
    )
    ctx.counts["steps"] += 1


def insert_artifact(
    ctx: Ctx, run_id: str, phash: str, variant: str, kind: str, fmt: str, blob: bytes
) -> None:
    ctx.conn.execute(
        "INSERT INTO run_artifacts (run_id, params_hash, variant, artifact_type, format, blob) "
        "VALUES (?,?,?,?,?,?)",
        (run_id, phash, variant, kind, fmt, blob),
    )
    ctx.counts["artifacts"] += 1


def store_tables(
    ctx: Ctx,
    run_id: str,
    phash: str,
    variant: str,
    sim: Sim,
    positions: list[dict[str, Any]] | None = None,
) -> None:
    for kind, rows in (("equity", sim.equity), ("trades", sim.trades), ("positions", positions)):
        if rows is None:
            continue
        fmt, blob = encode_table(kind, rows, ctx.fmt)
        insert_artifact(ctx, run_id, phash, variant, kind, fmt, blob)


def result_document(
    sim: Sim,
    ds: Dataset,
    name: str,
    params: dict[str, Any],
    profile: dict[str, Any],
    risk: dict[str, Any],
    metrics: dict[str, Any],
    checked: bool,
    rng: random.Random,
) -> dict[str, Any]:
    rule_counts = {"GROSS_SCALE": rng.randint(len(sim.times) // 3, len(sim.times) // 2)}
    if profile["allow_short"]:
        rule_counts["BALANCE"] = rng.randint(50, 400)
    return clean(
        {
            "alpha": name,
            "params": params,
            "profile": profile["market_id"],
            "currency": profile["currency"],
            "period": {
                "start": iso(sim.times[0]),
                "end": iso(sim.times[-1]),
                "bars": len(sim.times),
            },
            "metrics": metrics,
            "diagnostics": {
                "checked": checked,
                "check_bars": 5 if checked else 0,
                "rule_counts": rule_counts,
                "rejection_counts": {
                    "BELOW_TOLERANCE": rng.randint(100, 900),
                    "BELOW_MIN_NOTIONAL": rng.randint(0, 12),
                },
                "bars": len(sim.times),
                "symbols": len(ds.symbols),
                "interval": ds.interval,
                "fill_at": "next_open",
                "seconds_alpha": round(rng.uniform(0.03, 0.2), 3),
                "seconds_ledger": round(rng.uniform(0.5, 4.0), 3),
            },
            "assumptions": assumptions(profile, risk, checked, 5),
            "events": sim.events,
            "equity_curve": downsample(sim.equity),
            "trades_count": metrics["trades"],
            "config": BACKTEST_CONFIG,
            "risk": risk,
            "engine_version": ENGINE_VERSION,
            "data_fingerprint": ds.fingerprint,
        }
    )


def stop_events(rng: random.Random, sim: Sim, symbols: list[str], breaker: bool) -> list[dict]:
    events = []
    for f in sim.trades:
        if f["reason"] in ("STOP_LOSS", "TRAILING_STOP", "TAKE_PROFIT") and len(events) < 12:
            events.append(
                {
                    "datetime": iso(f["datetime"]),
                    "kind": "stop",
                    "code": f["reason"],
                    "symbol": f["symbol"],
                    "details": {"price": round(f["price"], 4)},
                }
            )
    if breaker:
        k = int(len(sim.equity) * 0.8)
        row = sim.equity[k]
        events.append(
            {
                "datetime": iso(row["datetime"]),
                "kind": "breaker",
                "code": "max_portfolio_dd_pct",
                "symbol": None,
                "details": {
                    "equity": round(row["equity"], 2),
                    "drawdown": round(row["drawdown"], 4),
                },
            }
        )
    events.sort(key=lambda e: e["datetime"])
    return events


@dataclass
class BtSpec:
    key: str
    alpha: str
    params: dict[str, Any]
    ds: Dataset
    profile: str = "binance_spot"
    ann_mu: float = 0.12
    ann_sigma: float = 0.35
    fills: int = 140
    hours_back: float = 24
    risk: dict[str, Any] = field(default_factory=dict)
    checked: bool = True
    unsafe: bool = False
    note: str = ""
    mode: str = "long"
    tail: int | None = None  # keep only the last N bars (a short period)
    compare: bool = False


def build_sim(
    ctx: Ctx,
    spec: BtSpec,
    offset: int,
    times: list[datetime],
    ann_mu: float,
    ann_sigma: float,
    fills: int,
    long_short: bool,
    stops: bool,
    initial: float = 10000.0,
) -> Sim:
    rng = ctx.rng
    ds = spec.ds
    equity = simulate_equity(
        rng,
        times,
        initial,
        ann_mu,
        ann_sigma,
        ds.bars_per_year,
        "longshort" if long_short else "long",
    )
    closes = ctx.prices[ds.path]
    trades = simulate_trades(rng, times, closes, equity, fills, long_short, stops, offset)
    return Sim(times, equity, trades, initial, ds.step)


def seed_backtest(ctx: Ctx, spec: BtSpec) -> None:
    rng = ctx.rng
    ds = spec.ds
    profile = PROFILES[spec.profile]
    long_short = bool(profile["allow_short"])
    risk = {**RISK_DEFAULT, **spec.risk}
    if long_short:
        risk.update({"position_mode": "LONG_SHORT_BALANCED", "max_gross_leverage": 2.0})
    times_all = ds.times()
    offset = ds.bars - spec.tail if spec.tail else 0
    times = times_all[offset:]
    stops = bool(spec.risk)
    managed = build_sim(
        ctx, spec, offset, times, spec.ann_mu, spec.ann_sigma, spec.fills, long_short, stops
    )
    managed.events = stop_events(
        rng,
        managed,
        list(ds.symbols),
        "max_portfolio_dd_pct" in risk and risk["max_portfolio_dd_pct"] is not None,
    )
    metrics = compute_metrics(managed)
    run_id = run_id_for(spec.key)
    kind = "compare" if spec.compare else "backtest"
    cfg = {
        "alpha": spec.alpha,
        "alpha_source_sha": alpha_sha(spec.alpha),
        "params": spec.params,
        "profile": profile,
        "backtest": BACKTEST_CONFIG,
        "risk": risk,
        "data_fingerprint": ds.fingerprint,
        "engine_version": ENGINE_VERSION,
        "kind": kind,
        "benchmark": "equal_weight" if spec.compare else None,
    }
    insert_run(
        ctx,
        {
            "id": run_id,
            "kind": kind,
            "created_at": ctx.next_created_at(spec.hours_back),
            "alpha_name": spec.alpha,
            "alpha_source_sha": alpha_sha(spec.alpha),
            "profile_id": spec.profile,
            "data_path": ds.path,
            "data_fingerprint": ds.fingerprint,
            "data_start": iso(times[0]),
            "data_end": iso(times[-1]),
            "symbols": len(ds.symbols),
            "bar_interval": ds.interval,
            "engine_version": ENGINE_VERSION,
            "config_hash": sha(canon(cfg)),
            "config_json": canon(cfg),
            "objective": None,
            "combinations": 1,
            "split_at": None,
            "best_params_hash": None,
            "overfit_json": None,
            "checked": int(spec.checked),
            "unsafe_imports": int(spec.unsafe),
            "seconds": round(rng.uniform(1.5, 9.0), 3),
            "note": SMOKE_PREFIX + spec.note,
        },
    )
    insert_step(
        ctx,
        run_id,
        0,
        spec.params,
        rank=1,
        eligible=True,
        error=None,
        seconds=rng.uniform(1.5, 9.0),
        metrics=metrics,
        test_metrics=None,
    )
    phash = params_hash(spec.params)
    doc = result_document(
        managed, ds, spec.alpha, spec.params, profile, risk, metrics, spec.checked, rng
    )
    variants: list[tuple[str, Sim, dict[str, Any]]] = []
    if spec.compare:
        raw = build_sim(
            ctx,
            spec,
            offset,
            times,
            spec.ann_mu * 1.25,
            spec.ann_sigma * 1.15,
            int(spec.fills * 0.8),
            long_short,
            False,
        )
        bench = build_sim(ctx, spec, offset, times, 0.08, 0.6, 2 * len(ds.symbols), False, False)
        variants = [
            ("raw", raw, compute_metrics(raw)),
            ("managed", managed, metrics),
            ("benchmark", bench, compute_metrics(bench)),
        ]
    else:
        variants = [("main", managed, metrics)]
    for variant, sim, vm in variants:
        positions = None
        if variant in ("main", "managed"):
            positions = positions_rows(
                rng, times, ctx.prices[ds.path], sim.equity, long_short, offset
            )
        store_tables(ctx, run_id, phash, variant, sim, positions)
        vdoc = (
            doc
            if variant in ("main", "managed")
            else result_document(
                sim,
                ds,
                spec.alpha if variant == "raw" else "equal_weight",
                spec.params,
                profile,
                {**RISK_DEFAULT},
                vm,
                spec.checked,
                rng,
            )
        )
        insert_artifact(
            ctx,
            run_id,
            phash,
            variant,
            "result",
            "json",
            json.dumps(vdoc, separators=(",", ":")).encode(),
        )


@dataclass
class OptSpec:
    key: str
    alpha: str
    ds: Dataset
    grid: dict[str, list[Any]]
    constraint: str | None
    min_trades: int
    train_spread: float  # how strongly a step's latent quality drives its training return
    test_spread: float  # ... and its test return (0 = test unrelated to the training rank)
    n_ineligible: int
    split: bool = True
    error_idx: int | None = None
    hours_back: float = 200
    top_k: int = 5
    note: str = ""


def expand(grid: dict[str, list[Any]], constraint: str | None) -> list[dict[str, Any]]:
    combos: list[dict[str, Any]] = [{}]
    for name, values in grid.items():
        combos = [{**c, name: v} for c in combos for v in values]
    if constraint:
        combos = [c for c in combos if eval(constraint, {"__builtins__": {}}, c)]  # noqa: S307
    return combos


def seed_optimize(ctx: Ctx, spec: OptSpec) -> None:
    rng = ctx.rng
    ds = spec.ds
    combos = expand(spec.grid, spec.constraint)
    times = ds.times()
    cut = int(len(times) * 0.7) if spec.split else len(times)
    train_t, test_t = times[:cut], times[cut:]
    low_trades = set(rng.sample(range(len(combos)), spec.n_ineligible))
    steps = []
    for idx, params in enumerate(combos):
        if idx == spec.error_idx:
            steps.append(
                {
                    "idx": idx,
                    "params": params,
                    "error": "AlphaOutputError: alpha returned infinite values (division by zero)",
                }
            )
            continue
        q = rng.gauss(0, 1)
        fills = rng.randint(4, 18) if idx in low_trades else rng.randint(30, 260)
        mu_tr = 0.10 + spec.train_spread * q
        mu_te = 0.06 + spec.test_spread * q + 0.05 * rng.gauss(0, 1)
        sigma = rng.uniform(0.28, 0.5)
        tr = build_sim(
            ctx,
            BtSpec(spec.key, spec.alpha, params, ds),
            0,
            train_t,
            mu_tr,
            sigma,
            fills,
            False,
            False,
        )
        te = None
        if spec.split:
            te = build_sim(
                ctx,
                BtSpec(spec.key, spec.alpha, params, ds),
                cut,
                test_t,
                mu_te,
                sigma,
                max(2, int(fills * 0.4)),
                False,
                False,
            )
        tm = compute_metrics(tr)
        steps.append(
            {
                "idx": idx,
                "params": params,
                "train": tr,
                "test": te,
                "tm": tm,
                "em": compute_metrics(te) if te else None,
                "eligible": tm["trades"] >= spec.min_trades and tm["sharpe_ratio"] is not None,
                "seconds": rng.uniform(0.6, 3.5),
            }
        )
    ok = [s for s in steps if "error" not in s]
    ok.sort(key=lambda s: (not s["eligible"], -(s["tm"]["sharpe_ratio"] or -1e9), s["idx"]))
    for rank, s in enumerate(ok, start=1):
        s["rank"] = rank
    eligible = [s for s in ok if s["eligible"]]
    best = ok[0]
    overfit = None
    if spec.split:
        pairs = [
            (s["tm"]["sharpe_ratio"], s["em"]["sharpe_ratio"])
            for s in eligible
            if s["em"]["sharpe_ratio"] is not None
        ]
        corr = spearman([p[0] for p in pairs], [p[1] for p in pairs])
        best_test = best["em"]["sharpe_ratio"]
        below = sum(1 for p in pairs if p[1] < best_test)
        warn = None
        if (corr is not None and corr < 0.2) or (
            best_test is not None and best_test < 0.5 * best["tm"]["sharpe_ratio"]
        ):
            warn = (
                "Ranking does not hold out of sample; treat the best parameters as untrustworthy."
            )
        overfit = clean(
            {
                "combinations": len(combos),
                "rank_correlation": corr,
                "best_train": best["tm"]["sharpe_ratio"],
                "best_test": best_test,
                "test_percentile_of_best": below / len(pairs) if pairs else None,
                "warning": warn,
            }
        )
    run_id = run_id_for(spec.key)
    profile = BINANCE_SPOT
    cfg = {
        "alpha": spec.alpha,
        "alpha_source_sha": alpha_sha(spec.alpha),
        "grid": spec.grid,
        "constraint": spec.constraint,
        "objective": "sharpe_ratio",
        "min_trades": spec.min_trades,
        "split": {
            "test_frac": 0.3 if spec.split else None,
            "test_start": None,
            "no_split": not spec.split,
        },
        "max_combos": 5000,
        "profile": profile,
        "backtest": BACKTEST_CONFIG,
        "risk": RISK_DEFAULT,
        "data_fingerprint": ds.fingerprint,
        "engine_version": ENGINE_VERSION,
        "kind": "optimize",
    }
    insert_run(
        ctx,
        {
            "id": run_id,
            "kind": "optimize",
            "created_at": ctx.next_created_at(spec.hours_back),
            "alpha_name": spec.alpha,
            "alpha_source_sha": alpha_sha(spec.alpha),
            "profile_id": "binance_spot",
            "data_path": ds.path,
            "data_fingerprint": ds.fingerprint,
            "data_start": iso(times[0]),
            "data_end": iso(times[-1]),
            "symbols": len(ds.symbols),
            "bar_interval": ds.interval,
            "engine_version": ENGINE_VERSION,
            "config_hash": sha(canon(cfg)),
            "config_json": canon(cfg),
            "objective": "sharpe_ratio",
            "combinations": len(combos),
            "split_at": iso(test_t[0]) if spec.split else None,
            "best_params_hash": params_hash(best["params"]),
            "overfit_json": canon(overfit) if overfit else None,
            "checked": 1,
            "unsafe_imports": 0,
            "seconds": round(sum(s.get("seconds", 0.5) for s in steps), 3),
            "note": SMOKE_PREFIX + spec.note,
        },
    )
    for s in steps:
        if "error" in s:
            insert_step(
                ctx,
                run_id,
                s["idx"],
                s["params"],
                rank=None,
                eligible=False,
                error=s["error"],
                seconds=0.05,
                metrics=None,
                test_metrics=None,
            )
            continue
        insert_step(
            ctx,
            run_id,
            s["idx"],
            s["params"],
            rank=s["rank"],
            eligible=s["eligible"],
            error=None,
            seconds=s["seconds"],
            metrics=s["tm"],
            test_metrics=s["em"],
        )
    for s in ok[: spec.top_k]:
        phash = params_hash(s["params"])
        if spec.split:
            store_tables(ctx, run_id, phash, "train", s["train"])
            store_tables(ctx, run_id, phash, "test", s["test"])
        else:
            store_tables(ctx, run_id, phash, "main", s["train"])


# --------------------------------------------------------------------------------------------
# Migrations and the run list
# --------------------------------------------------------------------------------------------


def apply_migrations(conn: sqlite3.Connection, directory: Path) -> list[int]:
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA foreign_keys = ON")
    have_table = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='schema_migrations'"
    ).fetchone()
    if not have_table and conn.execute("SELECT 1 FROM sqlite_master WHERE type='table'").fetchone():
        raise SystemExit(
            "error: the database has tables but no schema_migrations table "
            "(prototype format?). Move or delete the file, then run again."
        )
    applied = (
        {r[0] for r in conn.execute("SELECT version FROM schema_migrations")}
        if have_table
        else set()
    )
    done: list[int] = []
    for path in sorted(directory.glob("[0-9][0-9][0-9][0-9]_*.sql")):
        version = int(path.name[:4])
        if version in applied:
            continue
        conn.executescript(path.read_text())
        conn.execute(
            "INSERT INTO schema_migrations (version, applied_at) VALUES (?, ?)",
            (version, iso(datetime.now(UTC))),
        )
        conn.commit()
        done.append(version)
    newest = max([*applied, *done], default=0)
    if newest > max(int(p.name[:4]) for p in directory.glob("[0-9][0-9][0-9][0-9]_*.sql")):
        raise SystemExit("error: database schema is newer than this code.")
    return done


def purge(conn: sqlite3.Connection) -> int:
    cur = conn.execute("DELETE FROM runs WHERE note LIKE ?", (SMOKE_PREFIX + "%",))
    conn.commit()
    return cur.rowcount


def seed(conn: sqlite3.Connection, fmt: str) -> dict[str, int]:
    rng = random.Random(SEED)  # noqa: S311  (deterministic test data, not cryptography)
    prices = {ds.path: make_prices(rng, ds) for ds in (HOURLY, DAILY)}
    ctx = Ctx(rng, fmt, prices, datetime(2025, 7, 1, 10, 0, tzinfo=UTC), conn)
    am = ALPHAS
    backtests = [
        BtSpec(
            "bt-momentum-default",
            "sample_momentum",
            am["sample_momentum"],
            HOURLY,
            hours_back=2,
            note="baseline defaults on the hourly sample",
        ),
        BtSpec(
            "bt-momentum-25",
            "sample_momentum",
            {**am["sample_momentum"], "lookback": 25},
            HOURLY,
            ann_mu=0.05,
            hours_back=20,
            fills=96,
            note="longer lookback",
        ),
        BtSpec(
            "bt-trend-atr",
            "trend_atr",
            am["trend_atr"],
            DAILY,
            ann_mu=0.18,
            hours_back=49,
            fills=60,
            note="trend following on the daily sample",
        ),
        BtSpec(
            "bt-cs-risk",
            "cs_momentum",
            am["cs_momentum"],
            DAILY,
            ann_mu=0.09,
            ann_sigma=0.3,
            hours_back=70,
            fills=180,
            risk={
                "stop_loss_pct": 0.06,
                "trailing_stop_pct": 0.04,
                "max_portfolio_dd_pct": 0.12,
                "stop_execution": "NEXT_BAR",
            },
            note="stops and a drawdown breaker (events present)",
        ),
        BtSpec(
            "bt-liquidity-ls",
            "liquidity_reversal",
            am["liquidity_reversal"],
            HOURLY,
            profile="binance_spot_longshort",
            mode="longshort",
            ann_mu=0.07,
            ann_sigma=0.2,
            hours_back=95,
            fills=220,
            note="long-short balanced on the research profile",
        ),
        BtSpec(
            "bt-iqr-nocheck",
            "iqr_breakout",
            am["iqr_breakout"],
            DAILY,
            ann_mu=-0.04,
            hours_back=120,
            fills=24,
            checked=False,
            note="--no-check: checked = false",
        ),
        BtSpec(
            "bt-quantile-unsafe",
            "quantile_reversion",
            am["quantile_reversion"],
            DAILY,
            ann_mu=0.03,
            hours_back=150,
            fills=6,
            unsafe=True,
            note="few trades; --unsafe-imports: unsafe_imports = true",
        ),
        BtSpec(
            "bt-momentum-short",
            "sample_momentum",
            am["sample_momentum"],
            HOURLY,
            hours_back=170,
            fills=10,
            tail=360,
            note="15-day period: ratio metrics are null (too short)",
        ),
        BtSpec(
            "cmp-momentum",
            "sample_momentum",
            am["sample_momentum"],
            HOURLY,
            hours_back=30,
            compare=True,
            note="--compare: raw, managed, benchmark",
            risk={"max_asset_weight": 0.3, "stop_loss_pct": 0.08},
        ),
        BtSpec(
            "cmp-cs-momentum",
            "cs_momentum",
            am["cs_momentum"],
            DAILY,
            hours_back=100,
            compare=True,
            ann_mu=0.1,
            fills=150,
            note="--compare on the daily sample",
            risk={"max_asset_weight": 0.25},
        ),
    ]
    for spec in backtests:
        seed_backtest(ctx, spec)
    opts = [
        OptSpec(
            "opt-trend-atr",
            "trend_atr",
            HOURLY,
            {
                "fast_span": [8, 10, 12, 15],
                "slow_span": [20, 25, 30, 40, 50],
                "atr_period": [10, 14, 20],
            },
            "fast_span < slow_span",
            20,
            0.4,
            0.0,
            8,
            hours_back=8,
            note="60 combinations; ranking does not hold out of sample",
        ),
        OptSpec(
            "opt-cs-momentum",
            "cs_momentum",
            DAILY,
            {"lookback": [10, 20, 30, 40], "ema_span": [30, 50, 100], "top_n": [3, 5]},
            None,
            10,
            0.5,
            0.5,
            3,
            hours_back=60,
            note="24 combinations; ranking carries over",
        ),
        OptSpec(
            "opt-momentum-insample",
            "sample_momentum",
            DAILY,
            {"lookback": [10, 15, 20, 25, 30], "top_pct": [0.1, 0.2, 0.3]},
            None,
            10,
            0.2,
            0.0,
            2,
            split=False,
            error_idx=4,
            hours_back=140,
            note="--no-split: in-sample only; one combination failed",
        ),
    ]
    for spec in opts:
        seed_optimize(ctx, spec)
    conn.commit()
    return ctx.counts


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument(
        "--db", default="alpha.sqlite3", help="database file (default: %(default)s)"
    )
    parser.add_argument("--migrations-dir", default=str(MIGRATIONS_DIR))
    parser.add_argument("--schema-only", action="store_true", help="only apply the migrations")
    parser.add_argument(
        "--reset", action="store_true", help="purge earlier smoke runs, then reseed"
    )
    parser.add_argument("--purge", action="store_true", help="remove smoke runs and stop")
    parser.add_argument(
        "--format",
        choices=["auto", "parquet", "json"],
        default="auto",
        help="artifact encoding (auto: parquet when polars is importable)",
    )
    args = parser.parse_args()
    fmt = args.format
    if fmt == "auto":
        try:
            import polars  # noqa: F401

            fmt = "parquet"
        except ImportError:
            fmt = "json"
    conn = sqlite3.connect(args.db)
    try:
        applied = apply_migrations(conn, Path(args.migrations_dir))
        out(f"database: {args.db}; migrations applied now: {applied or 'none (up to date)'}")
        if args.purge or args.reset:
            out(f"removed {purge(conn)} smoke run(s)")
        if args.schema_only or args.purge:
            return
        existing = conn.execute(
            "SELECT COUNT(*) FROM runs WHERE note LIKE ?", (SMOKE_PREFIX + "%",)
        ).fetchone()[0]
        if existing:
            out(f"{existing} smoke run(s) already present; use --reset to replace them")
            return
        counts = seed(conn, fmt)
        out(
            f"seeded {counts['runs']} runs, {counts['steps']} steps, "
            f"{counts['artifacts']} artifacts (artifact format: {fmt})"
        )
    finally:
        conn.close()


if __name__ == "__main__":
    main()
