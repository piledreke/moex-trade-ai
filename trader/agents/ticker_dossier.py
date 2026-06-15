"""Build compact per-ticker dossiers for LLM agents."""

from __future__ import annotations

from datetime import datetime, timezone, timedelta
from typing import Any

import config
from agents.schemas import (
    AccumulatedMegaAlert,
    DataQualityFlags,
    MarketSessionDossier,
    RawMetricsCompact,
    TickerDossier,
    TimeframeView,
)
from alerting.intent_brief import format_wake_trigger_context, parse_intent_brief
from alerting.schemas import AlertIntentBrief
from orchestration.staleness import is_news_stale, is_tech_stale
from prompt_framework.templates import wrap_external_data
from risk.entry_gates import entry_window_allows

MSK = timezone(timedelta(hours=3))

HI2_KEY_ALIASES = {
    "hhi_buy": "hhi_active_buy",
    "hhi_sell": "hhi_active_sell",
    "hhi_total": "hhi_volume",
    "buy": "hhi_active_buy",
    "sell": "hhi_active_sell",
}

HI2_DISPLAY_KEYS = (
    "hhi_active_buy",
    "hhi_active_sell",
    "hhi_volume",
    "hhi_netflow_buy",
    "hhi_netflow_sell",
)


def session_phase(now: datetime | None = None, market_context: dict | None = None) -> str:
    if market_context is not None and market_context.get("is_trading_day") is False:
        return "CLOSED"
    from schedule.market_schedule import (
        is_agent_trading_allowed,
        is_market_open,
        session_status,
    )

    now = now or datetime.now(MSK)
    st = session_status(now)
    if st.closed:
        return "CLOSED"
    cur = now.hour * 60 + now.minute
    if st.market_open and cur < st.market_open.hour * 60 + st.market_open.minute:
        return "PREOPEN"
    if is_agent_trading_allowed(now):
        if st.agent_trade_end and cur > st.agent_trade_end.hour * 60 + st.agent_trade_end.minute:
            return "CLOSING"
        return "OPEN"
    if is_market_open(now):
        return "CLOSING"
    return "CLOSED"


def build_market_context_summary(market_context: dict | None) -> dict[str, Any]:
    if not market_context:
        return {}
    return {
        "regime_label": market_context.get("regime_label"),
        "regime_allow_new_longs": market_context.get("regime_allow_new_longs"),
        "universe_avg_return_pct": market_context.get("universe_avg_return_pct"),
        "breadth_below_vwap": market_context.get("breadth_below_vwap"),
        "hi2_elevated_tickers": market_context.get("hi2_elevated_tickers"),
        "is_trading_day": market_context.get("is_trading_day"),
        "session_open": market_context.get("session_open"),
    }


def compute_risk_envelope(
    portfolio_state: dict,
    trade_budget: Any | None = None,
) -> dict[str, Any]:
    from portfolio_state import count_open_longs, count_open_shorts

    equity = float(portfolio_state.get("equity_rub", config.INITIAL_CAPITAL) or config.INITIAL_CAPITAL)
    cash = float(portfolio_state.get("cash_rub", 0) or 0)
    positions = portfolio_state.get("positions", {})
    caps: list[float] = [
        equity * config.MAX_SINGLE_ORDER_PCT,
        max(0.0, cash - equity * config.MIN_CASH_PCT),
    ]
    if config.MAX_SINGLE_ORDER_CASH_RUB > 0:
        caps.append(config.MAX_SINGLE_ORDER_CASH_RUB)
    max_order = min(caps)
    exposure_cap = equity * config.MAX_PORTFOLIO_EXPOSURE_PCT
    positions_value = float(portfolio_state.get("positions_value_rub", 0) or 0)
    exposure_room = max(0.0, exposure_cap - positions_value)
    max_order = min(max_order, exposure_room)
    remaining = trade_budget.remaining_hard if trade_budget else config.HARD_DAILY_TRADE_LIMIT
    entry_ok, entry_reason = entry_window_allows()
    return {
        "max_single_order_cash_rub": max_order,
        "min_order_cash_rub": config.MIN_ORDER_CASH_RUB,
        "max_additional_position_cash_rub": equity * config.MAX_POSITION_PCT,
        "max_short_position_cash_rub": equity * config.MAX_SHORT_POSITION_PCT,
        "max_position_pct": config.MAX_POSITION_PCT,
        "max_short_position_pct": config.MAX_SHORT_POSITION_PCT,
        "max_open_short_positions": config.MAX_OPEN_SHORT_POSITIONS,
        "max_single_order_pct": config.MAX_SINGLE_ORDER_PCT,
        "min_cash_pct": config.MIN_CASH_PCT,
        "remaining_daily_trades": remaining,
        "max_trades_per_cycle": config.MAX_TRADES_PER_CYCLE,
        "kill_switch": config.KILL_SWITCH,
        "dry_run": config.DRY_RUN,
        "enable_short_trading": config.ENABLE_SHORT_TRADING,
        "allow_buys": portfolio_state.get("_allow_buys", True),
        "allow_shorts": portfolio_state.get("_allow_shorts", False),
        "open_long_count": count_open_longs(positions),
        "open_short_count": count_open_shorts(positions),
        "short_exposure_rub": float(portfolio_state.get("short_exposure_rub", 0) or 0),
        "universe": list(config.TICKERS),
        "entry_window_ok": entry_ok,
        "entry_window_reason": entry_reason,
        "regime_favor_longs": portfolio_state.get("_regime_favor_longs", True),
        "regime_favor_shorts": portfolio_state.get("_regime_favor_shorts", False),
        "regime_label": portfolio_state.get("_regime_label", ""),
        **portfolio_state.get("_commission_context", {}),
    }


def _normalize_hi2(hi2: dict) -> dict[str, float | None]:
    if not hi2:
        return {}
    out: dict[str, float | None] = {}
    for k in HI2_DISPLAY_KEYS:
        v = _float(hi2.get(k))
        if v is not None:
            out[k] = v
    for legacy, canonical in HI2_KEY_ALIASES.items():
        if out.get(canonical) is None:
            v = _float(hi2.get(legacy))
            if v is not None:
                out[canonical] = v
    return out


def _position_with_pnl(pos: dict[str, Any], price: float | None) -> dict[str, Any]:
    from portfolio_state import is_short_position

    qty = int(pos.get("quantity", 0) or 0)
    avg_price = _float(pos.get("avg_price"))
    direction = str(pos.get("direction", "B") or "B").upper()
    market_value = qty * (price or 0)
    side = "flat"
    if qty > 0:
        side = "short" if is_short_position(pos) else "long"
    out: dict[str, Any] = {
        "quantity": qty,
        "avg_price": avg_price,
        "direction": "S" if direction == "S" else "B",
        "side": side,
        "market_value_rub": market_value if side != "short" else -market_value,
        "unrealized_pnl_rub": None,
        "unrealized_pnl_pct": None,
    }
    if qty > 0 and avg_price and price and avg_price > 0:
        if is_short_position(pos):
            pnl_rub = (avg_price - price) * qty
            pnl_pct = (avg_price - price) / avg_price * 100
        else:
            pnl_rub = (price - avg_price) * qty
            pnl_pct = (price - avg_price) / avg_price * 100
        out["unrealized_pnl_rub"] = round(pnl_rub, 2)
        out["unrealized_pnl_pct"] = round(pnl_pct, 2)
    return out


class TickerDossierBuilder:
    def build_dossier(
        self,
        secid: str,
        portfolio_state: dict,
        algopack_data: dict,
        tech_features: dict,
        news_signal: dict | None,
        recent_news: list[dict],
        marketdata: dict,
        recent_bot_trades: list[dict],
        market_context: dict | None = None,
        tech_recommendation: dict | None = None,
        wake_payload: dict | None = None,
    ) -> TickerDossier:
        secid = secid.upper()
        now = datetime.now(MSK)
        merged_tech = {**(tech_features or {}), **(tech_recommendation or {})}
        features = merged_tech.get("features") or algopack_data.get("features") or {}
        if not features and isinstance(merged_tech, dict):
            features = {
                k: v
                for k, v in merged_tech.items()
                if k
                not in (
                    "secid",
                    "ts",
                    "data_quality",
                    "alerts",
                    "hi2",
                    "market",
                    "timeframes",
                    "bars_compact",
                    "recommended_action",
                    "technical_score",
                    "score_breakdown",
                    "confidence",
                )
            }

        pos = portfolio_state.get("positions", {}).get(secid, {})
        qty = int(pos.get("quantity", 0) or 0)
        avg_price = _float(pos.get("avg_price"))
        price = _float(
            marketdata.get("LAST")
            or marketdata.get("last")
            or features.get("last_price")
            or merged_tech.get("last_price")
        )

        dq = self._build_data_quality(merged_tech, news_signal, marketdata)
        raw = self._compute_raw_metrics(features, marketdata, merged_tech, algopack_data)
        risks = list(dq.warnings)
        tf_views = _build_timeframe_views(merged_tech or algopack_data)
        candles_summary = _summarize_timeframe_views(tf_views) or _summarize_candles(features)
        hi2_raw = merged_tech.get("hi2") or algopack_data.get("hi2") or features
        accumulated, mega_ctx = _resolve_accumulated_mega_alerts(
            secid, wake_payload=wake_payload
        )
        wake_ctx, wake_intent, sticky = _resolve_wake_intent_context(
            secid, wake_payload=wake_payload
        )

        active_thesis = None
        agent_memory = None
        market_regime = None
        if config.ENABLE_AGENT_THESES:
            from agents.agent_hooks import load_active_thesis

            active_thesis = load_active_thesis(secid)
        if config.ENABLE_AGENT_JOURNAL:
            from memory.journal import AgentJournal

            agent_memory = AgentJournal().read_compact(secid)
        if config.ENABLE_MARKET_REGIME_AGENT:
            from agents.contracts import MarketRegime, RegimeImplications
            from storage.agent_tables import AgentTables

            row = AgentTables().get_latest_regime()
            if row:
                import json

                impl_raw = json.loads(row.get("implications_json") or "{}")
                market_regime = MarketRegime(
                    regime=row.get("regime", "NEUTRAL"),  # type: ignore[arg-type]
                    confidence=float(row.get("confidence", 0.5)),
                    narrative=row.get("narrative") or "",
                    implications=RegimeImplications.model_validate(impl_raw),
                )
                if config.ENABLE_HEALTH_AWARE_DOSSIER and row.get("ts"):
                    try:
                        ts = datetime.fromisoformat(row["ts"])
                        if ts.tzinfo is None:
                            ts = ts.replace(tzinfo=timezone(timedelta(hours=3)))
                        dq.regime_age_seconds = (
                            datetime.now(ts.tzinfo) - ts
                        ).total_seconds()
                    except ValueError:
                        pass

        from entry.price_defer_tracker import PriceDeferTracker

        entry_defer = PriceDeferTracker().build_context(secid, sticky=sticky)

        consolidated_memory: dict = {}
        if config.ENABLE_AGENT_STATE_CHECKPOINT or config.ENABLE_AGENT_JOURNAL:
            from memory.hydrate import build_hydrated_context

            sticky_raw = sticky.model_dump(mode="json") if sticky else None
            consolidated_memory = build_hydrated_context(secid, sticky=sticky_raw)

        return TickerDossier(
            secid=secid,
            timestamp=now,
            session_phase=session_phase(now, market_context),
            market_status=str(marketdata.get("STATUS") or marketdata.get("status") or "unknown"),
            current_price=price,
            intraday_price_action=_summarize_price_action(features, price),
            last_candles_summary=candles_summary,
            timeframe_views=tf_views,
            market_relative=_summarize_market_relative(features, market_context),
            volume_flow_summary=_summarize_volume_flow(features, raw),
            orderbook_summary=_summarize_orderbook(features),
            alerts_summary=_summarize_alerts(
                merged_tech.get("alerts") or algopack_data.get("alerts") or []
            ),
            mega_alert_context=mega_ctx,
            accumulated_mega_alerts=accumulated,
            wake_trigger_context=wake_ctx,
            wake_alert_intent=wake_intent,
            sticky_thesis=sticky,
            entry_defer_context=entry_defer,
            hi2_summary=_summarize_hi2(hi2_raw if isinstance(hi2_raw, dict) else {}),
            news_summary=_summarize_news(recent_news, news_signal),
            current_position=_position_with_pnl(pos, price),
            recent_bot_activity=_filter_bot_trades(recent_bot_trades, secid),
            risks_observed=risks,
            data_quality=dq,
            active_thesis=active_thesis,
            market_regime=market_regime,
            agent_memory=agent_memory,
            consolidated_memory=consolidated_memory,
            raw_metrics_compact=raw,
        )

    def build_market_session_dossier(
        self,
        tickers: list[TickerDossier],
        portfolio_state: dict,
        risk_envelope: dict,
        daily_trade_context: dict,
        market_overview: str,
        market_context: dict | None = None,
    ) -> MarketSessionDossier:
        now = datetime.now(MSK)
        open_positions = []
        for t in tickers:
            qty = int(t.current_position.get("quantity", 0) or 0)
            if qty > 0:
                open_positions.append(
                    {
                        "secid": t.secid,
                        "quantity": qty,
                        "avg_price": t.current_position.get("avg_price"),
                        "current_price": t.current_price,
                        "unrealized_pnl_pct": t.current_position.get("unrealized_pnl_pct"),
                        "unrealized_pnl_rub": t.current_position.get("unrealized_pnl_rub"),
                        "market_value_rub": t.current_position.get("market_value_rub"),
                    }
                )
        return MarketSessionDossier(
            timestamp=now,
            session_phase=session_phase(now, market_context),
            portfolio_state=portfolio_state,
            market_overview=market_overview,
            market_context=market_context or {},
            tickers=tickers,
            open_positions=open_positions,
            risk_envelope=risk_envelope,
            daily_trade_context=daily_trade_context,
        )

    def _build_data_quality(
        self,
        tech_features: dict,
        news_signal: dict | None,
        marketdata: dict,
    ) -> DataQualityFlags:
        tech_rec = {"updated_at": tech_features.get("ts"), **(tech_features.get("data_quality") or {})}
        algopack_stale = is_tech_stale(tech_rec) if tech_features else True
        news_stale = is_news_stale(news_signal or {}) if news_signal else False
        market_stale = _marketdata_stale(marketdata)
        warnings: list[str] = []
        if algopack_stale:
            warnings.append("ALGOPACK/features stale")
        if news_stale and news_signal and news_signal.get("source") != "neutral_fallback":
            warnings.append("News signal stale")
        if market_stale:
            warnings.append("Market data stale")
        overall = not algopack_stale and not market_stale
        flags = DataQualityFlags(
            algopack_stale=algopack_stale,
            marketdata_stale=market_stale,
            news_stale=news_stale,
            overall_ok=overall,
            warnings=warnings,
        )
        if config.ENABLE_HEALTH_AWARE_DOSSIER:
            flags = flags.model_copy(
                update={
                    "worker_health": {
                        "news": "ok",
                        "tech": "degraded" if algopack_stale else "ok",
                    },
                }
            )
        return flags

    def _compute_raw_metrics(
        self,
        features: dict,
        marketdata: dict,
        tech_features: dict,
        algopack_data: dict | None = None,
    ) -> RawMetricsCompact:
        alerts_raw = tech_features.get("alerts") or (algopack_data or {}).get("alerts") or []
        alert_msgs = []
        for a in alerts_raw[:5]:
            if isinstance(a, dict):
                alert_msgs.append(str(a.get("alert_type") or a.get("type") or a.get("message", ""))[:80])
            else:
                alert_msgs.append(str(a)[:80])

        hi2 = tech_features.get("hi2") or (algopack_data or {}).get("hi2") or {}
        hhi = _normalize_hi2(hi2 if isinstance(hi2, dict) else {})
        feat_hi2 = features if isinstance(features, dict) else {}
        if feat_hi2.get("hi2_risk_level") and "hi2_risk_level" not in hhi:
            hhi["hi2_risk_level"] = feat_hi2.get("hi2_risk_level")  # type: ignore[assignment]

        vwap_dist = _float(features.get("distance_to_vwap_pct"))
        vwap_rel = None
        if vwap_dist is not None:
            if vwap_dist > 0.3:
                vwap_rel = "above_vwap"
            elif vwap_dist < -0.3:
                vwap_rel = "below_vwap"
            else:
                vwap_rel = "near_vwap"

        tech_score = _float(
            tech_features.get("technical_score") or tech_features.get("score")
        )
        rec_action = tech_features.get("recommended_action")
        if not rec_action and isinstance(tech_features.get("score_breakdown"), dict):
            rec_action = tech_features.get("score_breakdown", {}).get("recommended_action")

        giga = (
            (tech_features or {}).get("giga_daily")
            or (algopack_data or {}).get("giga_daily")
            or {}
        )
        if not giga and isinstance(features, dict):
            giga = {
                k.replace("giga_", "").replace("_", "."): v
                for k, v in features.items()
                if k.startswith("giga_") and isinstance(v, (int, float))
            }
        mom = giga.get("momentum") if isinstance(giga.get("momentum"), dict) else {}
        if not mom:
            mom = {
                "total_rank": features.get("giga_momentum_total_rank"),
                "total_rank_percentile": features.get("giga_momentum_total_rank_percentile"),
                "stoch_k": features.get("giga_stoch_k"),
                "spread_bbo_q80": features.get("giga_spread_bbo_q80"),
            }

        return RawMetricsCompact(
            price_from_open_pct=_pct(features.get("intraday_return_from_open")),
            price_change_last_15m_pct=_pct(features.get("return_3_bar")),
            price_change_last_60m_pct=_pct(
                features.get("return_12_bar") or features.get("return_intraday_12_bars")
            ),
            volume_today=_float(
                marketdata.get("VOLTODAY") or marketdata.get("voltoday") or features.get("voltoday")
            ),
            volume_zscore=_float(features.get("volume_zscore")),
            buy_sell_imbalance=_float(features.get("buy_volume_ratio")),
            disb=_float(features.get("disb")),
            spread_bbo=_float(features.get("spread_bbo_bps") or features.get("bid_offer_spread")),
            spread_1mio=_float(features.get("spread_1mio_bps")),
            orderbook_imbalance=_float(features.get("orderbook_imbalance")),
            latest_alerts=[m for m in alert_msgs if m],
            hhi_metrics={k: v for k, v in hhi.items() if isinstance(v, (int, float)) or v is None},
            vwap_relation=vwap_rel,
            day_high_distance_pct=_pct(features.get("distance_to_day_high_pct")),
            day_low_distance_pct=_pct(features.get("distance_to_day_low_pct")),
            technical_score=tech_score,
            recommended_action=str(rec_action) if rec_action else None,
            giga_momentum_total_rank=_int(mom.get("total_rank")),
            giga_momentum_percentile=_float(mom.get("total_rank_percentile")),
            giga_imbalance_vol_median=_float(
                giga.get("imbalance_vol.median") or features.get("giga_imbalance_vol_median")
            ),
            giga_spread_bbo_q80=_float(
                mom.get("spread_bbo_q80")
                or giga.get("spread_bbo.q80")
                or features.get("giga_spread_bbo_q80")
            ),
            giga_stoch_k=_float(mom.get("stoch_k") or features.get("giga_stoch_k")),
        )


def should_run_ticker_agent(
    dossier: TickerDossier,
    *,
    has_wake: bool = False,
) -> bool:
    if not config.AGENTIC_PREFILTER_ENABLED:
        return True
    if has_wake:
        return True
    if config.ENABLE_AGENT_THESES and dossier.active_thesis:
        if not dossier.data_quality.overall_ok and config.ENABLE_HEALTH_AWARE_DOSSIER:
            return True
        if dossier.wake_trigger_context:
            return True
    qty = int(dossier.current_position.get("quantity", 0) or 0)
    if qty > 0:
        return True
    pnl_pct = dossier.current_position.get("unrealized_pnl_pct")
    if pnl_pct is not None and abs(float(pnl_pct)) >= 3.0:
        return True
    if dossier.news_summary and "(пусто)" not in dossier.news_summary:
        return True
    raw = dossier.raw_metrics_compact
    if raw.latest_alerts:
        return True
    if raw.volume_zscore is not None and abs(raw.volume_zscore) > 1.5:
        return True
    for tv in dossier.timeframe_views:
        if tv.trend_label and tv.trend_label not in ("range", "flat", "unknown"):
            return True
    if dossier.orderbook_summary and "limited" not in dossier.orderbook_summary.lower():
        if any(k in dossier.orderbook_summary for k in ("imbalance", "spread", "burst", "bid-heavy", "offer-heavy")):
            return True
    return False


def build_market_overview(tickers: list[TickerDossier]) -> str:
    if not tickers:
        return "No ticker data."
    up = down = 0
    alert_count = 0
    for t in tickers:
        ch = t.raw_metrics_compact.price_from_open_pct
        if ch is not None:
            if ch > 0.1:
                up += 1
            elif ch < -0.1:
                down += 1
        alert_count += len(t.raw_metrics_compact.latest_alerts)
    return (
        f"Universe {len(tickers)} tickers: {up} up, {down} down from open; "
        f"{alert_count} active alerts; session={tickers[0].session_phase}"
    )


def _filter_bot_trades(trades: list[dict], secid: str) -> list[dict]:
    out = []
    for t in trades:
        ticker = (t.get("ticker") or t.get("secid") or "").upper()
        if ticker == secid.upper():
            out.append(
                {
                    "action": t.get("action") or t.get("side"),
                    "quantity": t.get("quantity"),
                    "ts": t.get("ts"),
                    "status": t.get("status"),
                }
            )
    return out[:5]


def _summarize_price_action(features: dict, price: float | None) -> str:
    parts = []
    if price:
        parts.append(f"last={price:.2f}")
    for label, key in (
        ("from_open", "intraday_return_from_open"),
        ("15m", "return_3_bar"),
        ("60m", "return_12_bar"),
    ):
        v = _pct(features.get(key))
        if v is not None:
            parts.append(f"{label}={v:+.2f}%")
    rsi = _float(features.get("rsi14"))
    if rsi is not None:
        parts.append(f"RSI={rsi:.0f}")
    return "; ".join(parts) or "Insufficient price data"


def _summarize_candles(features: dict) -> str:
    parts = []
    ema = features.get("ema_9_above_21")
    if ema is not None:
        parts.append("EMA9>EMA21" if ema else "EMA9<EMA21")
    if features.get("close_above_ema21"):
        parts.append("price above EMA21")
    atr = _float(features.get("atr_intraday") or features.get("atr_5m"))
    if atr:
        parts.append(f"ATR~{atr:.2f}")
    return "; ".join(parts) or "No candle summary"


def _format_bar_row(row: list | tuple) -> str:
    if len(row) >= 6:
        return (
            f"{str(row[0])[-16:]} O/H/L/C {float(row[1]):.1f}/{float(row[2]):.1f}/"
            f"{float(row[3]):.1f}/{float(row[4]):.1f} V={float(row[5]):.0f}"
        )
    if len(row) >= 2:
        return f"{str(row[0])[-16:]} C={float(row[1]):.1f}"
    return ""


def _build_timeframe_views(payload: dict) -> list[TimeframeView]:
    if not payload:
        return []
    from prompt_framework.bars_config import bars_for_interval

    timeframes = payload.get("timeframes") or {}
    bars_compact = payload.get("bars_compact") or {}
    allowed = set(getattr(config, "AGENT_TIMEFRAMES", ["5m", "10m", "1h", "1d"]))
    bars_map = getattr(config, "AGENT_BARS_BY_TIMEFRAME", {})
    default_bars = getattr(config, "AGENT_BARS_PER_TIMEFRAME", 12)
    views: list[TimeframeView] = []
    for interval in allowed:
        tf = timeframes.get(interval)
        if not tf:
            continue
        trend = str(tf.get("trend") or "range")
        parts = [f"{interval} trend={trend}"]
        for key in ("return_1_bar_pct", "return_3_bars_pct", "rsi14"):
            val = _float(tf.get(key))
            if val is not None:
                parts.append(f"{key.replace('_pct', '')}={val:.2f}")
        bar_rows = bars_compact.get(interval) or []
        max_bars = bars_for_interval(interval, bars_map, default=default_bars)
        last_bars: list[str] = []
        for row in bar_rows[-max_bars:]:
            if isinstance(row, (list, tuple)):
                formatted = _format_bar_row(row)
                if formatted:
                    last_bars.append(formatted)
        views.append(
            TimeframeView(
                interval=interval,
                trend_label=trend,
                summary="; ".join(parts),
                key_levels={
                    "ema9": _float(tf.get("ema9")),
                    "ema21": _float(tf.get("ema21")),
                    "atr": _float(tf.get("atr")),
                },
                last_bars=last_bars,
            )
        )
    return views


def _summarize_timeframe_views(views: list[TimeframeView]) -> str:
    if not views:
        return ""
    return " | ".join(v.summary for v in views if v.summary)


def _summarize_market_relative(features: dict, market_context: dict | None) -> str:
    ret = _float(features.get("intraday_return_from_open") or features.get("return_1_bar"))
    if ret is None:
        return ""
    ticker_pct = _pct(ret)
    if ticker_pct is None:
        return ""
    avg = _float((market_context or {}).get("universe_avg_return_pct"))
    if avg is not None:
        return f"ticker {ticker_pct:+.2f}% vs universe avg {avg:+.2f}%"
    return f"intraday vs open {ticker_pct:+.2f}%"


def _summarize_volume_flow(features: dict, raw: RawMetricsCompact | None = None) -> str:
    parts = []
    vz = _float(features.get("volume_zscore"))
    if vz is not None:
        parts.append(f"vol_z={vz:.1f}")
    br = _float(features.get("buy_volume_ratio"))
    sr = _float(features.get("sell_volume_ratio"))
    if br is not None and sr is not None:
        parts.append(f"buy/sell flow {br:.0%}/{sr:.0%}")
    disb = _float(features.get("disb"))
    if disb is not None:
        parts.append(f"DISB={disb:.2f}")
    if raw is not None:
        if raw.giga_momentum_total_rank is not None:
            parts.append(f"giga_rank={raw.giga_momentum_total_rank}")
        if raw.giga_momentum_percentile is not None:
            parts.append(f"giga_pct={raw.giga_momentum_percentile:.2f}")
        if raw.giga_imbalance_vol_median is not None:
            parts.append(f"imb_vol_med={raw.giga_imbalance_vol_median:.3f}")
    return "; ".join(parts) or "Volume data limited"


def _summarize_orderbook(features: dict) -> str:
    parts = []
    sp = _float(features.get("spread_bbo_bps") or features.get("bid_offer_spread"))
    if sp is not None:
        parts.append(f"spread_bbo={sp:.1f}bps")
    live_sp = _float(features.get("live_spread_bps"))
    if live_sp is not None:
        parts.append(f"live_spread={live_sp:.1f}bps")
    liq = _float(features.get("liquidity_score") or features.get("liquidity_val_b"))
    if liq is not None:
        parts.append(f"liquidity={liq:.2f}")
    imb = _float(features.get("orderbook_imbalance") or features.get("live_book_imbalance"))
    if imb is not None:
        side = "bid-heavy" if imb > 0.05 else "offer-heavy" if imb < -0.05 else "balanced"
        parts.append(f"book {side} ({imb:+.2f})")
    if features.get("large_trade_burst"):
        parts.append("large_trade_burst=yes")
    return "; ".join(parts) or "Orderbook data limited"


def _summarize_alerts(alerts: list) -> str:
    if not alerts:
        return "No recent alerts"
    msgs = []
    for a in alerts[:3]:
        if isinstance(a, dict):
            msgs.append(str(a.get("alert_type") or a.get("type") or "")[:60])
        else:
            msgs.append(str(a)[:60])
    return "; ".join(m for m in msgs if m) or "No recent alerts"


def _format_mega_alert_time(iso_ts: str) -> str:
    if not iso_ts:
        return "??:??"
    try:
        dt = datetime.fromisoformat(iso_ts.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=MSK)
        return dt.astimezone(MSK).strftime("%H:%M")
    except Exception:
        return iso_ts[:16]


def _resolve_accumulated_mega_alerts(
    secid: str,
    *,
    wake_payload: dict | None = None,
) -> tuple[list[AccumulatedMegaAlert], str]:
    raw_items: list[dict] = []
    if wake_payload and wake_payload.get("accumulated_mega_alerts"):
        raw_items = list(wake_payload["accumulated_mega_alerts"])
    elif config.MEGA_ALERT_ATTACH_ON_WAKE:
        try:
            from alerting.store import AlertStore

            store = AlertStore()
            pending = store.get_pending_mega_alerts(secid)
            raw_items = store.mega_alert_records_to_payload(pending)
        except Exception:
            raw_items = []

    accumulated: list[AccumulatedMegaAlert] = []
    parts: list[str] = []
    for item in raw_items[: config.MEGA_ALERT_BUFFER_MAX_PER_TICKER]:
        atype = str(item.get("alert_type") or "")
        bar_ts = str(item.get("bar_ts") or "")
        detected_at = str(item.get("detected_at") or "")
        tier = str(item.get("tier") or "buffer")
        accumulated.append(
            AccumulatedMegaAlert(
                alert_type=atype,
                bar_ts=bar_ts,
                detected_at=detected_at,
                tier=tier,
                replan_epoch=item.get("replan_epoch"),
            )
        )
        parts.append(f"{_format_mega_alert_time(detected_at)} {atype}")

    if not accumulated:
        return [], "No accumulated MegaAlerts since replan"
    epoch = wake_payload.get("replan_epoch") if wake_payload else None
    if epoch is None and accumulated:
        epoch = accumulated[0].replan_epoch
    suffix = f" (epoch {epoch}, {len(accumulated)} events)" if epoch is not None else ""
    return accumulated, "; ".join(parts) + suffix


def _resolve_wake_intent_context(
    secid: str,
    *,
    wake_payload: dict | None = None,
) -> tuple[str, AlertIntentBrief | None, AlertIntentBrief | None]:
    wake_intent = parse_intent_brief(
        (wake_payload or {}).get("alert_intent") if wake_payload else None
    )
    sticky: AlertIntentBrief | None = None
    if wake_payload and wake_payload.get("sticky_thesis"):
        sticky = parse_intent_brief(wake_payload.get("sticky_thesis"))
    if sticky is None:
        try:
            from alerting.store import AlertStore

            sticky = AlertStore().get_sticky_thesis(secid)
        except Exception:
            sticky = None
    wake_ctx = format_wake_trigger_context(
        event_type=str((wake_payload or {}).get("event_type") or ""),
        alert_type=str((wake_payload or {}).get("alert_type") or ""),
        trigger_reason=str((wake_payload or {}).get("reason") or ""),
        wake_intent=wake_intent,
        sticky=sticky,
    )
    if not wake_payload and not wake_intent and not sticky:
        return "No wake context (scheduled or polling cycle)", None, sticky
    return wake_ctx, wake_intent, sticky


def _summarize_hi2(hi2: dict) -> str:
    if not hi2:
        return "No HI2 data"
    normalized = _normalize_hi2(hi2)
    parts = []
    for k in HI2_DISPLAY_KEYS:
        v = normalized.get(k)
        if v is not None:
            parts.append(f"{k}={v:.0f}")
    risk = feat_hi2_risk(hi2, normalized)
    if risk:
        parts.append(f"risk={risk}")
    return "; ".join(parts) or "HI2 available"


def feat_hi2_risk(hi2: dict, normalized: dict | None = None) -> str | None:
    norm = normalized or _normalize_hi2(hi2)
    risk = hi2.get("hi2_risk_level")
    if isinstance(risk, str):
        return risk
    if norm.get("hi2_risk_level"):
        return str(norm["hi2_risk_level"])
    for v in (norm.get("hhi_active_buy"), norm.get("hhi_active_sell"), norm.get("hhi_volume")):
        if v is not None and float(v) > 2500:
            return "high"
        if v is not None and float(v) > 1500:
            return "medium"
    return None


def _summarize_news(recent_news: list[dict], news_signal: dict | None) -> str:
    lines = []
    if news_signal:
        sig = news_signal.get("signal", "NEUTRAL")
        conf = news_signal.get("confidence", 0)
        posts = news_signal.get("posts_count", 0)
        lines.append(f"Aggregate: {sig}, conf={conf}, posts={posts}")
    for item in recent_news[:3]:
        summary = (item.get("final_llm_summary") or item.get("excerpt") or "")[:200]
        if summary:
            lines.append(wrap_external_data(summary, "news_item"))
    if not lines:
        return wrap_external_data("", "news_summary")
    return "\n".join(lines)


def _marketdata_stale(marketdata: dict) -> bool:
    if not marketdata:
        return True
    upd = marketdata.get("UPDATETIME") or marketdata.get("updated_at")
    if not upd:
        return False
    try:
        from orchestration.staleness import _parse_ts

        ts = _parse_ts(upd)
        if ts:
            age = (datetime.now(timezone.utc) - ts).total_seconds()
            return age > config.MOEX_MARKETDATA_MAX_STALENESS_SECONDS
    except Exception:
        pass
    return False


def _float(val: Any) -> float | None:
    if val is None:
        return None
    try:
        f = float(val)
        if f != f:
            return None
        return f
    except (TypeError, ValueError):
        return None


def _int(val: Any) -> int | None:
    if val is None:
        return None
    try:
        return int(val)
    except (TypeError, ValueError):
        return None


def _pct(val: Any) -> float | None:
    f = _float(val)
    if f is None:
        return None
    if abs(f) < 3:
        return round(f * 100, 2)
    return round(f, 2)
