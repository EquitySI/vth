"""Portfolio reconciler enforcing settlement rules, board lots, and shorting constraints."""

from datetime import datetime, timedelta
from typing import Dict, List, Optional
from vector_trading.core.types import Order, OrderSide, OrderType, ShareLot
from vector_trading.core.profile import MarketProfile


class PortfolioReconciler:
    """Calculates executable target orders from signal weights respecting market constraints."""

    def __init__(self, profile: MarketProfile):
        self.profile = profile

    def reconcile(
        self,
        current_holdings: Dict[str, int],
        current_prices: Dict[str, float],
        target_weights: Dict[str, float],
        cash: float,
        timestamp: datetime,
        settled_lots: Optional[List[ShareLot]] = None,
    ) -> List[Order]:
        """Generate Delta-Q executable orders."""
        settled_lots = settled_lots or []

        # 1. Calculate Total NAV
        holdings_val = sum(
            current_holdings.get(s, 0) * current_prices[s]
            for s in current_prices
            if s in current_holdings
        )
        nav = max(1.0, cash + holdings_val)

        # 2. Filter and scale weights based on position_mode and leverage
        max_leverage = 1.0 / max(0.01, self.profile.initial_margin_pct)
        norm_weights = dict(target_weights)
        mode = getattr(self.profile, "position_mode", "long_short").lower()

        if mode == "long_only":
            norm_weights = {s: max(0.0, w) for s, w in norm_weights.items()}
        elif mode == "short_only":
            norm_weights = {s: min(0.0, w) for s, w in norm_weights.items()}
        elif mode == "long_short_balanced":
            pos_weights = {s: w for s, w in norm_weights.items() if w > 0}
            neg_weights = {s: w for s, w in norm_weights.items() if w < 0}
            sum_pos = sum(pos_weights.values())
            sum_neg = sum(abs(w) for w in neg_weights.values())
            gross_w = sum(abs(w) for w in norm_weights.values())
            target_gross = min(gross_w, max_leverage) if gross_w > 0 else 1.0
            target_leg = target_gross / 2.0
            balanced = {}
            if sum_pos > 0:
                for s, w in pos_weights.items():
                    balanced[s] = (w / sum_pos) * target_leg
            if sum_neg > 0:
                for s, w in neg_weights.items():
                    balanced[s] = -(abs(w) / sum_neg) * target_leg
            norm_weights = balanced

        # Check gross weight against max leverage
        gross_w = sum(abs(w) for w in norm_weights.values())
        if gross_w > max_leverage and gross_w > 0:
            scale_factor = max_leverage / gross_w
            norm_weights = {s: w * scale_factor for s, w in norm_weights.items()}

        # 3. Calculate Available (Settled) Shares per Symbol
        settled_qty: Dict[str, int] = {}
        if self.profile.settlement_days > 0:
            for lot in settled_lots:
                if lot.settled_time <= timestamp:
                    settled_qty[lot.symbol] = settled_qty.get(lot.symbol, 0) + lot.quantity
        else:
            # T+0: All current holdings are available to sell
            settled_qty = {s: max(0, q) for s, q in current_holdings.items()}

        sell_orders: List[Order] = []
        buy_orders: List[Order] = []
        lot_size = max(1, self.profile.board_lot)

        # All symbols currently held + targets
        all_symbols = set(current_holdings.keys()) | set(norm_weights.keys())

        for symbol in all_symbols:
            px = current_prices.get(symbol)
            if not px or px <= 0:
                continue

            target_w = norm_weights.get(symbol, 0.0)

            # Target Notional & Shares
            target_notional = nav * target_w
            desired_shares = int(target_notional / px)

            # Enforce Short Selling & Position Mode
            if not self.profile.allow_short or mode == "long_only":
                desired_shares = max(0, desired_shares)
            elif mode == "short_only":
                desired_shares = min(0, desired_shares)

            # Enforce Board Lot
            desired_shares = (desired_shares // lot_size) * lot_size

            curr_qty = current_holdings.get(symbol, 0)
            delta_q = desired_shares - curr_qty

            if delta_q == 0:
                continue

            if delta_q < 0:
                # SELL order
                sell_qty = abs(delta_q)
                if self.profile.settlement_days > 0 and not self.profile.allow_short:
                    avail = settled_qty.get(symbol, 0)
                    sell_qty = min(sell_qty, avail)
                    sell_qty = (sell_qty // lot_size) * lot_size

                if sell_qty > 0:
                    sell_orders.append(
                        Order(
                            client_id=f"rec_sell_{symbol}_{int(timestamp.timestamp())}",
                            symbol=symbol,
                            side=OrderSide.SELL,
                            qty=sell_qty,
                            order_type=OrderType.MARKET,
                            price=px,
                            created_at=timestamp,
                        )
                    )
            else:
                # BUY order
                buy_orders.append(
                    Order(
                        client_id=f"rec_buy_{symbol}_{int(timestamp.timestamp())}",
                        symbol=symbol,
                        side=OrderSide.BUY,
                        qty=delta_q,
                        order_type=OrderType.MARKET,
                        price=px,
                        created_at=timestamp,
                    )
                )

        # Return sells first (to free cash), then buys
        return sell_orders + buy_orders
