"""Structured agent dialogue log for dashboard observability."""

from __future__ import annotations

from datetime import datetime, timezone, timedelta

from storage.ledger import Ledger

MSK = timezone(timedelta(hours=3))


class AgentTrace:
    """Append-only trace of inter-agent reasoning for one trading cycle."""

    def __init__(self, ledger: Ledger, cycle_id: str | None = None):
        self.ledger = ledger
        self.cycle_id = cycle_id or datetime.now(MSK).strftime("%Y-%m-%d %H:%M:%S")

    def say(
        self,
        agent: str,
        message: str,
        *,
        ticker: str = "",
        event_type: str = "info",
        payload: dict | None = None,
        level: str = "info",
    ) -> None:
        self.ledger.save_agent_event(
            cycle_id=self.cycle_id,
            agent=agent,
            message=message,
            ticker=ticker.upper() if ticker else "",
            event_type=event_type,
            level=level,
            payload=payload or {},
        )

    def news_summary(self, signals: dict[str, dict]) -> None:
        if not signals:
            self.say(
                "telegram_news",
                "Нет свежих сигналов по universe за lookback-период.",
                event_type="signals",
            )
            return
        parts = []
        for t, s in sorted(
            signals.items(), key=lambda x: -float(x[1].get("confidence", 0))
        )[:8]:
            parts.append(
                f"{t}: {s.get('signal')} conf={s.get('confidence', 0):.2f} "
                f"sent={s.get('weighted_sentiment', 0):.2f}"
            )
        self.say(
            "telegram_news",
            f"Агрегировал {len(signals)} тикеров. Топ: " + "; ".join(parts),
            event_type="signals",
            payload={"count": len(signals), "top": list(signals.keys())[:10]},
        )

    def tech_summary(self, recs: dict[str, dict]) -> None:
        if not recs:
            self.say(
                "tech_advisor",
                "GET /recommendations пуст — BUY_CHECK может быть медленнее.",
                event_type="recommendations",
                level="warning",
            )
            return
        buys = [
            t
            for t, r in recs.items()
            if (r.get("recommended_action") or r.get("action") or "").upper() == "BUY"
        ]
        self.say(
            "tech_advisor",
            f"Кэш рекомендаций: {len(recs)} тикеров, из них BUY={len(buys)}.",
            event_type="recommendations",
            payload={"buy_tickers": buys[:10]},
        )

    def buy_check_result(self, ticker: str, tech: dict, news: dict) -> None:
        action = tech.get("recommended_action", "?")
        allow = tech.get("allow_action", False)
        score = tech.get("technical_score", 0)
        reasons = tech.get("reasons", [])[:3]
        self.say(
            "tech_advisor",
            f"BUY_CHECK {ticker} → {action}, allow={allow}, score={score}. "
            + ("; ".join(str(r) for r in reasons) if reasons else ""),
            ticker=ticker,
            event_type="buy_check",
            level="info" if allow and action == "BUY" else "warning",
            payload={"tech": _slim_tech(tech), "news_signal": news.get("signal")},
        )

    def exit_check_result(self, ticker: str, tech: dict) -> None:
        action = tech.get("recommended_action", "HOLD_POSITION")
        allow = tech.get("allow_action", False)
        self.say(
            "tech_advisor",
            f"EXIT_CHECK {ticker} → {action}, allow={allow}, "
            f"urgency={tech.get('exit_urgency', 'NONE')}.",
            ticker=ticker,
            event_type="exit_check",
            level="warning" if action in ("EXIT_POSITION", "TRIM_POSITION") else "info",
            payload={"tech": _slim_tech(tech)},
        )

    def risk_block(self, ticker: str, action: str, reason: str) -> None:
        self.say(
            "risk_governor",
            f"Отклонил {action} {ticker}: {reason}",
            ticker=ticker,
            event_type="reject",
            level="warning",
        )

    def llm_exchange(
        self,
        prompt: str,
        response: str | None,
        *,
        prompt_id: str = "trader.rank",
        prompt_version: str = "1",
        validation_status: str = "ok",
    ) -> None:
        self.ledger.save_llm_prompt("rank", prompt, response or "")
        self.say(
            "llm_ranker",
            f"Запросил ранжирование ({prompt_id} v{prompt_version}, status={validation_status}).",
            event_type="llm_request",
            payload={
                "prompt_id": prompt_id,
                "prompt_version": prompt_version,
                "validation_status": validation_status,
            },
        )
        if response:
            preview = response[:400] + ("…" if len(response) > 400 else "")
            self.say(
                "llm_ranker",
                f"Ответ LLM: {preview}",
                event_type="llm_response",
                payload={"raw_preview": preview},
            )
        else:
            self.say(
                "llm_ranker",
                "LLM недоступен — deterministic ranking.",
                event_type="llm_fallback",
                level="warning",
            )


def _slim_tech(tech: dict) -> dict:
    keys = (
        "recommended_action",
        "allow_action",
        "technical_score",
        "confidence",
        "recommended_cash_rub",
        "recommended_sell_quantity",
        "exit_urgency",
        "risk_flags",
        "reasons",
        "error",
        "source",
    )
    return {k: tech[k] for k in keys if k in tech}
