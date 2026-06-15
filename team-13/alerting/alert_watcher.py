"""Lightweight alert condition checker — no LLM."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from typing import Any

import config
from alerting.constants import MEGA_ALERT_TYPES, SUPER_NEWS_SIGNALS, mega_alert_tier
from alerting.intent_brief import intent_to_payload
from alerting.schemas import ActiveAlertRecord, WakeEventRecord
from alerting.store import AlertStore
from alerting.wake_event_bus import WakeEventBus
from clients.tech_advisor_client import TechAdvisorClient
from clients.telegram_news_client import TelegramNewsClient
from logger_setup import log
from market_data import MarketDataProvider

MSK = timezone(timedelta(hours=3))

ONE_SHOT_ALERT_TYPES = frozenset(
    {
        "BUY_PULLBACK_ZONE",
        "BUY_BREAKOUT_ZONE",
        "STOP_ZONE",
        "TAKE_PROFIT_ZONE",
        "TIME_RECHECK",
    }
)


class AlertWatcher:
    def __init__(
        self,
        store: AlertStore | None = None,
        bus: WakeEventBus | None = None,
        market: MarketDataProvider | None = None,
        tech: TechAdvisorClient | None = None,
        news: TelegramNewsClient | None = None,
    ):
        self.store = store or AlertStore()
        self.bus = bus or WakeEventBus()
        self.market = market or MarketDataProvider()
        self.tech = tech or TechAdvisorClient(config.TECH_ADVISOR_BASE_URL)
        self.news = news or TelegramNewsClient(config.TELEGRAM_NEWS_BASE_URL)
        self._last_super_news_ts: dict[str, str] = {}

    async def check_active_alerts(self) -> list[WakeEventRecord]:
        self.store.purge_stale_mega_alerts()
        alerts = self.store.get_active_alerts()
        if not alerts:
            await self._check_global_news_and_mega()
            return self.bus.get_pending_events(limit=5)

        secids = sorted({a.secid for a in alerts})
        prices = self._fetch_prices(secids)
        features_batch = self.tech.get_features_batch(secids, live=True)

        created: list[int] = []
        for alert in alerts:
            if self._in_cooldown(alert):
                continue
            price = self._price_for(alert.secid, prices)
            feats = features_batch.get(alert.secid, {})
            feature_map = feats.get("features") or {}
            triggered, reason, event_type = self._evaluate_alert(
                alert, price, feature_map, feats
            )
            if not triggered:
                continue
            eid = self._create_wake_event(
                event_type or "PRICE_ALERT_TRIGGERED",
                secid=alert.secid,
                priority=alert.priority,
                payload={
                    "alert_id": alert.alert_id,
                    "alert_type": alert.alert_type,
                    "reason": reason,
                    "price": price,
                    "alert_intent": (
                        alert.intent_json.model_dump(mode="json")
                        if alert.intent_json
                        else None
                    ),
                },
            )
            if eid:
                created.append(eid)
                one_shot = alert.alert_type in ONE_SHOT_ALERT_TYPES
                self.store.mark_triggered(alert.alert_id, one_shot=one_shot)
                log.info(f"Alert triggered {alert.secid} {alert.alert_type}: {reason}")

        await self._check_global_news_and_mega(features_batch)
        if created:
            return self.bus.recent_events(limit=len(created))
        return []

    async def run_forever(self) -> None:
        log.info(
            f"AlertWatcher started (interval={config.ALERT_WATCH_INTERVAL_SECONDS}s)"
        )
        while True:
            try:
                if config.ENABLE_ALERT_WATCHER:
                    await self.check_active_alerts()
            except Exception as e:
                log.error(f"AlertWatcher error: {e}", exc_info=True)
            await asyncio.sleep(config.ALERT_WATCH_INTERVAL_SECONDS)

    def _create_wake_event(
        self,
        event_type: str,
        *,
        secid: str,
        priority: str,
        payload: dict[str, Any],
    ) -> int | None:
        body = dict(payload)
        pending_ids: list[int] = []
        sticky = self.store.get_sticky_thesis(secid)
        if sticky is not None:
            body["sticky_thesis"] = intent_to_payload(sticky)
        if config.MEGA_ALERT_ATTACH_ON_WAKE:
            pending = self.store.get_pending_mega_alerts(secid)
            body["accumulated_mega_alerts"] = self.store.mega_alert_records_to_payload(
                pending
            )
            body["replan_epoch"] = self.store.get_replan_epoch()
            pending_ids = [r.id for r in pending if r.id is not None]
        bypass = priority in ("HIGH", "CRITICAL") or event_type in (
            "MEGA_ALERT_TRIGGERED",
            "NEWS_SUPER_SIGNAL",
        )
        eid = self.bus.create_event(
            event_type,
            secid=secid.upper(),
            priority=priority,
            payload=body,
            bypass_cooldown=bypass,
        )
        if eid and pending_ids:
            self.store.mark_mega_delivered(pending_ids, eid)
        return eid

    def _ingest_mega_alerts(
        self,
        secid: str,
        alerts_raw: list,
    ) -> tuple[bool, bool, str | None]:
        """Ingest ALGOPACK mega rows. Returns (any_new, tier1_wake, reason)."""
        secid = secid.upper()
        any_new = False
        tier1_wake = False
        tier1_reason: str | None = None
        for a in alerts_raw:
            if not isinstance(a, dict):
                continue
            atype = str(a.get("alert_type") or a.get("type") or "")
            if atype not in MEGA_ALERT_TYPES:
                continue
            bar_ts = str(a.get("ts") or a.get("tradetime") or a.get("tradedate") or "")
            tier = mega_alert_tier(atype)
            row_id = self.store.append_mega_alert(
                secid,
                atype,
                bar_ts,
                tier=tier,
                payload={k: v for k, v in a.items() if k in ("val", "vol", "message")},
            )
            if row_id is None:
                continue
            any_new = True
            if (
                tier == "immediate"
                and config.MEGA_ALERT_TIER1_IMMEDIATE_WAKE
                and not tier1_wake
            ):
                tier1_wake = True
                tier1_reason = f"MegaAlert {atype}"
        return any_new, tier1_wake, tier1_reason

    def _fetch_prices(self, secids: list[str]) -> dict[str, float]:
        out: dict[str, float] = {}
        try:
            all_prices = self.market.get_all_prices(secids)
            for s in secids:
                data = all_prices.get(s, {})
                last = data.get("LAST") or data.get("last")
                if last is not None:
                    out[s] = float(last)
        except Exception as e:
            log.warning(f"AlertWatcher price fetch failed: {e}")
        return out

    @staticmethod
    def _price_for(secid: str, prices: dict[str, float]) -> float | None:
        p = prices.get(secid.upper())
        return float(p) if p is not None else None

    @staticmethod
    def _in_cooldown(alert: ActiveAlertRecord) -> bool:
        if not alert.last_triggered_at:
            return False
        try:
            last = datetime.fromisoformat(alert.last_triggered_at)
            if last.tzinfo is None:
                last = last.replace(tzinfo=MSK)
            delta = datetime.now(MSK) - last.astimezone(MSK)
            return delta.total_seconds() < config.ALERT_TRIGGER_COOLDOWN_MINUTES * 60
        except Exception:
            return False

    def _evaluate_alert(
        self,
        alert: ActiveAlertRecord,
        price: float | None,
        features: dict[str, Any],
        payload: dict[str, Any],
    ) -> tuple[bool, str, str | None]:
        at = alert.alert_type

        if at == "TIME_RECHECK":
            try:
                exp = datetime.fromisoformat(alert.expires_at)
                if exp.tzinfo is None:
                    exp = exp.replace(tzinfo=MSK)
                if datetime.now(MSK) >= exp.astimezone(MSK):
                    return True, alert.reason or "TIME_RECHECK expired", "SCHEDULED_REVIEW"
            except Exception:
                pass
            return False, "", None

        if at in ("BUY_PULLBACK_ZONE", "STOP_ZONE", "TAKE_PROFIT_ZONE", "TRAILING_PROFIT_PROTECTION"):
            if price is None or alert.price_from is None or alert.price_to is None:
                return False, "", None
            lo, hi = min(alert.price_from, alert.price_to), max(alert.price_from, alert.price_to)
            if lo <= price <= hi:
                return True, f"Price {price:.2f} in zone {lo:.2f}-{hi:.2f}", "PRICE_ALERT_TRIGGERED"
            return False, "", None

        if at == "BUY_BREAKOUT_ZONE":
            if price is None:
                return False, "", None
            if alert.trigger_above is not None and price >= alert.trigger_above:
                return True, f"Breakout above {alert.trigger_above:.2f}", "PRICE_ALERT_TRIGGERED"
            if alert.price_from is not None and alert.price_to is not None:
                lo, hi = min(alert.price_from, alert.price_to), max(alert.price_from, alert.price_to)
                if lo <= price <= hi:
                    return True, f"Price in breakout zone {lo:.2f}-{hi:.2f}", "PRICE_ALERT_TRIGGERED"
            return False, "", None

        if at == "VWAP_RECLAIM":
            dist = features.get("distance_to_vwap_pct")
            if dist is not None and float(dist) > 0:
                return True, "Price reclaimed above VWAP", "PRICE_ALERT_TRIGGERED"
            return False, "", None

        if at == "BREAKDOWN_BELOW_VWAP":
            dist = features.get("distance_to_vwap_pct")
            if dist is not None and float(dist) < -0.3:
                return True, "Price below VWAP", "POSITION_RISK_TRIGGERED"
            if price is not None and alert.trigger_below is not None and price <= alert.trigger_below:
                return True, f"Price below {alert.trigger_below:.2f}", "POSITION_RISK_TRIGGERED"
            return False, "", None

        if at == "SPREAD_NORMALIZED":
            sp = features.get("spread_bbo_bps") or features.get("bid_offer_spread")
            if sp is not None and float(sp) <= config.SPREAD_NORMALIZED_MAX_BPS:
                return True, f"Spread normalized {float(sp):.1f}bps", "PRICE_ALERT_TRIGGERED"
            return False, "", None

        if at == "VOLUME_CONFIRMATION":
            vz = features.get("volume_zscore")
            if vz is not None and abs(float(vz)) >= config.VOLUME_CONFIRMATION_ZSCORE:
                return True, f"Volume z={float(vz):.1f}", "PRICE_ALERT_TRIGGERED"
            return False, "", None

        if at == "SELL_PRESSURE_ALERT":
            disb = features.get("disb") or features.get("sell_volume_ratio")
            if disb is not None and float(disb) < -0.1:
                return True, "Sell pressure elevated", "POSITION_RISK_TRIGGERED"
            return False, "", None

        if at == "SHORT_WATCH":
            if price is not None and alert.price_from is not None and alert.price_to is not None:
                lo, hi = min(alert.price_from, alert.price_to), max(alert.price_from, alert.price_to)
                if lo <= price <= hi:
                    return True, f"Price {price:.2f} in short zone {lo:.2f}-{hi:.2f}", "PRICE_ALERT_TRIGGERED"
            if alert.trigger_below is not None and price is not None and price <= alert.trigger_below:
                return True, f"Price at/below short trigger {alert.trigger_below:.2f}", "PRICE_ALERT_TRIGGERED"
            dist = features.get("distance_to_vwap_pct")
            disb = features.get("disb") or features.get("sell_volume_ratio")
            r1 = features.get("return_1_bar") or features.get("price_change_last_15m_pct")
            bearish = (
                dist is not None
                and float(dist) < -0.2
                and disb is not None
                and float(disb) < -0.05
            )
            if bearish or (r1 is not None and float(r1) < -0.005):
                return True, "Bearish setup for short watch", "IMMEDIATE_BUY_RECHECK"
            return False, "", None

        if at == "COVER_PRESSURE":
            dist = features.get("distance_to_vwap_pct")
            disb = features.get("disb") or features.get("buy_volume_ratio")
            r1 = features.get("return_1_bar") or features.get("price_change_last_15m_pct")
            intent = alert.intent_json
            condition = alert.condition_json or {}
            has_short = (
                str(alert.direction).upper() == "S"
                or condition.get("position_side") == "short"
                or (
                    intent is not None
                    and getattr(intent, "intended_action", None) in ("COVER", "TRIM")
                )
            )
            if not has_short:
                return False, "", None
            rally = (
                dist is not None
                and float(dist) > 0.2
                and r1 is not None
                and float(r1) > 0.005
            )
            if rally or (disb is not None and float(disb) > 0.55):
                return True, "Adverse move on short — cover pressure", "POSITION_RISK_TRIGGERED"
            return False, "", None

        if at == "SUPER_NEWS_WAKEUP":
            return self._check_super_news(alert.secid)

        if at == "MEGA_ALERT_WAKEUP":
            any_new, tier1_wake, reason = self._ingest_mega_alerts(
                alert.secid, payload.get("alerts") or []
            )
            if tier1_wake and reason:
                return True, reason, "MEGA_ALERT_TRIGGERED"
            if any_new:
                return True, reason or "MegaAlert buffered", "MEGA_ALERT_TRIGGERED"
            return False, "", None

        if at == "FLOW_REVERSAL":
            br = features.get("buy_volume_ratio")
            if br is not None and alert.trigger_above is not None:
                if float(br) * 100 >= alert.trigger_above:
                    return True, "Buy flow reversal", "TECH_ANOMALY_TRIGGERED"
            return False, "", None

        if at == "LIQUIDITY_EVENT":
            sp = features.get("spread_bbo_bps")
            if sp is not None and float(sp) <= config.SPREAD_NORMALIZED_MAX_BPS:
                return True, "Liquidity improved", "PRICE_ALERT_TRIGGERED"
            return False, "", None

        if price is not None and alert.trigger_above is not None and price >= alert.trigger_above:
            return True, f"Trigger above {alert.trigger_above:.2f}", "PRICE_ALERT_TRIGGERED"
        if price is not None and alert.trigger_below is not None and price <= alert.trigger_below:
            return True, f"Trigger below {alert.trigger_below:.2f}", "POSITION_RISK_TRIGGERED"

        return False, "", None

    def _check_super_news(self, secid: str) -> tuple[bool, str, str | None]:
        try:
            signals = self.news.get_all_signals(hours=config.NEWS_LOOKBACK_HOURS)
            sig = signals.get(secid.upper(), {})
            signal = str(sig.get("signal", "")).upper()
            conf = float(sig.get("confidence", 0) or 0)
            posts = int(sig.get("posts_count", 0) or 0)
            latest = sig.get("latest_post_at") or sig.get("updated_at")
            if signal in SUPER_NEWS_SIGNALS and conf >= config.SUPER_NEWS_MIN_CONFIDENCE and posts >= config.SUPER_NEWS_MIN_POSTS:
                key = f"{secid}:{latest}"
                if self._last_super_news_ts.get(secid.upper()) == key:
                    return False, "", None
                self._last_super_news_ts[secid.upper()] = key
                return True, f"Super news {signal} conf={conf:.2f}", "NEWS_SUPER_SIGNAL"
        except Exception as e:
            log.debug(f"Super news check failed for {secid}: {e}")
        return False, "", None

    async def _check_global_news_and_mega(
        self,
        features_batch: dict[str, dict] | None = None,
    ) -> None:
        """Scan extra tickers for news/mega even without active alerts."""
        try:
            signals = self.news.get_all_signals(hours=config.NEWS_LOOKBACK_HOURS)
            for secid in config.TICKERS:
                sig = signals.get(secid.upper(), {})
                signal = str(sig.get("signal", "")).upper()
                conf = float(sig.get("confidence", 0) or 0)
                posts = int(sig.get("posts_count", 0) or 0)
                latest = sig.get("latest_post_at") or ""
                if signal in SUPER_NEWS_SIGNALS and conf >= config.SUPER_NEWS_MIN_CONFIDENCE and posts >= config.SUPER_NEWS_MIN_POSTS:
                    key = f"{secid}:{latest}"
                    if self._last_super_news_ts.get(secid.upper()) != key:
                        self._last_super_news_ts[secid.upper()] = key
                        self._create_wake_event(
                            "NEWS_SUPER_SIGNAL",
                            secid=secid.upper(),
                            priority="HIGH",
                            payload={
                                "signal": signal,
                                "confidence": conf,
                                "posts": posts,
                            },
                        )
        except Exception as e:
            log.debug(f"Global news scan failed: {e}")

        if features_batch is None:
            return
        for secid, feats in features_batch.items():
            _, tier1_wake, reason = self._ingest_mega_alerts(
                secid, feats.get("alerts") or []
            )
            if tier1_wake and reason:
                self._create_wake_event(
                    "MEGA_ALERT_TRIGGERED",
                    secid=secid.upper(),
                    priority="HIGH",
                    payload={"reason": reason},
                )
