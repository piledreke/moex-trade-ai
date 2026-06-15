"""
MoexTrade AI — Grafana-style Dashboard
Flask web server providing real-time portfolio monitoring.
"""

import json
import os
import sys
import threading
from datetime import datetime, timezone, timedelta

from flask import Flask, jsonify, render_template

import config
from arena_client import ArenaGoClient
from clients.telegram_news_client import TelegramNewsClient
from clients.tech_advisor_client import TechAdvisorClient
from market_data import MarketDataProvider
from portfolio_state import (
    build_portfolio_state,
    is_short_position,
    position_market_value,
    position_side_label,
)
from risk.trade_budget import TradeBudget
from storage.ledger import Ledger

app = Flask(__name__, template_folder="templates", static_folder="static")

MSK = timezone(timedelta(hours=3))
# Dashboard must not block the UI on trader-scale HTTP timeouts (Arena 15s×3, tech 45s).
DASHBOARD_HTTP_TIMEOUT_SEC = float(os.environ.get("DASHBOARD_HTTP_TIMEOUT_SEC", "5"))
arena = ArenaGoClient()
market = MarketDataProvider()
ledger = Ledger()
news_client = TelegramNewsClient(config.TELEGRAM_NEWS_BASE_URL)
tech_client = TechAdvisorClient(config.TECH_ADVISOR_BASE_URL)


def _cached_service_health(service: str) -> dict:
    try:
        with ledger._connect() as conn:
            row = conn.execute(
                """
                SELECT ok, payload_json FROM service_health
                WHERE service = ? ORDER BY id DESC LIMIT 1
                """,
                (service,),
            ).fetchone()
        if row:
            payload = _parse_json_field(row["payload_json"])
            if not isinstance(payload, dict):
                payload = {}
            payload.setdefault("status", "ok" if row["ok"] else "error")
            return payload
    except Exception:
        pass
    return {"status": "unknown"}


def _refresh_service_health_async() -> None:
    """Non-blocking refresh of service health for next dashboard poll."""

    def _run() -> None:
        t = DASHBOARD_HTTP_TIMEOUT_SEC
        try:
            tg = news_client.health(timeout=t)
            ledger.save_service_health(
                "telegram_news", tg.get("status") == "ok", tg
            )
        except Exception:
            pass
        try:
            tech = tech_client.health(timeout=t)
            ledger.save_service_health(
                "tech_advisor", tech.get("status") not in ("error",), tech
            )
        except Exception:
            pass

    threading.Thread(target=_run, daemon=True).start()


def _load_json(path, default=None):
    if default is None:
        default = {}
    if not os.path.exists(path):
        return default
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


@app.route("/")
def index():
    return render_template("dashboard.html")


@app.route("/api/portfolio")
def api_portfolio():
    return jsonify(_portfolio_payload(live_prices=True))


def _fetch_live_prices(positions: dict) -> dict[str, float]:
    prices: dict[str, float] = {}
    for secid, pos in positions.items():
        if int(pos.get("quantity", 0) or 0) <= 0:
            continue
        try:
            pd = market.get_current_price(secid)
            if pd and pd.get("LAST") is not None:
                prices[secid] = float(pd["LAST"])
        except Exception:
            pass
        if secid not in prices:
            prices[secid] = float(pos.get("avg_price", 0) or 0)
    return prices


def _day_start_equity_fallback(data: dict, equity: float) -> float:
    stored = ledger.get_bot_state("day_start_equity")
    if stored:
        try:
            return float(stored)
        except (TypeError, ValueError):
            pass
    today = datetime.now(MSK).date().isoformat()
    for s in data.get("snapshots", []):
        ts = str(s.get("timestamp", ""))
        if ts.startswith(today):
            try:
                return float(s.get("total_value", equity))
            except (TypeError, ValueError):
                continue
    return equity


def _resolve_baselines(equity: float, data: dict | None = None) -> dict:
    initial = float(config.INITIAL_CAPITAL)
    day_start = _day_start_equity_fallback(data or {}, equity)
    return_vs_day = equity - day_start
    return_vs_initial = equity - initial
    return {
        "baseline_day": round(day_start, 2),
        "baseline_initial": round(initial, 2),
        "return_vs_day": round(return_vs_day, 2),
        "return_vs_day_pct": round((return_vs_day / day_start) * 100, 2) if day_start else 0.0,
        "return_vs_initial": round(return_vs_initial, 2),
        "return_vs_initial_pct": round((return_vs_initial / initial) * 100, 2) if initial else 0.0,
        # Legacy aliases for older clients
        "initial_capital": round(initial, 2),
        "total_return": round(return_vs_initial, 2),
        "total_return_pct": round((return_vs_initial / initial) * 100, 2) if initial else 0.0,
    }


def _position_dashboard_row(secid: str, pos: dict, price: float) -> dict:
    qty = int(pos.get("quantity", 0) or 0)
    avg = float(pos.get("avg_price", 0) or 0)
    mv = position_market_value(pos, price)
    if is_short_position(pos) and avg > 0:
        pnl = (avg - price) * qty
        pnl_pct = (avg - price) / avg * 100
    elif avg > 0:
        pnl = (price - avg) * qty
        pnl_pct = (price / avg - 1) * 100
    else:
        pnl = pnl_pct = 0.0
    return {
        "secid": secid,
        "quantity": qty,
        "side": position_side_label(pos).upper(),
        "direction": pos.get("direction", "B"),
        "avg_price": round(avg, 2),
        "current_price": round(price, 2),
        "value": round(mv, 2),
        "pnl": round(pnl, 2),
        "pnl_pct": round(pnl_pct, 2),
    }


def _portfolio_payload(*, live_prices: bool = True) -> dict:
    data = _load_json(config.PORTFOLIO_FILE, {})
    positions = data.get("positions", {})
    cash = float(data.get("cash_balance", 0) or 0)
    prices = _fetch_live_prices(positions) if live_prices else {
        secid: float(pos.get("avg_price", 0) or 0)
        for secid, pos in positions.items()
        if int(pos.get("quantity", 0) or 0) > 0
    }

    state = build_portfolio_state(positions, cash, prices)
    equity = float(state["equity_rub"])
    baselines = _resolve_baselines(equity, data)

    pos_list = []
    unrealized_pnl = 0.0
    for secid, pos in positions.items():
        if int(pos.get("quantity", 0) or 0) <= 0:
            continue
        price = float(prices.get(secid, pos.get("avg_price", 0) or 0))
        row = _position_dashboard_row(secid, pos, price)
        unrealized_pnl += row["pnl"]
        pos_list.append(row)

    gross_exposure = float(state.get("long_value_rub", 0) or 0) + float(
        state.get("short_exposure_rub", 0) or 0
    )
    deployed_pct = (gross_exposure / equity * 100) if equity else 0.0
    cash_pct = (cash / equity * 100) if equity else 0.0

    for p in pos_list:
        p["weight_pct"] = round(
            (abs(p["value"]) / equity * 100) if equity else 0.0, 2
        )

    pos_list.sort(key=lambda x: abs(x["value"]), reverse=True)

    return {
        "cash": round(cash, 2),
        "positions_value": round(float(state.get("positions_value_rub", 0) or 0), 2),
        "long_exposure_rub": round(float(state.get("long_value_rub", 0) or 0), 2),
        "short_exposure_rub": round(float(state.get("short_exposure_rub", 0) or 0), 2),
        "equity_rub": round(equity, 2),
        "total_value": round(equity, 2),
        "unrealized_pnl": round(unrealized_pnl, 2),
        "deployed_pct": round(deployed_pct, 1),
        "cash_pct": round(cash_pct, 1),
        "positions": pos_list,
        "updated_at": datetime.now(MSK).strftime("%H:%M:%S"),
        **baselines,
    }


@app.route("/api/snapshots")
def api_snapshots():
    data = _load_json(config.PORTFOLIO_FILE, {})
    snapshots = data.get("snapshots", [])
    equity_now = _portfolio_payload(live_prices=False).get("equity_rub", 0)
    day_start = _day_start_equity_fallback(data, float(equity_now))
    result = []
    for s in snapshots[-200:]:
        result.append({
            "timestamp": s.get("timestamp", ""),
            "total_value": s.get("total_value", 0),
            "cash": s.get("cash", 0),
            "initial_capital": config.INITIAL_CAPITAL,
            "day_start_equity": day_start,
        })
    return jsonify(result)


@app.route("/api/trades")
def api_trades():
    trades = _load_json(config.TRADES_LOG_FILE, [])
    # Return last 50 trades, newest first
    return jsonify(list(reversed(trades[-50:])))


@app.route("/api/prices")
def api_prices():
    prices = market.get_all_prices()
    result = {}
    for secid, data in prices.items():
        result[secid] = {
            "last": data.get("LAST"),
            "open": data.get("OPEN"),
            "high": data.get("HIGH"),
            "low": data.get("LOW"),
            "change": data.get("CHANGE"),
            "change_pct": data.get("LASTTOPREVPRICE"),
            "volume": data.get("VOLTODAY"),
        }
    return jsonify(result)


@app.route("/api/bots")
def api_bots():
    bots = arena.get_bots()
    return jsonify(bots)


@app.route("/api/decisions")
def api_decisions():
    return jsonify(ledger.recent_decisions(30))


@app.route("/api/decisions/rejected")
def api_decisions_rejected():
    return jsonify(ledger.recent_rejected(30))


@app.route("/api/trade-budget")
def api_trade_budget():
    today_trades = len(arena.get_trades())
    budget = TradeBudget(today_trades, ledger)
    return jsonify(budget.summary())


@app.route("/api/service-health")
def api_service_health():
    return jsonify({
        "telegram_news": news_client.health(),
        "tech_advisor": tech_client.health(),
    })


@app.route("/api/news-signals")
def api_news_signals():
    signals = news_client.get_all_signals(hours=config.NEWS_LOOKBACK_HOURS)
    return jsonify(list(signals.values()) if isinstance(signals, dict) else signals)


@app.route("/api/tech-recommendations")
def api_tech_recommendations():
    recs = tech_client.get_recommendations()
    return jsonify(list(recs.values()) if isinstance(recs, dict) else recs)


@app.route("/api/scan-results")
def api_scan_results():
    return jsonify(ledger.recent_scan_results(40))


@app.route("/api/cooldown")
def api_cooldown():
    from risk.cooldown import CooldownManager

    cm = CooldownManager(ledger)
    state = {}
    for t in config.TICKERS:
        state[t] = {
            "buy": cm.allow_buy(t).allowed,
            "sell": cm.allow_sell(t).allowed,
            "trades_today": ledger.count_ticker_trades_today(t),
        }
    return jsonify(state)


AGENT_LABELS = {
    "orchestrator": ("", "Оркестратор", "#5b8def"),
    "telegram_news": ("", "Telegram News", "#34d399"),
    "tech_advisor": ("", "Tech Advisor", "#a78bfa"),
    "ticker_analyst": ("", "Ticker Analyst", "#38bdf8"),
    "portfolio_manager": ("", "Portfolio Manager", "#f472b6"),
    "universe_scanner": ("", "Universe Scan", "#22d3ee"),
    "position_reviewer": ("", "Position Review", "#fbbf24"),
    "risk_governor": ("", "Risk Governor", "#f87171"),
    "llm_ranker": ("", "LLM Ranker", "#e879f9"),
    "execution": ("", "Execution", "#fb923c"),
}


def _is_trading_session() -> bool:
    from schedule.market_schedule import is_agent_trading_allowed

    return is_agent_trading_allowed()


def _trade_budget_summary() -> dict:
    arena_trades = 0
    try:
        arena_trades = len(arena.get_trades())
    except Exception:
        pass
    return TradeBudget(arena_trades, ledger).summary()


@app.route("/api/overview")
def api_overview():
    portfolio = _portfolio_payload(live_prices=True)
    budget = _trade_budget_summary()
    _refresh_service_health_async()
    tg = _cached_service_health("telegram_news")
    tech = _cached_service_health("tech_advisor")
    market_ctx: dict = {}
    recent = ledger.recent_decisions(8)
    rejected = ledger.recent_rejected(5)

    latest_cycle = None
    try:
        with ledger._connect() as conn:
            row = conn.execute(
                """
                SELECT cycle_id, ts, final_decisions_json
                FROM agent_cycles ORDER BY id DESC LIMIT 1
                """
            ).fetchone()
            if row:
                final = _parse_json_field(row["final_decisions_json"])
                decisions_count = len(final) if isinstance(final, list) else 0
                latest_cycle = {
                    "cycle_id": row["cycle_id"],
                    "ts": row["ts"],
                    "decisions_count": decisions_count,
                }
    except Exception:
        pass

    alert_metrics = {"active_alerts": 0, "pending_wake_events": 0, "last_replan_at": None}
    try:
        from alerting.store import AlertStore
        from alerting.wake_event_bus import WakeEventBus

        astore = AlertStore()
        alert_metrics["active_alerts"] = astore.count_active_alerts()
        alert_metrics["last_replan_at"] = astore.get_last_replan_ts()
        alert_metrics["pending_wake_events"] = WakeEventBus().count_pending()
    except Exception:
        pass

    payload = {
            "portfolio": portfolio,
            "session": {
                "open": _is_trading_session(),
                "start": config.TRADE_SESSION_START,
                "end": config.TRADE_SESSION_END,
            },
            "mode": {
                "bot_name": config.BOT_NAME,
                "dry_run": config.DRY_RUN,
                "kill_switch": config.KILL_SWITCH,
                "agentic": getattr(config, "ENABLE_AGENTIC_DECISIONS", False),
                "event_driven": getattr(config, "ENABLE_EVENT_DRIVEN_TRADING", False),
                "cycle_minutes": config.CYCLE_INTERVAL_MINUTES,
            },
            "trade_budget": budget,
            "services": {
                "telegram_news": {
                    "ok": tg.get("status") == "ok",
                    "posts": tg.get("posts_count", 0),
                    "signals": tg.get("signals_count", 0),
                },
                "tech_advisor": {
                    "ok": tech.get("status") == "ok",
                    "universe": tech.get("universe_size", 0),
                    "db_size_bytes": tech.get("db_size_bytes"),
                    "last_ingestion_age_sec": tech.get("last_ingestion_age_sec"),
                },
            },
            "market_context": market_ctx,
            "recent_decisions": recent,
            "recent_rejected": rejected,
            "latest_agent_cycle": latest_cycle,
            "alerting": alert_metrics,
            "updated_at": datetime.now(MSK).isoformat(),
        }
    return jsonify(payload)


@app.route("/api/commission_metrics")
def api_commission_metrics():
    from storage.commission_tracker import CommissionTracker

    portfolio = _portfolio_payload(live_prices=True)
    equity = float(portfolio.get("equity_rub") or config.INITIAL_CAPITAL)
    tracker = CommissionTracker(ledger)
    snap = tracker.commission_snapshot(equity)
    today_start = datetime.now(MSK).replace(
        hour=0, minute=0, second=0, microsecond=0
    ).isoformat()
    per_ticker: dict[str, float] = {}
    with tracker._connect() as conn:
        rows = conn.execute(
            """
            SELECT ticker, SUM(commission_rub) FROM commission_ledger
            WHERE ts >= ? GROUP BY ticker ORDER BY 2 DESC
            """,
            (today_start,),
        ).fetchall()
        for r in rows:
            per_ticker[r[0]] = round(float(r[1]), 2)

    orders = ledger.recent_orders(200)
    today_orders = [o for o in orders if (o.get("ts") or "") >= today_start]
    gross_sum = sum(float(o.get("gross_pnl_rub") or 0) for o in today_orders)
    net_sum = sum(float(o.get("net_pnl_rub") or 0) for o in today_orders)
    comm_sum = sum(float(o.get("commission_paid_rub") or 0) for o in today_orders)
    wins_net = sum(1 for o in today_orders if float(o.get("net_pnl_rub") or 0) > 0)
    losers = [o for o in today_orders if float(o.get("gross_pnl_rub") or 0) > 0 and float(o.get("net_pnl_rub") or 0) < 0]

    return jsonify(
        {
            **snap,
            "per_ticker_commission_rub": per_ticker,
            "gross_pnl_today_rub": round(gross_sum, 2),
            "net_pnl_today_rub": round(net_sum, 2),
            "commissions_today_rub": round(comm_sum or snap.get("daily_commission_paid_rub", 0), 2),
            "win_rate_net": wins_net / max(1, len(today_orders)),
            "commission_losers_count": len(losers),
            "trades_today": len(today_orders),
            "arena_commission_pct": config.ARENA_COMMISSION_PCT,
            "round_trip_pct": config.ARENA_ROUND_TRIP_COST_PCT * 100,
            "min_profitable_move_pct": config.ARENA_MIN_PROFITABLE_MOVE_PCT * 100,
        }
    )


@app.route("/api/aggressive_metrics")
def api_aggressive_metrics():
    portfolio = _portfolio_payload(live_prices=True)
    orders = ledger.recent_orders(500)
    now = datetime.now(MSK)
    hour_ago = (now - timedelta(hours=1)).isoformat()
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    trades_hour = [o for o in orders if (o.get("ts") or "") >= hour_ago]
    trades_today = [
        o for o in orders if (o.get("ts") or "") >= today_start.isoformat()
    ]
    wins = sum(1 for o in trades_today if float(o.get("net_pnl_rub", o.get("pnl_rub", 0)) or 0) > 0)
    losses = sum(1 for o in trades_today if float(o.get("net_pnl_rub", o.get("pnl_rub", 0)) or 0) < 0)
    long_exp = float(portfolio.get("long_exposure_rub", 0) or 0)
    short_exp = float(portfolio.get("short_exposure_rub", 0) or 0)
    equity = float(portfolio.get("equity_rub") or config.INITIAL_CAPITAL)
    day_eq = portfolio.get("baseline_day") or ledger.get_bot_state("day_start_equity")
    dd_pct = 0.0
    if day_eq and float(day_eq) > 0:
        dd_pct = (equity - float(day_eq)) / float(day_eq) * 100.0
    llm_hour = llm_day = 0
    try:
        from storage.agent_tables import AgentTables

        tables = AgentTables()
        llm_hour = tables.count_llm_calls_since(hour_ago)
        llm_day = tables.count_llm_calls_since(today_start.isoformat())
    except Exception:
        pass
    return jsonify(
        {
            "aggressive_mode": config.ENABLE_AGGRESSIVE_INTRADAY,
            "trades_per_hour": len(trades_hour),
            "trades_today": len(trades_today),
            "win_rate": wins / max(1, wins + losses),
            "loss_rate": losses / max(1, wins + losses),
            "long_exposure_rub": long_exp,
            "short_exposure_rub": short_exp,
            "drawdown_today_pct": round(dd_pct, 3),
            "kill_switch": config.KILL_SWITCH or ledger.get_bot_state("auto_kill_switch") == "1",
            "bot_cooldown_until": ledger.get_bot_state("bot_cooldown_until"),
            "recent_rejected": ledger.recent_rejected(20),
            "llm_calls_hour": llm_hour,
            "llm_calls_day": llm_day,
            "llm_budget_hour": config.LLM_CALL_BUDGET_PER_HOUR,
            "llm_budget_day": config.LLM_CALL_BUDGET_HARD_LIMIT_PER_DAY,
            "updated_at": now.isoformat(),
        }
    )


def _parse_json_field(raw: str | None):
    if not raw:
        return {}
    try:
        val = json.loads(raw)
        return val if isinstance(val, (dict, list)) else {}
    except Exception:
        return {}


def _build_dialogue_from_legacy(ledger: Ledger) -> list[dict]:
    """Synthesize events from scan_results + decisions when agent_events empty."""
    events: list[dict] = []
    cycle_id = datetime.now(MSK).strftime("%Y-%m-%d %H:%M:%S") + " (legacy)"

    for row in ledger.recent_scan_results(60):
        ticker = row.get("ticker", "")
        if row.get("buy_considered"):
            msg = (
                f"Shortlist {ticker}: score={row.get('composite_score', 0):.1f}"
            )
            level = "info"
        else:
            reason = row.get("rejection_reason") or "skip"
            msg = f"Пропуск {ticker}: {reason}"
            level = "warning" if reason else "info"
        events.append(
            {
                "ts": row.get("ts", ""),
                "cycle_id": cycle_id,
                "agent": "universe_scanner",
                "ticker": ticker,
                "event_type": "scan",
                "level": level,
                "message": msg,
                "payload": _parse_json_field(row.get("news_signal_json")),
            }
        )

    for d in ledger.recent_decisions(25):
        tech = _parse_json_field(d.get("tech_payload_json"))
        news = _parse_json_field(d.get("news_payload_json"))
        status = d.get("status", "")
        events.append(
            {
                "ts": d.get("ts", ""),
                "cycle_id": cycle_id,
                "agent": "orchestrator",
                "ticker": d.get("ticker", ""),
                "event_type": "decision",
                "level": "warning" if status in ("rejected", "failed") else "info",
                "message": (
                    f"{d.get('action')} {d.get('ticker')} — {status}: "
                    f"{d.get('final_reason') or d.get('llm_reasoning') or ''}"
                ),
                "payload": {"tech": tech, "news": news},
            }
        )
    return events


@app.route("/api/agent-dialogue")
def api_agent_dialogue():
    cycles = ledger.recent_agent_cycles(20)
    if cycles:
        current = cycles[0]
        events = ledger.agent_events_for_cycle(current)
        all_cycles = [
            {
                "cycle_id": cid,
                "events": ledger.agent_events_for_cycle(cid),
            }
            for cid in cycles[:8]
        ]
    else:
        events = _build_dialogue_from_legacy(ledger)
        current = events[0]["cycle_id"] if events else ""
        all_cycles = [{"cycle_id": current, "events": events}] if events else []

    enriched = []
    for ev in events:
        agent = ev.get("agent", "unknown")
        icon, label, color = AGENT_LABELS.get(agent, ("💬", agent, "#9ca3af"))
        enriched.append(
            {
                **ev,
                "icon": icon,
                "label": label,
                "color": color,
                "payload": _parse_json_field(ev.get("payload_json")),
            }
        )

    for cycle in all_cycles:
        for ev in cycle["events"]:
            agent = ev.get("agent", "unknown")
            icon, label, color = AGENT_LABELS.get(agent, ("💬", agent, "#9ca3af"))
            ev["icon"] = icon
            ev["label"] = label
            ev["color"] = color
            ev["payload"] = _parse_json_field(ev.get("payload_json"))

    return jsonify(
        {
            "current_cycle_id": current,
            "events": enriched,
            "cycles": all_cycles,
            "llm_prompts": ledger.recent_llm_prompts(5),
        }
    )


@app.route("/api/alerts/active")
def api_alerts_active():
    try:
        from alerting.store import AlertStore

        alerts = AlertStore().get_active_alerts()
        return jsonify([a.model_dump(mode="json") for a in alerts])
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/wake_events/recent")
def api_wake_events_recent():
    try:
        from alerting.wake_event_bus import WakeEventBus

        events = WakeEventBus().recent_events(limit=30)
        return jsonify([e.model_dump(mode="json") for e in events])
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/log")
def api_log():
    if not os.path.exists(config.LOG_FILE):
        return jsonify([])
    try:
        with open(config.LOG_FILE, "r", encoding="utf-8") as f:
            lines = f.readlines()
        return jsonify(lines[-80:])
    except Exception:
        return jsonify([])


def run_dashboard(port=None):
    if port is None:
        port = int(os.environ.get("DASHBOARD_PORT", os.environ.get("FLASK_RUN_PORT", "8050")))
    print(f"\n  Dashboard: http://0.0.0.0:{port}\n")
    app.run(host="0.0.0.0", port=port, debug=False, use_reloader=False)


if __name__ == "__main__":
    run_dashboard()
