"""Vectorized and Event-Driven Backtesting Engine."""

from __future__ import annotations
import math
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Callable, Any, Union
from pathlib import Path
import polars as pl

from vector_trading.core.dataframe import DataFrame
from vector_trading.core.series import Series
from vector_trading.core.profile import MarketProfile, VN_STOCK_HSX
from vector_trading.core.reconciler import PortfolioReconciler
from vector_trading.core.types import ShareLot, OrderSide


@dataclass
class BacktestResult:
    equity: DataFrame
    trades: DataFrame
    metrics: Dict[str, float]
    profile: MarketProfile

    def summary(self) -> str:
        """Formatted terminal summary string."""
        m = self.metrics
        lines = [
            "==================================================================",
            f" Backtest Results: {self.profile.market_id}",
            "==================================================================",
            f" Total Return:      {m.get('total_return', 0.0) * 100:>10.2f} %",
            f" CAGR:              {m.get('cagr', 0.0) * 100:>10.2f} %",
            f" Annualized Sharpe: {m.get('sharpe_ratio', 0.0):>10.2f}",
            f" Annual Sortino:    {m.get('sortino_ratio', 0.0):>10.2f}",
            f" Max Drawdown:      {m.get('max_drawdown', 0.0) * 100:>10.2f} %",
            f" Calmar Ratio:      {m.get('calmar_ratio', 0.0):>10.2f}",
            f" Win Rate:          {m.get('win_rate', 0.0) * 100:>10.2f} %",
            f" Profit Factor:     {m.get('profit_factor', 0.0):>10.2f}",
            f" Total Trades:      {int(m.get('trades', 0)):>10d}",
            f" Annual Turnover:   {m.get('turnover', 0.0):>10.2f} x",
            f" Total Fees Paid:   {m.get('total_fees', 0.0):>10.2f}",
            f" Total Tax Paid:    {m.get('total_tax', 0.0):>10.2f}",
            "==================================================================",
        ]
        return "\n".join(lines)

    def to_parquet(self, output_dir: Union[str, Path]):
        """Save results as parquet."""
        p = Path(output_dir)
        p.mkdir(parents=True, exist_ok=True)
        self.equity.to_parquet(p / "equity.parquet")
        self.trades.to_parquet(p / "trades.parquet")


class BacktestEngine:
    """Simulates trading strategy performance with microsecond execution and zero look-ahead bias."""

    def __init__(
        self,
        profile: Optional[MarketProfile] = None,
        initial_cash: float = 1_000_000_000.0,
        slippage_bps: float = 5.0,
    ):
        self.profile = profile or VN_STOCK_HSX
        self.initial_cash = initial_cash
        self.slippage_bps = slippage_bps
        self.reconciler = PortfolioReconciler(self.profile)

    def run(
        self,
        df: DataFrame,
        alpha_fn: Callable[..., Series],
        params: Optional[Dict[str, Any]] = None,
    ) -> BacktestResult:
        """Execute backtest simulation."""
        params = params or {}

        # Ensure df is sorted by [datetime, symbol]
        pdf = df.to_polars()
        if "symbol" not in pdf.columns:
            pdf = pdf.with_columns(pl.lit("DEFAULT").alias("symbol"))

        pdf = pdf.sort(["datetime", "symbol"])
        wrapped_df = DataFrame(pdf)

        # 1. Compute alpha signals
        signals = alpha_fn(wrapped_df, **params)
        pdf = pdf.with_columns(signals.to_polars().alias("signal"))

        # 2. Extract timestamps
        timestamps = pdf["datetime"].unique().sort().to_list()
        if len(timestamps) < 2:
            raise ValueError("Insufficient data points for backtesting (requires at least 2 bars).")

        # Portfolio state
        cash = self.initial_cash
        holdings: Dict[str, int] = {}
        settled_lots: List[ShareLot] = []
        equity_records = []
        trade_records = []

        total_fees = 0.0
        total_tax = 0.0
        gross_profit = 0.0
        gross_loss = 0.0
        winning_trades = 0
        total_trades = 0
        total_volume_traded = 0.0

        # Group data by datetime for fast indexed iteration
        by_time = pdf.partition_by("datetime", as_dict=True)

        pending_target_weights: Dict[str, float] = {}

        for i, t in enumerate(timestamps):
            t_df = by_time.get((t,))
            if t_df is None:
                continue

            current_prices = dict(zip(t_df["symbol"].to_list(), t_df["close"].to_list()))
            open_prices = dict(zip(t_df["symbol"].to_list(), t_df["open"].to_list()))

            # Step A: Fill pending orders from previous bar at today's OPEN
            if pending_target_weights:
                orders = self.reconciler.reconcile(
                    current_holdings=holdings,
                    current_prices=open_prices,
                    target_weights=pending_target_weights,
                    cash=cash,
                    timestamp=t,
                    settled_lots=settled_lots,
                )

                for ord in orders:
                    fill_px = ord.price or open_prices.get(ord.symbol, 0.0)
                    if fill_px <= 0:
                        continue

                    # Apply slippage
                    slippage_mult = self.slippage_bps / 10000.0
                    if ord.side == OrderSide.BUY:
                        actual_px = fill_px * (1.0 + slippage_mult)
                        fee_rate = self.profile.taker_fee_bps / 10000.0
                        lot_size = max(1, self.profile.board_lot)

                        # Size quantity to available cash
                        buy_qty = ord.qty
                        if not self.profile.allow_short and cash < buy_qty * actual_px * (
                            1.0 + fee_rate
                        ):
                            max_possible = int((cash * 0.999) / (actual_px * (1.0 + fee_rate)))
                            buy_qty = (max_possible // lot_size) * lot_size

                        if buy_qty > 0:
                            fee = buy_qty * actual_px * fee_rate
                            tax = 0.0
                            cost = buy_qty * actual_px + fee
                            cash -= cost
                            holdings[ord.symbol] = holdings.get(ord.symbol, 0) + buy_qty
                            total_fees += fee
                            total_volume_traded += buy_qty * actual_px

                            # Add to settlement ledger
                            settle_delay = timedelta(days=self.profile.settlement_days)
                            settled_lots.append(
                                ShareLot(
                                    symbol=ord.symbol,
                                    quantity=buy_qty,
                                    purchase_time=t,
                                    settled_time=t + settle_delay,
                                    cost_basis=actual_px,
                                )
                            )

                            trade_records.append(
                                {
                                    "datetime": t,
                                    "symbol": ord.symbol,
                                    "side": "BUY",
                                    "qty": buy_qty,
                                    "price": actual_px,
                                    "fee": fee,
                                    "tax": tax,
                                    "pnl": 0.0,
                                }
                            )
                            total_trades += 1

                    elif ord.side == OrderSide.SELL:
                        actual_px = fill_px * (1.0 - slippage_mult)
                        fee = ord.qty * actual_px * (self.profile.taker_fee_bps / 10000.0)
                        tax = ord.qty * actual_px * (self.profile.tax_on_sell_bps / 10000.0)
                        revenue = ord.qty * actual_px - fee - tax

                        cash += revenue
                        holdings[ord.symbol] = holdings.get(ord.symbol, 0) - ord.qty
                        total_fees += fee
                        total_tax += tax
                        total_volume_traded += ord.qty * actual_px

                        # Deduct from settled lots (FIFO) and calculate trade P&L
                        trade_pnl = 0.0
                        rem_qty = ord.qty
                        for lot in settled_lots:
                            if lot.symbol == ord.symbol and lot.quantity > 0:
                                match_qty = min(rem_qty, lot.quantity)
                                lot.quantity -= match_qty
                                rem_qty -= match_qty
                                lot_pnl = (actual_px - lot.cost_basis) * match_qty - (fee + tax)
                                trade_pnl += lot_pnl
                                if rem_qty <= 0:
                                    break

                        if trade_pnl > 0:
                            winning_trades += 1
                            gross_profit += trade_pnl
                        else:
                            gross_loss += abs(trade_pnl)

                        trade_records.append(
                            {
                                "datetime": t,
                                "symbol": ord.symbol,
                                "side": "SELL",
                                "qty": ord.qty,
                                "price": actual_px,
                                "fee": fee,
                                "tax": tax,
                                "pnl": trade_pnl,
                            }
                        )
                        total_trades += 1

                # Clean up empty lots
                settled_lots = [lot for lot in settled_lots if lot.quantity > 0]
                pending_target_weights = {}

            # Step B: Mark to Market at today's CLOSE
            holdings_val = sum(
                holdings.get(s, 0) * current_prices.get(s, 0.0) for s in current_prices
            )
            current_nav = cash + holdings_val

            equity_records.append(
                {
                    "datetime": t,
                    "cash": cash,
                    "holdings_val": holdings_val,
                    "total_equity": current_nav,
                }
            )

            # Step C: Compute new target weights from bar t signals (to execute at Open t+1)
            new_targets = dict(zip(t_df["symbol"].to_list(), t_df["signal"].to_list()))
            # Filter non-null
            pending_target_weights = {
                s: float(w) for s, w in new_targets.items() if w is not None and not math.isnan(w)
            }

        # 3. Calculate Performance Metrics
        eq_df = pl.DataFrame(equity_records)
        nav_series = eq_df["total_equity"]

        # Drawdowns
        cummax = nav_series.cum_max()
        dd = (cummax - nav_series) / cummax
        eq_df = eq_df.with_columns(dd.alias("drawdown_pct"))
        max_dd = float(dd.max() or 0.0)

        # Returns
        ret = nav_series.pct_change().drop_nulls()
        n_days = max(1, len(timestamps))
        total_return = (nav_series[-1] - self.initial_cash) / self.initial_cash
        cagr = (
            (float(nav_series[-1]) / self.initial_cash) ** (252.0 / n_days) - 1.0
            if nav_series[-1] > 0
            else -1.0
        )

        ret_mean = float(ret.mean() or 0.0)
        ret_std = float(ret.std() or 0.0)
        sharpe = (ret_mean / ret_std * math.sqrt(252.0)) if ret_std > 0 else 0.0

        downside_ret = ret.filter(ret < 0.0)
        downside_std = float(downside_ret.std() or 0.0)
        sortino = (ret_mean / downside_std * math.sqrt(252.0)) if downside_std > 0 else 0.0

        calmar = (cagr / max_dd) if max_dd > 0 else 0.0
        win_rate = (winning_trades / total_trades) if total_trades > 0 else 0.0
        profit_factor = (
            (gross_profit / (gross_loss + 1e-12))
            if gross_loss > 0
            else (gross_profit if gross_profit > 0 else 1.0)
        )

        avg_nav = float(nav_series.mean() or self.initial_cash)
        turnover = (
            (total_volume_traded / (2.0 * avg_nav)) * (252.0 / n_days) if avg_nav > 0 else 0.0
        )

        metrics = {
            "total_return": total_return,
            "cagr": cagr,
            "sharpe_ratio": sharpe,
            "sortino_ratio": sortino,
            "max_drawdown": max_dd,
            "calmar_ratio": calmar,
            "win_rate": win_rate,
            "profit_factor": profit_factor,
            "trades": float(total_trades),
            "turnover": turnover,
            "total_fees": total_fees,
            "total_tax": total_tax,
            "initial_cash": self.initial_cash,
            "final_equity": float(nav_series[-1]),
        }

        trades_df = (
            pl.DataFrame(trade_records)
            if trade_records
            else pl.DataFrame(
                {
                    "datetime": [],
                    "symbol": [],
                    "side": [],
                    "qty": [],
                    "price": [],
                    "fee": [],
                    "tax": [],
                    "pnl": [],
                }
            )
        )

        return BacktestResult(
            equity=DataFrame(eq_df),
            trades=DataFrame(trades_df),
            metrics=metrics,
            profile=self.profile,
        )
