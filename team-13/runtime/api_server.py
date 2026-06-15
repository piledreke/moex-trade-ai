"""
Unified health/status API (port 9000 by default).
Aggregates Telegram news, tech advisor, and trader ledger state.
"""

from __future__ import annotations

import json
import os
import subprocess
from datetime import datetime, timezone, timedelta

from flask import Flask, jsonify

import config
from clients.telegram_news_client import TelegramNewsClient
from clients.tech_advisor_client import TechAdvisorClient
from risk.trade_budget import TradeBudget
from storage.ledger import Ledger

MSK = timezone(timedelta(hours=3))
app = Flask(__name__)

news_client = TelegramNewsClient(config.TELEGRAM_NEWS_BASE_URL)
tech_client = TechAdvisorClient(config.TECH_ADVISOR_BASE_URL)
ledger = Ledger()


def _worker_pids() -> dict:
    """Best-effort: detect worker processes by command line."""
    out = {}
    try:
        result = subprocess.run(
            ["ps", "aux"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        for line in result.stdout.splitlines():
            for name in (
                "news_worker",
                "moex_http",
                "moex_ingest",
                "trader_worker",
                "app.main",
                "main.py",
                "dashboard.py",
                "api_server",
            ):
                if name in line and "grep" not in line:
                    out.setdefault(name, []).append(line.strip()[:120])
    except Exception:
        pass
    return out


@app.route("/health")
def health():
    tg = news_client.health()
    tech = tech_client.health()
    tg_ok = "error" not in tg and tg.get("status") != "error"
    tech_ok = "error" not in tech and tech.get("status") != "error"
    ok = tg_ok and tech_ok
    return jsonify(
        {
            "status": "ok" if ok else "degraded",
            "timestamp": datetime.now(MSK).isoformat(),
            "telegram_news": tg,
            "tech_advisor": tech,
            "dry_run": config.DRY_RUN,
            "kill_switch": config.KILL_SWITCH,
        }
    ), (200 if ok else 503)


@app.route("/status")
def status():
    budget = TradeBudget(ledger.count_trades_today(), ledger)
    return jsonify(
        {
            "timestamp": datetime.now(MSK).isoformat(),
            "trade_budget": budget.summary(),
            "recent_decisions": ledger.recent_decisions(10),
            "rejected": ledger.recent_rejected(5),
            "workers": _worker_pids(),
            "config": {
                "bot_name": config.BOT_NAME,
                "dry_run": config.DRY_RUN,
                "max_trades_per_cycle": config.MAX_TRADES_PER_CYCLE,
            },
        }
    )


@app.route("/news/recent")
def news_recent():
    hours = int(os.environ.get("NEWS_LOOKBACK_HOURS", config.NEWS_LOOKBACK_HOURS))
    return jsonify(news_client.get_all_signals(hours=hours))


@app.route("/tech/recommendations")
def tech_recommendations():
    return jsonify(tech_client.get_recommendations())


@app.route("/decisions/recent")
def decisions_recent():
    return jsonify(ledger.recent_decisions(30))


@app.route("/portfolio/latest")
def portfolio_latest():
    path = config.PORTFOLIO_FILE
    if not os.path.exists(path):
        return jsonify({})
    with open(path, encoding="utf-8") as f:
        return jsonify(json.load(f))


def main():
    port = int(os.environ.get("API_HTTP_PORT", "9000"))
    print(f"API server: http://0.0.0.0:{port}")
    app.run(host="0.0.0.0", port=port, debug=False, use_reloader=False)


if __name__ == "__main__":
    main()
