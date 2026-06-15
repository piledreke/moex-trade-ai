"""
MoexTrade AI — Risk Manager
Validates orders against risk management rules.
No stop-loss/take-profit orders (ArenaGo limitation) — only advisory thresholds.
"""

from portfolio_state import is_long_position, is_short_position

import config
from logger_setup import log


class RiskManager:
    """
    Validates trading decisions against configurable risk parameters.
    
    Note: ArenaGo does NOT support stop-loss or take-profit orders.
    All risk checks are advisory — the bot uses price thresholds 
    to RECOMMEND selling, but cannot place conditional orders.
    """

    def __init__(self):
        self.max_position_ratio = config.MAX_POSITION_RATIO
        self.min_cash_reserve = config.MIN_CASH_RESERVE_RATIO
        self.max_open_positions = config.MAX_OPEN_POSITIONS
        self.max_loss_threshold = config.MAX_LOSS_THRESHOLD
        self.profit_target = config.PROFIT_TARGET_THRESHOLD
        self.max_daily_trades = config.MAX_DAILY_TRADES

    def check_position_alerts(
        self,
        positions: dict,
        current_prices: dict,
    ) -> list[dict]:
        """
        Check positions against loss/profit thresholds.
        Returns list of advisory alerts (NOT automatic orders).
        
        Since ArenaGo has no stop-loss/take-profit, these are recommendations
        that the trading agent should consider.
        """
        alerts = []

        for secid, pos in positions.items():
            qty = pos.get("quantity", 0)
            avg_price = pos.get("avg_price", 0)
            if qty <= 0 or avg_price <= 0:
                continue
            if not is_long_position(pos) and not is_short_position(pos):
                continue

            current_price = current_prices.get(secid)
            if current_price is None:
                continue

            if is_short_position(pos):
                pnl_pct = (
                    (avg_price - current_price) / avg_price
                    if avg_price > 0 and current_price > 0
                    else 0
                )
                action = "RECOMMEND_COVER"
            else:
                pnl_pct = (current_price / avg_price) - 1
                action = "RECOMMEND_SELL"

            if pnl_pct <= -self.max_loss_threshold:
                alerts.append({
                    "secid": secid,
                    "type": "LOSS_ALERT",
                    "action": action,
                    "pnl_pct": round(pnl_pct * 100, 2),
                    "message": (
                        f"{secid}: loss {pnl_pct*100:.1f}% exceeds threshold "
                        f"-{self.max_loss_threshold*100:.0f}%. Consider {'covering' if is_short_position(pos) else 'selling'}."
                    ),
                })
                log.warning(
                    f"⚠️ LOSS ALERT {secid}: {pnl_pct*100:.1f}% "
                    f"(threshold: -{self.max_loss_threshold*100:.0f}%)"
                )

            elif pnl_pct >= self.profit_target:
                alerts.append({
                    "secid": secid,
                    "type": "PROFIT_ALERT",
                    "action": action,
                    "pnl_pct": round(pnl_pct * 100, 2),
                    "message": (
                        f"{secid}: profit {pnl_pct*100:.1f}% reached target "
                        f"+{self.profit_target*100:.0f}%. Consider taking profit."
                    ),
                })
                log.info(
                    f"💰 PROFIT ALERT {secid}: +{pnl_pct*100:.1f}% "
                    f"(target: +{self.profit_target*100:.0f}%)"
                )

        return alerts

    def calculate_position_size(
        self,
        cash_balance: float,
        price: float,
        portfolio_value: float,
    ) -> int:
        """
        Calculate recommended position size respecting risk limits.
        Returns max number of shares to buy.
        """
        if price <= 0:
            return 0

        # Don't exceed max position ratio
        max_value = portfolio_value * self.max_position_ratio
        # Don't breach cash reserve
        available_cash = cash_balance - (portfolio_value * self.min_cash_reserve)

        target_value = min(max_value, available_cash)
        if target_value <= 0:
            return 0

        return int(target_value / price)
