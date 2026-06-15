"""
MoexTrade AI — News Monitoring Agent
Uses a small LLM to analyze news from MOEX RSS and extract trading signals.
"""

import hashlib
import time
from datetime import datetime
from typing import Optional

import feedparser
import requests

import config
from logger_setup import log


class NewsAgent:
    """
    News monitoring agent that:
    1. Fetches news from MOEX RSS feed
    2. Analyzes sentiment and relevance using a small LLM (Qwen)
    3. Returns structured signals for the trading agent
    """

    def __init__(self):
        self._seen_news_ids = set()
        self._last_signals = []
        self._last_check = 0

    def fetch_news(self, max_items: int = 10) -> list[dict]:
        """
        Fetch latest news from MOEX RSS feed.
        Returns list of dicts with keys: title, summary, published, link, id
        """
        try:
            feed = feedparser.parse(config.MOEX_NEWS_RSS_URL)
            if feed.bozo:
                log.warning(f"RSS feed parse warning: {feed.bozo_exception}")

            news = []
            for entry in feed.entries[:max_items]:
                title = entry.get("title", "")
                summary = entry.get("summary", entry.get("description", ""))
                published = entry.get("published", "")
                link = entry.get("link", "")

                # Generate a stable ID
                news_id = hashlib.md5(
                    (title + published).encode("utf-8")
                ).hexdigest()[:12]

                news.append({
                    "id": news_id,
                    "title": title,
                    "summary": summary,
                    "published": published,
                    "link": link,
                })

            log.debug(f"Fetched {len(news)} news items from MOEX RSS")
            return news

        except Exception as e:
            log.error(f"Failed to fetch MOEX news: {e}")
            return []

    def _call_llm(self, prompt: str, system_prompt: str = None) -> Optional[str]:
        """Call the news analysis LLM via Polza AI."""
        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})

        try:
            resp = requests.post(
                f"{config.POLZA_BASE_URL}/chat/completions",
                headers={
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {config.POLZA_API_KEY}",
                },
                json={
                    "model": config.NEWS_MODEL,
                    "messages": messages,
                    "temperature": config.NEWS_MODEL_TEMPERATURE,
                    "max_tokens": config.NEWS_MODEL_MAX_TOKENS,
                },
                timeout=config.POLZA_TIMEOUT_SEC,
            )
            resp.raise_for_status()
            data = resp.json()
            content = data["choices"][0]["message"]["content"]
            return content
        except Exception as e:
            log.error(f"News LLM call failed: {e}")
            return None

    def analyze_news(self, news_items: list[dict]) -> list[dict]:
        """
        Analyze news items using the small LLM.
        Returns list of structured signals.
        """
        if not news_items:
            return []

        # Filter out already-seen news
        new_items = [
            item for item in news_items
            if item["id"] not in self._seen_news_ids
        ]
        if not new_items:
            log.debug("No new news items to analyze")
            return self._last_signals

        # Mark as seen
        for item in new_items:
            self._seen_news_ids.add(item["id"])

        # Build prompt with all new news
        tickers_str = ", ".join(config.TICKERS)
        news_text = "\n\n".join(
            f"[{item['published']}] {item['title']}\n{item['summary'][:300]}"
            for item in new_items
        )

        system_prompt = (
            "Ты — финансовый аналитик. Анализируй новости с Московской биржи и "
            "определяй их влияние на акции. Отвечай ТОЛЬКО в формате JSON.\n"
            "Не используй markdown-разметку, не оборачивай ответ в ```json блоки."
        )

        prompt = f"""Проанализируй следующие новости Московской биржи.
Определи для каждой:
1. sentiment: "positive", "negative" или "neutral"
2. affected_tickers: список затронутых тикеров из [{tickers_str}] (пустой если не относится ни к одному)
3. importance: число от 1 (неважно) до 10 (критически важно для торговли)
4. brief: краткое резюме влияния на рынок (1 предложение)

Новости:
{news_text}

Ответь JSON-массивом объектов:
[{{"sentiment": "...", "affected_tickers": [...], "importance": N, "brief": "..."}}]

Если новость не относится к фондовому рынку, ставь importance=1 и sentiment="neutral".
"""

        response = self._call_llm(prompt, system_prompt)
        if not response:
            return self._last_signals

        # Parse JSON response
        import json
        try:
            # Clean up potential markdown code blocks
            cleaned = response.strip()
            if cleaned.startswith("```"):
                cleaned = cleaned.split("\n", 1)[1]
            if cleaned.endswith("```"):
                cleaned = cleaned.rsplit("```", 1)[0]
            cleaned = cleaned.strip()

            signals = json.loads(cleaned)
            if not isinstance(signals, list):
                signals = [signals]

            # Validate and enrich signals
            valid_signals = []
            for i, signal in enumerate(signals):
                if i < len(new_items):
                    signal["news_title"] = new_items[i]["title"]
                    signal["news_id"] = new_items[i]["id"]
                signal.setdefault("sentiment", "neutral")
                signal.setdefault("affected_tickers", [])
                signal.setdefault("importance", 1)
                signal.setdefault("brief", "")
                valid_signals.append(signal)

            # Log important news
            for sig in valid_signals:
                if sig["importance"] >= 5:
                    log.info(
                        f"📰 Important news (score={sig['importance']}): "
                        f"{sig.get('news_title', 'N/A')[:80]} | "
                        f"Sentiment: {sig['sentiment']} | "
                        f"Tickers: {sig['affected_tickers']}"
                    )

            self._last_signals = valid_signals
            return valid_signals

        except (json.JSONDecodeError, KeyError, IndexError) as e:
            log.error(f"Failed to parse news LLM response: {e}")
            log.debug(f"Raw response: {response[:500]}")
            return self._last_signals

    def get_news_signals(self, force: bool = False) -> list[dict]:
        """
        Get current news signals. Checks RSS only if enough time has passed.
        Returns list of signal dicts.
        """
        now = time.time()
        if not force and now - self._last_check < config.NEWS_CHECK_INTERVAL_MINUTES * 60:
            return self._last_signals

        self._last_check = now
        news = self.fetch_news()
        signals = self.analyze_news(news)
        return signals

    def get_critical_signals(self) -> list[dict]:
        """Get only high-importance signals (importance >= 7)."""
        return [s for s in self._last_signals if s.get("importance", 0) >= 7]

    def get_ticker_sentiment(self, secid: str) -> str:
        """Get overall sentiment for a specific ticker from recent news."""
        relevant = [
            s for s in self._last_signals
            if secid in s.get("affected_tickers", [])
        ]
        if not relevant:
            return "neutral"

        # Weighted by importance
        score = 0
        for s in relevant:
            weight = s.get("importance", 1)
            if s["sentiment"] == "positive":
                score += weight
            elif s["sentiment"] == "negative":
                score -= weight

        if score > 3:
            return "positive"
        elif score < -3:
            return "negative"
        return "neutral"
