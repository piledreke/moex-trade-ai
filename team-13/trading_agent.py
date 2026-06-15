"""
MoexTrade AI — Trading Agent
Main decision-making agent using DeepSeek LLM via Polza AI.
Receives technical analysis + news signals, outputs structured trade decisions.
"""

import json
import re
from datetime import datetime
from typing import Optional

import requests

import config
from logger_setup import log


class TradingAgent:
    """
    LLM-powered trading agent.
    
    Takes market data, technical indicators, news signals, and portfolio state
    as input, then produces structured trading decisions (BUY/SELL/HOLD).
    """

    SYSTEM_PROMPT = """Ты — профессиональный алгоритмический трейдер, управляющий портфелем акций на Московской бирже.

ЖЁСТКИЕ ПРАВИЛА (НАРУШЕНИЕ НЕДОПУСТИМО):
1. ПРОДАВАЙ ТОЛЬКО акции, которые ЕСТЬ в портфеле. Количество продажи НЕ МОЖЕТ превышать количество в портфеле.
2. ПОКУПАЙ ТОЛЬКО тикеры из списка РАЗРЕШЁННЫХ ТИКЕРОВ. Другие тикеры ЗАПРЕЩЕНЫ.
3. Сделки исполняются ТОЛЬКО по текущей рыночной цене. НЕТ стоп-лоссов, тейк-профитов или лимитных заявок.
4. Маржинальная торговля ОТСУТСТВУЕТ — можно продать только то, что есть в портфеле.
5. НЕ торгуй слишком часто (комиссии снижают доход).
6. При убытке > порогового значения — рекомендуй продажу для защиты капитала.
7. При хорошей прибыли — рассмотри фиксацию.
8. Диверсифицируй: не вкладывай более 20% в одну бумагу.
9. Всегда оставляй минимум 10% портфеля в кэше.

ФОРМАТ ОТВЕТА — ТОЛЬКО JSON, без markdown-разметки, без ```json блоков:
{
  "decisions": [
    {
      "action": "BUY" | "SELL" | "HOLD",
      "secid": "ТИКЕР",
      "quantity": число_акций,
      "confidence": 0.0-1.0,
      "reasoning": "краткое обоснование (макс 100 символов)"
    }
  ],
  "market_outlook": "краткий обзор рынка (макс 150 символов)",
  "risk_assessment": "оценка рисков (макс 150 символов)"
}

ВАЖНО:
- Поле reasoning должно быть КОРОТКИМ (не более 100 символов).
- Поля market_outlook и risk_assessment — не более 150 символов каждое.
- Если нет хороших возможностей — верни пустой массив decisions.
- Не придумывай данных. Принимай решения ТОЛЬКО на основе предоставленных данных.
- Если тикера НЕТ в портфеле — ты НЕ можешь его продавать."""

    def __init__(self):
        self._last_decisions = []

    def _call_llm(self, prompt: str) -> Optional[str]:
        """Call the trading LLM via Polza AI."""
        messages = [
            {"role": "system", "content": self.SYSTEM_PROMPT},
            {"role": "user", "content": prompt},
        ]

        try:
            resp = requests.post(
                f"{config.POLZA_BASE_URL}/chat/completions",
                headers={
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {config.POLZA_API_KEY}",
                },
                json={
                    "model": config.TRADING_MODEL,
                    "messages": messages,
                    "temperature": config.TRADING_MODEL_TEMPERATURE,
                    "max_tokens": config.TRADING_MODEL_MAX_TOKENS,
                },
                timeout=config.POLZA_TIMEOUT_SEC,
            )
            resp.raise_for_status()
            data = resp.json()
            content = data["choices"][0]["message"]["content"]
            return content
        except Exception as e:
            log.error(f"Trading LLM call failed: {e}")
            return None

    def make_decisions(
        self,
        portfolio_summary: str,
        technical_signals: dict,  # {secid: signal_dict}
        news_signals: list[dict],
        risk_alerts: list[dict],
        current_prices: dict,
        positions: dict = None,  # {secid: {quantity, avg_price, ...}}
        trade_history: list[dict] = None,
        history_text: str = "",
    ) -> list[dict]:
        """
        Generate trading decisions based on all available data.
        
        Returns list of decision dicts:
        [{"action": str, "secid": str, "quantity": int, "confidence": float, "reasoning": str}]
        """
        # Build the prompt
        prompt = self._build_prompt(
            portfolio_summary, technical_signals, news_signals,
            risk_alerts, current_prices, positions, trade_history,
            history_text,
        )

        log.info("🤖 Requesting trading decisions from LLM...")
        response = self._call_llm(prompt)

        if not response:
            log.error("No response from trading LLM")
            return []

        # Parse the response
        decisions = self._parse_response(response)

        # Post-validation: filter out sells for positions we don't hold
        if positions:
            decisions = self._validate_against_positions(decisions, positions)

        self._last_decisions = decisions

        for d in decisions:
            if d["action"] != "HOLD":
                log.info(
                    f"🤖 Decision: {d['action']} {d['secid']} x{d['quantity']} "
                    f"(confidence={d['confidence']:.2f}) — {d['reasoning'][:80]}"
                )

        return decisions

    def _validate_against_positions(
        self, decisions: list[dict], positions: dict
    ) -> list[dict]:
        """Filter out invalid SELL decisions for stocks not in portfolio."""
        valid = []
        for d in decisions:
            if d["action"] == "SELL":
                pos = positions.get(d["secid"], {})
                held_qty = pos.get("quantity", 0)
                if held_qty <= 0:
                    log.warning(
                        f"⛔ Blocked SELL {d['secid']} x{d['quantity']} — "
                        f"no position held. LLM hallucinated this trade."
                    )
                    continue
                if d["quantity"] > held_qty:
                    log.warning(
                        f"⚠️ Capping SELL {d['secid']} from {d['quantity']} "
                        f"to {held_qty} (max held)"
                    )
                    d["quantity"] = held_qty
            # Check ticker is in allowed list
            if d["secid"] not in config.TICKERS:
                log.warning(
                    f"⛔ Blocked {d['action']} {d['secid']} — "
                    f"ticker not in allowed list"
                )
                continue
            valid.append(d)
        return valid

    def _build_prompt(
        self,
        portfolio_summary: str,
        technical_signals: dict,
        news_signals: list[dict],
        risk_alerts: list[dict],
        current_prices: dict,
        positions: dict = None,
        trade_history: list[dict] = None,
        history_text: str = "",
    ) -> str:
        """Build a comprehensive prompt for the trading LLM."""
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S MSK")

        # Allowed tickers
        allowed_tickers = ", ".join(config.TICKERS)

        # Positions section (explicit, so LLM knows exactly what we hold)
        positions_lines = []
        if positions:
            for secid, pos in positions.items():
                qty = pos.get("quantity", 0)
                avg = pos.get("avg_price", 0)
                if qty > 0:
                    curr = current_prices.get(secid, 0)
                    pnl_pct = ((curr / avg) - 1) * 100 if avg > 0 and curr > 0 else 0
                    positions_lines.append(
                        f"  {secid}: {qty} шт. (средняя: {avg:.2f}, текущая: {curr:.2f}, P&L: {pnl_pct:+.1f}%)"
                    )
        if not positions_lines:
            positions_lines.append("  (нет открытых позиций)")
        positions_section = "\n".join(positions_lines)

        # Technical analysis section
        ta_lines = []
        for secid, sig in technical_signals.items():
            if "error" in sig:
                ta_lines.append(f"\n{secid}: insufficient data")
                continue

            ta_lines.append(f"\n{secid} (price: {sig.get('current_price', 'N/A')}):")
            ta_lines.append(f"  Overall signal: {sig['signal']} (score: {sig['score']})")
            if sig.get('rsi'):
                ta_lines.append(f"  RSI(14): {sig['rsi']:.1f}")
            if sig.get('macd') is not None and sig.get('macd_signal') is not None:
                ta_lines.append(
                    f"  MACD: {sig['macd']:.2f}, Signal: {sig['macd_signal']:.2f}, "
                    f"Hist: {sig.get('macd_histogram', 'N/A')}"
                )
            if sig.get('sma_20'):
                ta_lines.append(f"  SMA20: {sig['sma_20']:.2f}")
            if sig.get('sma_50'):
                ta_lines.append(f"  SMA50: {sig['sma_50']:.2f}")
            if sig.get('bb_upper') and sig.get('bb_lower'):
                ta_lines.append(
                    f"  BB: [{sig['bb_lower']:.2f} — {sig['bb_middle']:.2f} — {sig['bb_upper']:.2f}]"
                )
            if sig.get('atr'):
                ta_lines.append(f"  ATR(14): {sig['atr']:.2f}")
            ta_lines.append(f"  Volume ratio: {sig.get('volume_ratio', 'N/A')}x avg")
            for s in sig.get("signals_text", []):
                ta_lines.append(f"  • {s}")
        ta_section = "\n".join(ta_lines)

        # News section
        news_lines = []
        if news_signals:
            for ns in news_signals[:5]:  # Top 5 by importance
                if ns.get("importance", 0) >= 3:
                    tickers = ", ".join(ns.get("affected_tickers", [])) or "general"
                    news_lines.append(
                        f"  [{ns['sentiment'].upper()}] (importance: {ns['importance']}/10) "
                        f"Tickers: {tickers} — {ns.get('brief', ns.get('news_title', ''))}"
                    )
        news_section = "\n".join(news_lines) if news_lines else "  No significant news"

        # Risk alerts section
        alert_lines = []
        for alert in risk_alerts:
            alert_lines.append(f"  ⚠️ {alert['message']}")
        alerts_section = "\n".join(alert_lines) if alert_lines else "  No active alerts"

        # Current prices summary
        prices_lines = []
        for secid, price in current_prices.items():
            prices_lines.append(f"  {secid}: {price:.2f} ₽")
        prices_section = "\n".join(prices_lines)

        # Trade history section
        history_section = ""
        if history_text:
            history_section = f"\n=== ИСТОРИЯ СДЕЛОК И ДИНАМИКА ПОРТФЕЛЯ ===\n{history_text}\n"

        prompt = f"""Время: {now}

=== РАЗРЕШЁННЫЕ ТИКЕРЫ ===
{allowed_tickers}
(Торговать можно ТОЛЬКО этими тикерами!)

=== ПОРТФЕЛЬ ===
{portfolio_summary}

=== ТЕКУЩИЕ ПОЗИЦИИ (точное количество) ===
{positions_section}
(ПРОДАВАТЬ можно ТОЛЬКО тикеры из этого списка и НЕ БОЛЕЕ указанного количества!)

=== ТЕКУЩИЕ ЦЕНЫ ===
{prices_section}

=== ТЕХНИЧЕСКИЙ АНАЛИЗ ===
{ta_section}

=== НОВОСТИ ===
{news_section}

=== АЛЕРТЫ РИСК-МЕНЕДЖМЕНТА ===
{alerts_section}
{history_section}
=== ПАРАМЕТРЫ РИСКА ===
- Макс. позиция: {config.MAX_POSITION_RATIO*100:.0f}% портфеля
- Мин. кэш: {config.MIN_CASH_RESERVE_RATIO*100:.0f}% портфеля
- Порог убытка: -{config.MAX_LOSS_THRESHOLD*100:.0f}%
- Цель прибыли: +{config.PROFIT_TARGET_THRESHOLD*100:.0f}%
- Макс. позиций: {config.MAX_OPEN_POSITIONS}

На основе всех данных выше, какие торговые решения ты принимаешь?
Помни: только рыночные заявки по текущей цене, без стоп-лоссов и тейк-профитов.
Помни: reasoning, market_outlook и risk_assessment должны быть КОРОТКИМИ.
"""
        return prompt

    def _try_repair_json(self, text: str) -> Optional[str]:
        """
        Attempt to repair truncated JSON by closing unclosed brackets/braces
        and trimming incomplete entries.
        """
        # Try to find the last valid position in the decisions array
        # Strategy: find last complete object in "decisions" array, close everything

        # First, try to extract up to the last complete decision object
        # Look for the pattern of complete objects with "reasoning": "..."
        last_complete = None
        brace_depth = 0
        in_string = False
        escape_next = False
        
        for i, ch in enumerate(text):
            if escape_next:
                escape_next = False
                continue
            if ch == '\\' and in_string:
                escape_next = True
                continue
            if ch == '"' and not escape_next:
                in_string = not in_string
                continue
            if in_string:
                continue
            if ch == '{':
                brace_depth += 1
            elif ch == '}':
                brace_depth -= 1
                if brace_depth == 1:
                    # Closed a decision object (depth goes from 2->1)
                    last_complete = i

        if last_complete is None:
            return None

        # Take text up to last complete decision object
        repaired = text[:last_complete + 1]
        
        # Close the decisions array and root object
        # Check what's still open
        open_brackets = repaired.count('[') - repaired.count(']')
        open_braces = repaired.count('{') - repaired.count('}')
        
        repaired += ']' * max(0, open_brackets)
        repaired += '}' * max(0, open_braces)
        
        # Validate
        try:
            json.loads(repaired)
            return repaired
        except json.JSONDecodeError:
            return None

    def _parse_response(self, response: str) -> list[dict]:
        """Parse the LLM response into structured decisions."""
        try:
            # Clean up markdown code blocks if present
            cleaned = response.strip()
            if cleaned.startswith("```"):
                # Remove ```json or ``` prefix
                first_newline = cleaned.index("\n")
                cleaned = cleaned[first_newline + 1:]
            if cleaned.endswith("```"):
                cleaned = cleaned[:-3]
            cleaned = cleaned.strip()

            # Try direct parse first
            try:
                data = json.loads(cleaned)
            except json.JSONDecodeError as parse_err:
                # Attempt to repair truncated JSON
                log.warning(f"JSON parse failed, attempting repair: {parse_err}")
                repaired = self._try_repair_json(cleaned)
                if repaired:
                    log.info("✅ Successfully repaired truncated JSON response")
                    data = json.loads(repaired)
                else:
                    raise parse_err

            if isinstance(data, dict):
                decisions = data.get("decisions", [])
                outlook = data.get("market_outlook", "")
                risk = data.get("risk_assessment", "")

                if outlook:
                    log.info(f"🌍 Market outlook: {outlook[:120]}")
                if risk:
                    log.info(f"⚡ Risk assessment: {risk[:120]}")
            elif isinstance(data, list):
                decisions = data
            else:
                log.error(f"Unexpected LLM response type: {type(data)}")
                return []

            # Validate decisions
            valid = []
            for d in decisions:
                action = d.get("action", "").upper()
                if action not in ("BUY", "SELL", "HOLD"):
                    log.warning(f"Invalid action '{action}' — skipping")
                    continue

                secid = d.get("secid", "").upper()
                if not secid:
                    continue

                quantity = d.get("quantity", 0)
                if not isinstance(quantity, (int, float)):
                    quantity = 0
                quantity = int(quantity)

                if action != "HOLD" and quantity <= 0:
                    log.warning(f"Invalid quantity {quantity} for {action} {secid}")
                    continue

                valid.append({
                    "action": action,
                    "secid": secid,
                    "quantity": quantity,
                    "confidence": float(d.get("confidence", 0.5)),
                    "reasoning": d.get("reasoning", ""),
                })

            return valid

        except (json.JSONDecodeError, ValueError, KeyError) as e:
            log.error(f"Failed to parse trading LLM response: {e}")
            log.debug(f"Raw response: {response[:500]}")
            return []
