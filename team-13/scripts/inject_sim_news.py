#!/usr/bin/env python3
"""Inject simulated bullish Telegram signals into BraveShaman news DB.

Usage (from host, bind-mounted data):
  python3 scripts/inject_sim_news.py
  python3 scripts/inject_sim_news.py --db /app/data/news_parser.sqlite3

Inside Docker:
  docker exec moex-trade-stack python3 /app/trader/scripts/inject_sim_news.py
"""

from __future__ import annotations

import argparse
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path

# (ticker, excerpt)
SIM_SIGNALS = [
    (
        "ROSN",
        "[SIM] Сильный лонг по Роснефти: пробой с объёмом, цель +4%, стоп -1.5%.",
    ),
    (
        "SBER",
        "[SIM] Сбер — позитивный сетап, LONG intraday, высокая уверенность.",
    ),
    (
        "VTBR",
        "[SIM] ВТБ: импульс вверх, рекомендация LONG от тестового канала.",
    ),
    (
        "LKOH",
        "[SIM] Лукойл — накопление, вход в LONG по пробою.",
    ),
]

SUMMARY = (
    "[SIMULATION] Тестовый bullish-пост для проверки оркестратора. "
    "Не является реальной рекомендацией."
)


def main() -> None:
    parser = argparse.ArgumentParser(description="Inject simulated LONG news signals")
    parser.add_argument(
        "--db",
        default=str(Path(__file__).resolve().parents[1] / "data" / "news_parser.sqlite3"),
        help="Path to news_parser.sqlite3",
    )
    parser.add_argument("--blogger-id", type=int, default=1)
    args = parser.parse_args()

    db_path = Path(args.db)
    if not db_path.is_file():
        raise SystemExit(f"DB not found: {db_path}")

    ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+00:00")
    base_msg_id = 9_900_000_000 + int(time.time()) % 1_000_000

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        for i, (ticker, excerpt) in enumerate(SIM_SIGNALS):
            message_id = base_msg_id + i
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO posts (
                    blogger_id, message_id, timestamp,
                    raw_text, final_llm_summary, is_financial,
                    sentiment_score, importance_score,
                    processing_status
                ) VALUES (?, ?, ?, ?, ?, 1, 0.75, 0.85, 'ok')
                """,
                (
                    args.blogger_id,
                    message_id,
                    ts,
                    excerpt,
                    SUMMARY,
                ),
            )
            if cur.rowcount == 0:
                row = conn.execute(
                    "SELECT id FROM posts WHERE blogger_id=? AND message_id=?",
                    (args.blogger_id, message_id),
                ).fetchone()
                post_id = int(row["id"]) if row else None
            else:
                post_id = int(cur.lastrowid)

            if post_id is None:
                print(f"skip {ticker}: no post_id")
                continue

            ticker_row = conn.execute(
                "SELECT id FROM tickers WHERE symbol=?", (ticker,)
            ).fetchone()
            if ticker_row:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO post_tickers(post_id, ticker_id, confidence, mention_source)
                    VALUES (?, ?, 0.95, 'composite')
                    """,
                    (post_id, ticker_row["id"]),
                )

            conn.execute(
                """
                INSERT OR REPLACE INTO post_signals (
                    post_id, ticker, action, entry_low, entry_high,
                    target_price, stop_loss, timeframe, confidence,
                    manipulation_risk, post_type, excerpt
                ) VALUES (?, ?, 'LONG', NULL, NULL, NULL, NULL, 'intraday', 0.88, 0.05, 'trade_idea', ?)
                """,
                (post_id, ticker, excerpt),
            )
            print(f"injected LONG {ticker} post_id={post_id} message_id={message_id}")

        conn.commit()
    finally:
        conn.close()

    print(f"\nDone. Verify: curl 'http://127.0.0.1:8090/signals/recent?hours=3'")


if __name__ == "__main__":
    main()
