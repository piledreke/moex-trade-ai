"""
MoexTrade AI — Portfolio Tracker
Tracks portfolio state, calculates P&L, persists data to JSON.
"""

import json
import os
from datetime import datetime
from typing import Optional

import config
from logger_setup import log
from portfolio_state import (
    is_long_position,
    is_short_position,
    position_market_value,
    positions_from_arena_bot as positions_from_arena,
)


class PortfolioTracker:
    """Tracks portfolio state and trade history."""

    def __init__(self):
        os.makedirs(config.DATA_DIR, exist_ok=True)
        self.positions = {}      # {secid: {quantity, avg_price, bot}}
        self.cash_balance = None
        self.trades_history = []
        self.portfolio_snapshots = []
        self._load()

    def _load(self):
        """Load portfolio state from disk."""
        if os.path.exists(config.PORTFOLIO_FILE):
            try:
                with open(config.PORTFOLIO_FILE, "r", encoding="utf-8") as f:
                    data = json.load(f)
                self.positions = data.get("positions", {})
                self.cash_balance = data.get("cash_balance")
                self.portfolio_snapshots = data.get("snapshots", [])
                log.info(f"Loaded portfolio: {len(self.positions)} positions")
            except Exception as e:
                log.error(f"Failed to load portfolio: {e}")

        if os.path.exists(config.TRADES_LOG_FILE):
            try:
                with open(config.TRADES_LOG_FILE, "r", encoding="utf-8") as f:
                    self.trades_history = json.load(f)
                log.info(f"Loaded {len(self.trades_history)} trade records")
            except Exception as e:
                log.error(f"Failed to load trades log: {e}")

    def save(self):
        """Persist portfolio state to disk."""
        try:
            with open(config.PORTFOLIO_FILE, "w", encoding="utf-8") as f:
                json.dump(
                    {
                        "positions": self.positions,
                        "cash_balance": self.cash_balance,
                        "snapshots": self.portfolio_snapshots[-100:],  # Keep last 100
                        "updated_at": datetime.now().isoformat(),
                    },
                    f,
                    ensure_ascii=False,
                    indent=2,
                )
        except Exception as e:
            log.error(f"Failed to save portfolio: {e}")

        try:
            with open(config.TRADES_LOG_FILE, "w", encoding="utf-8") as f:
                json.dump(self.trades_history, f, ensure_ascii=False, indent=2)
        except Exception as e:
            log.error(f"Failed to save trades log: {e}")

    def sync_from_arena(self, arena_positions: list, cash: Optional[float]):
        """
        Sync portfolio state from ArenaGo API data.
        arena_positions: list from ArenaGoClient.get_positions()
        cash: cash balance from ArenaGoClient.get_cash_balance()
        """
        self.positions = positions_from_arena(arena_positions)

        if cash is not None:
            self.cash_balance = cash

        log.debug(
            f"Portfolio synced: {len(self.positions)} positions, "
            f"cash={self.cash_balance}"
        )
        self.save()

    def record_trade(self, trade_result: dict, direction: str, secid: str, quantity: int, reasoning: str = ""):
        """Record a trade in the history."""
        record = {
            "timestamp": datetime.now().isoformat(),
            "direction": direction,
            "secid": secid,
            "quantity": quantity,
            "price": trade_result.get("price"),
            "order_value": trade_result.get("order_value"),
            "remaining_cash": trade_result.get("remaining_cash"),
            "success": trade_result.get("success", False),
            "error": trade_result.get("error"),
            "reasoning": reasoning,
        }
        self.trades_history.append(record)
        self.save()

    def take_snapshot(self, prices: dict):
        """
        Take a portfolio value snapshot.
        prices: {secid: current_price}
        """
        total_value = self.cash_balance or 0

        position_values = {}
        for secid, pos in self.positions.items():
            price = prices.get(secid)
            if price and pos.get("quantity", 0) > 0:
                signed_value = position_market_value(pos, float(price))
                total_value += signed_value
                avg = float(pos.get("avg_price", 0) or 0)
                qty = int(pos.get("quantity", 0))
                if is_short_position(pos) and avg > 0:
                    pnl = (avg - price) * qty
                    pnl_pct = (avg - price) / avg * 100
                elif avg > 0:
                    pnl = (price - avg) * qty
                    pnl_pct = (price / avg - 1) * 100
                else:
                    pnl = pnl_pct = 0
                position_values[secid] = {
                    "quantity": qty,
                    "avg_price": avg,
                    "direction": pos.get("direction", "B"),
                    "side": "short" if is_short_position(pos) else "long",
                    "current_price": price,
                    "value": round(signed_value, 2),
                    "pnl": round(pnl, 2),
                    "pnl_pct": round(pnl_pct, 2),
                }

        snapshot = {
            "timestamp": datetime.now().isoformat(),
            "total_value": round(total_value, 2),
            "cash": self.cash_balance,
            "positions": position_values,
        }
        self.portfolio_snapshots.append(snapshot)
        self.save()

        return snapshot

    def get_position_pnl(self, secid: str, current_price: float) -> dict:
        """Calculate P&L for a specific position."""
        pos = self.positions.get(secid)
        if not pos or pos["quantity"] == 0:
            return {"secid": secid, "has_position": False}

        avg = float(pos.get("avg_price", 0) or 0)
        qty = int(pos.get("quantity", 0))
        if is_short_position(pos) and avg > 0:
            pnl = (avg - current_price) * qty
            pnl_pct = (avg - current_price) / avg * 100
        elif avg > 0:
            pnl = (current_price - avg) * qty
            pnl_pct = (current_price / avg - 1) * 100
        else:
            pnl = pnl_pct = 0

        return {
            "secid": secid,
            "has_position": True,
            "quantity": qty,
            "avg_price": avg,
            "direction": pos.get("direction", "B"),
            "side": "short" if is_short_position(pos) else "long",
            "current_price": current_price,
            "pnl": round(pnl, 2),
            "pnl_pct": round(pnl_pct, 2),
            "value": round(position_market_value(pos, current_price), 2),
        }

    def get_portfolio_summary(self, prices: dict) -> dict:
        """Get a full portfolio summary."""
        total_positions_value = 0
        positions_detail = {}

        for secid, pos in self.positions.items():
            price = prices.get(secid)
            if price and pos["quantity"] > 0:
                info = self.get_position_pnl(secid, price)
                positions_detail[secid] = info
                total_positions_value += float(info.get("value", 0) or 0)

        total_value = (self.cash_balance or 0) + total_positions_value
        total_return = total_value - config.INITIAL_CAPITAL
        total_return_pct = (total_return / config.INITIAL_CAPITAL) * 100

        return {
            "total_value": round(total_value, 2),
            "cash": self.cash_balance,
            "positions_value": round(total_positions_value, 2),
            "total_return": round(total_return, 2),
            "total_return_pct": round(total_return_pct, 2),
            "num_positions": len(positions_detail),
            "positions": positions_detail,
            "total_trades": len(self.trades_history),
        }
