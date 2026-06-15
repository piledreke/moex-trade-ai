"""
MoexTrade AI — Configuration via environment variables.
Secrets must NOT be committed; use .env locally.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Tuple

from pydantic import AliasChoices, Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Secrets
    arena_token: str = Field(default="", alias="ARENA_TOKEN")
    polza_api_key: str = Field(
        default="",
        validation_alias=AliasChoices("POLZA_API_KEY_TRADER", "POLZA_API_KEY"),
    )

    # ArenaGo
    arena_base_url: str = Field(
        default="https://arenago.ru/api", alias="ARENA_BASE_URL"
    )
    bot_name: str = Field(default="Байкальск", alias="BOT_NAME")

    # Polza AI
    polza_base_url: str = Field(
        default="https://polza.ai/api/v1", alias="POLZA_BASE_URL"
    )
    polza_timeout_sec: float = Field(
        default=210.0,
        validation_alias=AliasChoices("POLZA_TIMEOUT_SEC", "POLZA_TIMEOUT"),
    )
    polza_fallback_models: str = Field(
        default="qwen/qwen3.6-flash,qwen/qwen3.6-35b-a3b,deepseek/deepseek-v4-flash",
        alias="POLZA_FALLBACK_MODELS",
    )
    polza_enable_model_fallback: bool = Field(
        default=True, alias="POLZA_ENABLE_MODEL_FALLBACK"
    )
    news_model: str = Field(
        default="deepseek/deepseek-v4-flash", alias="NEWS_MODEL"
    )
    news_polza_text_model: str = Field(
        default="deepseek/deepseek-v4-flash", alias="NEWS_POLZA_TEXT_MODEL"
    )
    news_polza_fallback_models: str = Field(
        default="deepseek/deepseek-v4-flash,qwen/qwen3.6-flash",
        alias="NEWS_POLZA_FALLBACK_MODELS",
    )
    trading_llm_model: str = Field(
        default="deepseek/deepseek-v4-flash", alias="TRADING_LLM_MODEL"
    )
    ticker_analyst_model: str = Field(default="", alias="TICKER_ANALYST_MODEL")
    alert_planner_model: str = Field(default="", alias="ALERT_PLANNER_MODEL")
    portfolio_manager_model: str = Field(default="", alias="PORTFOLIO_MANAGER_MODEL")
    news_model_temperature: float = Field(default=0.3, alias="NEWS_MODEL_TEMPERATURE")
    news_model_max_tokens: int = Field(default=1024, alias="NEWS_MODEL_MAX_TOKENS")
    trading_model_temperature: float = Field(
        default=0.2, alias="TRADING_MODEL_TEMPERATURE"
    )
    trading_model_max_tokens: int = Field(
        default=4096, alias="TRADING_MODEL_MAX_TOKENS"
    )

    # LLM framework
    enable_llm: bool = Field(default=True, alias="ENABLE_LLM")
    llm_strict_json: bool = Field(default=True, alias="LLM_STRICT_JSON")
    llm_max_retries: int = Field(default=2, alias="LLM_MAX_RETRIES")
    llm_timeout_seconds: float = Field(
        default=210.0,
        validation_alias=AliasChoices("LLM_TIMEOUT_SECONDS", "LLM_TIMEOUT"),
    )
    llm_temperature: float = Field(default=0.2, alias="LLM_TEMPERATURE")
    llm_log_calls: bool = Field(default=True, alias="LLM_LOG_CALLS")
    llm_use_for_borderline_only: bool = Field(
        default=False, alias="LLM_USE_FOR_BORDERLINE_ONLY"
    )
    prompt_registry_path: str = Field(
        default="",
        alias="PROMPT_REGISTRY_PATH",
    )

    # External services
    telegram_news_base_url: str = Field(
        default="http://localhost:8090", alias="TELEGRAM_NEWS_BASE_URL"
    )
    tech_advisor_base_url: str = Field(
        default="http://localhost:8080", alias="TECH_ADVISOR_BASE_URL"
    )
    tech_advisor_timeout: float = Field(default=25.0, alias="TECH_ADVISOR_TIMEOUT")

    # Universe (comma-separated override allowed)
    tickers: str = Field(
        default=(
            "LKOH,SBER,ROSN,GAZP,VTBR,YDEX,PLZL,T,NVTK,X5,GMKN,MGNT,ALRS,AFLT,"
            "CHMF,NLMK,MOEX,SNGSP,MTSS,PIKK"
        ),
        alias="TICKERS",
    )

    # Schedule
    trade_session_start: str = Field(default="10:00", alias="TRADE_SESSION_START")
    trade_session_end: str = Field(default="18:40", alias="TRADE_SESSION_END")
    trading_days: str = Field(default="0,1,2,3,4", alias="TRADING_DAYS")
    cycle_interval_minutes: int = Field(default=5, alias="CYCLE_INTERVAL_MINUTES")
    news_lookback_hours: int = Field(default=3, alias="NEWS_LOOKBACK_HOURS")

    # Capital & risk
    initial_capital_rub: float = Field(default=1_000_000.0, alias="INITIAL_CAPITAL_RUB")
    max_position_pct: float = Field(default=0.10, alias="MAX_POSITION_PCT")
    max_single_order_pct: float = Field(default=0.12, alias="MAX_SINGLE_ORDER_PCT")
    min_cash_pct: float = Field(default=0.05, alias="MIN_CASH_PCT")
    max_open_positions: int = Field(default=8, alias="MAX_OPEN_POSITIONS")
    enable_short_trading: bool = Field(default=False, alias="ENABLE_SHORT_TRADING")
    max_short_position_pct: float = Field(
        default=0.0, alias="MAX_SHORT_POSITION_PCT"
    )
    max_open_short_positions: int = Field(default=0, alias="MAX_OPEN_SHORT_POSITIONS")
    soft_daily_trade_limit: int = Field(default=120, alias="SOFT_DAILY_TRADE_LIMIT")
    hard_daily_trade_limit: int = Field(default=200, alias="HARD_DAILY_TRADE_LIMIT")
    reserved_exit_trades: int = Field(default=30, alias="RESERVED_EXIT_TRADES")
    buy_cooldown_minutes: int = Field(default=30, alias="BUY_COOLDOWN_MINUTES")
    sell_cooldown_minutes: int = Field(default=15, alias="SELL_COOLDOWN_MINUTES")
    same_ticker_max_trades_per_day: int = Field(
        default=6, alias="SAME_TICKER_MAX_TRADES_PER_DAY"
    )
    min_confidence_buy: float = Field(default=0.55, alias="MIN_CONFIDENCE_BUY")
    min_news_confidence: float = Field(default=0.55, alias="MIN_NEWS_CONFIDENCE")
    min_tech_confidence: float = Field(default=0.55, alias="MIN_TECH_CONFIDENCE")
    max_trades_per_cycle: int = Field(default=3, alias="MAX_TRADES_PER_CYCLE")
    min_order_cash_rub: float = Field(default=100_000.0, alias="MIN_ORDER_CASH_RUB")
    max_loss_threshold: float = Field(default=0.05, alias="MAX_LOSS_THRESHOLD")
    profit_target_threshold: float = Field(default=0.10, alias="PROFIT_TARGET_THRESHOLD")
    allow_technical_only_buys: bool = Field(
        default=False, alias="ALLOW_TECHNICAL_ONLY_BUYS"
    )
    enable_technical_only_buys: bool = Field(
        default=False, alias="ENABLE_TECHNICAL_ONLY_BUYS"
    )
    enable_universe_scan: bool = Field(default=True, alias="ENABLE_UNIVERSE_SCAN")
    enable_portfolio_rotation: bool = Field(
        default=True, alias="ENABLE_PORTFOLIO_ROTATION"
    )
    universe_scan_interval_minutes: int = Field(
        default=5, alias="UNIVERSE_SCAN_INTERVAL_MINUTES"
    )
    rotation_scan_interval_minutes: int = Field(
        default=20, alias="ROTATION_SCAN_INTERVAL_MINUTES"
    )
    position_review_interval_minutes: int = Field(
        default=5, alias="POSITION_REVIEW_INTERVAL_MINUTES"
    )
    max_buy_candidates_per_scan: int = Field(
        default=5, alias="MAX_BUY_CANDIDATES_PER_SCAN"
    )
    max_exit_candidates_per_scan: int = Field(
        default=5, alias="MAX_EXIT_CANDIDATES_PER_SCAN"
    )
    min_rotation_score_gap: float = Field(
        default=25.0, alias="MIN_ROTATION_SCORE_GAP"
    )
    min_buy_score_with_news: float = Field(
        default=70.0, alias="MIN_BUY_SCORE_WITH_NEWS"
    )
    min_buy_score_for_tech_only: float = Field(
        default=82.0, alias="MIN_BUY_SCORE_FOR_TECH_ONLY"
    )
    negative_news_tech_override_score: float = Field(
        default=85.0,
        alias="NEGATIVE_NEWS_TECH_OVERRIDE_SCORE",
        description="Allow shortlist despite negative news when technical_score is at least this.",
    )
    news_max_staleness_seconds: int = Field(
        default=900, alias="NEWS_MAX_STALENESS_SECONDS"
    )
    tech_max_staleness_seconds: int = Field(
        default=420, alias="TECH_MAX_STALENESS_SECONDS"
    )
    moex_marketdata_max_staleness_seconds: int = Field(
        default=120, alias="MOEX_MARKETDATA_MAX_STALENESS_SECONDS"
    )
    default_order_cash_rub: float = Field(
        default=100_000.0, alias="DEFAULT_ORDER_CASH_RUB"
    )

    # MOEX market schedule (MSK): agent trades only inside session
    market_schedule_enabled: bool = Field(default=True, alias="MARKET_SCHEDULE_ENABLED")
    market_weekday_open: str = Field(default="07:00", alias="MARKET_WEEKDAY_OPEN")
    market_weekday_close: str = Field(default="23:50", alias="MARKET_WEEKDAY_CLOSE")
    market_short_open: str = Field(default="10:00", alias="MARKET_SHORT_OPEN")
    market_short_close: str = Field(default="19:00", alias="MARKET_SHORT_CLOSE")
    agent_preopen_minutes: int = Field(default=5, alias="AGENT_PREOPEN_MINUTES")
    agent_stop_before_close_minutes: int = Field(
        default=60, alias="AGENT_STOP_BEFORE_CLOSE_MINUTES"
    )
    market_schedule_use_calendar: bool = Field(
        default=True, alias="MARKET_SCHEDULE_USE_CALENDAR"
    )

    # Entry gates & market regime (aligned with Moex backtest policy)
    entry_gates_enabled: bool = Field(default=True, alias="ENTRY_GATES_ENABLED")
    entry_window_start: str = Field(default="11:30", alias="ENTRY_WINDOW_START")
    entry_window_end: str = Field(default="22:00", alias="ENTRY_WINDOW_END")
    entry_blackout_end: str = Field(default="11:30", alias="ENTRY_BLACKOUT_END")
    market_regime_enabled: bool = Field(default=True, alias="MARKET_REGIME_ENABLED")
    market_regime_score_bonus: float = Field(
        default=5.0, alias="MARKET_REGIME_SCORE_BONUS"
    )
    market_regime_min_trend: float = Field(
        default=14.0, alias="MARKET_REGIME_MIN_TREND"
    )
    market_regime_breadth_bear: float = Field(
        default=0.60, alias="MARKET_REGIME_BREADTH_BEAR"
    )
    market_regime_avg_score_bear: float = Field(
        default=48.0, alias="MARKET_REGIME_AVG_SCORE_BEAR"
    )
    market_regime_block_longs: bool = Field(
        default=False, alias="MARKET_REGIME_BLOCK_LONGS"
    )
    max_new_buy_entries_per_day: int = Field(
        default=3, alias="MAX_NEW_BUY_ENTRIES_PER_DAY"
    )

    # GigaPack-derived filters (daily microstructure)
    enable_giga_momentum_veto: bool = Field(
        default=True, alias="ENABLE_GIGA_MOMENTUM_VETO"
    )
    giga_momentum_veto_bottom_pct: float = Field(
        default=0.20, alias="GIGA_MOMENTUM_VETO_BOTTOM_PCT"
    )
    giga_spread_q80_max: float = Field(
        default=10.0, alias="GIGA_SPREAD_Q80_MAX"
    )

    # Agentic decision mode
    enable_agentic_decisions: bool = Field(
        default=True, alias="ENABLE_AGENTIC_DECISIONS"
    )
    agentic_use_ticker_agents: bool = Field(
        default=True, alias="AGENTIC_USE_TICKER_AGENTS"
    )
    agentic_use_portfolio_manager: bool = Field(
        default=True, alias="AGENTIC_USE_PORTFOLIO_MANAGER"
    )
    max_single_order_cash_rub: float = Field(
        default=0.0,
        alias="MAX_SINGLE_ORDER_CASH_RUB",
        description="Hard cap in RUB; 0 = use MAX_SINGLE_ORDER_PCT only.",
    )
    default_probe_order_cash_rub: float = Field(
        default=100_000.0, alias="DEFAULT_PROBE_ORDER_CASH_RUB"
    )
    default_normal_order_cash_rub: float = Field(
        default=150_000.0, alias="DEFAULT_NORMAL_ORDER_CASH_RUB"
    )
    default_strong_order_cash_rub: float = Field(
        default=150_000.0, alias="DEFAULT_STRONG_ORDER_CASH_RUB"
    )
    llm_max_tokens: int = Field(default=3000, alias="LLM_MAX_TOKENS")
    agentic_require_valid_json: bool = Field(
        default=True, alias="AGENTIC_REQUIRE_VALID_JSON"
    )
    agentic_fallback_on_llm_error: bool = Field(
        default=True, alias="AGENTIC_FALLBACK_ON_LLM_ERROR"
    )
    agentic_ticker_concurrency: int = Field(
        default=5, alias="AGENTIC_TICKER_CONCURRENCY"
    )
    agentic_prefilter_enabled: bool = Field(
        default=True, alias="AGENTIC_PREFILTER_ENABLED"
    )
    agent_timeframes_raw: str = Field(
        default="5m,10m,1h,4h,1d", alias="AGENT_TIMEFRAMES"
    )
    agent_bars_per_timeframe: int = Field(default=12, alias="AGENT_BARS_PER_TIMEFRAME")
    agent_bars_by_timeframe_raw: str = Field(
        default="5m:48,10m:78,1h:120,4h:140,1d:30",
        alias="AGENT_BARS_BY_TIMEFRAME",
    )
    agent_bars_full_tail: int = Field(default=12, alias="AGENT_BARS_FULL_TAIL")
    agent_use_live_features: bool = Field(default=True, alias="AGENT_USE_LIVE_FEATURES")

    # Event-driven alerting
    enable_event_driven_trading: bool = Field(
        default=False, alias="ENABLE_EVENT_DRIVEN_TRADING"
    )
    enable_alert_planner: bool = Field(default=True, alias="ENABLE_ALERT_PLANNER")
    enable_alert_watcher: bool = Field(default=True, alias="ENABLE_ALERT_WATCHER")
    alert_watch_interval_seconds: int = Field(
        default=20, alias="ALERT_WATCH_INTERVAL_SECONDS"
    )
    alert_replan_interval_minutes: int = Field(
        default=30, alias="ALERT_REPLAN_INTERVAL_MINUTES"
    )
    alert_replan_fast_interval_minutes: int = Field(
        default=15, alias="ALERT_REPLAN_FAST_INTERVAL_MINUTES"
    )
    alert_replan_slow_interval_minutes: int = Field(
        default=60, alias="ALERT_REPLAN_SLOW_INTERVAL_MINUTES"
    )
    alert_trigger_cooldown_minutes: int = Field(
        default=10, alias="ALERT_TRIGGER_COOLDOWN_MINUTES"
    )
    alert_default_ttl_minutes: int = Field(
        default=90, alias="ALERT_DEFAULT_TTL_MINUTES"
    )
    max_active_alerts_per_ticker: int = Field(
        default=3, alias="MAX_ACTIVE_ALERTS_PER_TICKER"
    )
    max_price_entry_defers: int = Field(
        default=8, alias="MAX_PRICE_ENTRY_DEFERS"
    )
    enable_cash_deployment: bool = Field(
        default=False, alias="ENABLE_CASH_DEPLOYMENT"
    )
    cash_deploy_buffer: float = Field(default=0.02, alias="CASH_DEPLOY_BUFFER")
    cash_deploy_universe_raw: str = Field(
        default="SBER,LKOH,GAZP", alias="CASH_DEPLOY_UNIVERSE"
    )
    high_idle_cash_pct: float = Field(default=0.07, alias="HIGH_IDLE_CASH_PCT")
    high_idle_cash_wake_seconds: int = Field(
        default=90, alias="HIGH_IDLE_CASH_WAKE_SECONDS"
    )
    enable_agent_state_checkpoint: bool = Field(
        default=True, alias="ENABLE_AGENT_STATE_CHECKPOINT"
    )
    memory_decay_lambda_per_day: float = Field(
        default=0.23, alias="MEMORY_DECAY_LAMBDA_PER_DAY"
    )
    memory_strength_archive_threshold: float = Field(
        default=0.15, alias="MEMORY_STRENGTH_ARCHIVE_THRESHOLD"
    )
    max_wake_events_per_cycle: int = Field(
        default=5, alias="MAX_WAKE_EVENTS_PER_CYCLE"
    )
    wake_event_poll_interval_seconds: int = Field(
        default=5, alias="WAKE_EVENT_POLL_INTERVAL_SECONDS"
    )
    scheduled_review_interval_minutes: int = Field(
        default=45, alias="SCHEDULED_REVIEW_INTERVAL_MINUTES"
    )
    super_news_min_confidence: float = Field(
        default=0.85, alias="SUPER_NEWS_MIN_CONFIDENCE"
    )
    super_news_min_posts: int = Field(default=3, alias="SUPER_NEWS_MIN_POSTS")
    news_signal_dominance_ratio: float = Field(
        default=2.0, alias="NEWS_SIGNAL_DOMINANCE_RATIO"
    )
    news_min_signal_confidence: float = Field(
        default=0.55, alias="NEWS_MIN_SIGNAL_CONFIDENCE"
    )
    spread_normalized_max_bps: float = Field(
        default=25.0, alias="SPREAD_NORMALIZED_MAX_BPS"
    )
    volume_confirmation_zscore: float = Field(
        default=1.5, alias="VOLUME_CONFIRMATION_ZSCORE"
    )
    mega_alert_tier1_immediate_wake: bool = Field(
        default=True, alias="MEGA_ALERT_TIER1_IMMEDIATE_WAKE"
    )
    mega_alert_buffer_max_per_ticker: int = Field(
        default=20, alias="MEGA_ALERT_BUFFER_MAX_PER_TICKER"
    )
    mega_alert_buffer_ttl_hours: int = Field(
        default=6, alias="MEGA_ALERT_BUFFER_TTL_HOURS"
    )
    mega_alert_attach_on_wake: bool = Field(
        default=True, alias="MEGA_ALERT_ATTACH_ON_WAKE"
    )

    # Agent-driven evolution (feature flags — default off)
    enable_agent_scheduler: bool = Field(default=False, alias="ENABLE_AGENT_SCHEDULER")
    enable_next_wake_policy: bool = Field(default=False, alias="ENABLE_NEXT_WAKE_POLICY")
    enable_agent_theses: bool = Field(default=False, alias="ENABLE_AGENT_THESES")
    enable_thesis_guard: bool = Field(default=False, alias="ENABLE_THESIS_GUARD")
    enable_conviction_decay: bool = Field(default=False, alias="ENABLE_CONVICTION_DECAY")
    enable_position_guardian: bool = Field(default=False, alias="ENABLE_POSITION_GUARDIAN")
    enable_market_regime_agent: bool = Field(default=False, alias="ENABLE_MARKET_REGIME_AGENT")
    market_regime_use_llm: bool = Field(default=False, alias="MARKET_REGIME_USE_LLM")
    regime_review_interval_minutes: int = Field(
        default=45, alias="REGIME_REVIEW_INTERVAL_MINUTES"
    )
    enable_agent_journal: bool = Field(default=False, alias="ENABLE_AGENT_JOURNAL")
    enable_cascade_wake_handling: bool = Field(
        default=False, alias="ENABLE_CASCADE_WAKE_HANDLING"
    )
    enable_llm_call_budget: bool = Field(default=False, alias="ENABLE_LLM_CALL_BUDGET")
    skip_portfolio_manager_if_no_actionable: bool = Field(
        default=True, alias="SKIP_PORTFOLIO_MANAGER_IF_NO_ACTIONABLE"
    )
    enable_health_aware_dossier: bool = Field(
        default=False, alias="ENABLE_HEALTH_AWARE_DOSSIER"
    )
    disable_legacy_decision_engine: bool = Field(
        default=False, alias="DISABLE_LEGACY_DECISION_ENGINE"
    )
    safety_max_sleep_minutes: int = Field(default=60, alias="SAFETY_MAX_SLEEP_MINUTES")
    safety_min_sleep_seconds: int = Field(default=30, alias="SAFETY_MIN_SLEEP_SECONDS")
    thesis_decay_review_threshold: float = Field(
        default=0.4, alias="THESIS_DECAY_REVIEW_THRESHOLD"
    )
    thesis_default_valid_minutes: int = Field(
        default=90, alias="THESIS_DEFAULT_VALID_MINUTES"
    )
    thesis_max_valid_minutes: int = Field(default=240, alias="THESIS_MAX_VALID_MINUTES")
    thesis_fresh_minutes: int = Field(default=20, alias="THESIS_FRESH_MINUTES")
    portfolio_manager_batch_window_seconds: int = Field(
        default=15, alias="PORTFOLIO_MANAGER_BATCH_WINDOW_SECONDS"
    )
    cascade_max_tickers_per_cycle: int = Field(
        default=5, alias="CASCADE_MAX_TICKERS_PER_CYCLE"
    )
    llm_call_budget_per_hour: int = Field(default=60, alias="LLM_CALL_BUDGET_PER_HOUR")
    llm_call_budget_hard_limit_per_day: int = Field(
        default=400, alias="LLM_CALL_BUDGET_HARD_LIMIT_PER_DAY"
    )
    journal_short_term_max_per_secid: int = Field(
        default=200, alias="JOURNAL_SHORT_TERM_MAX_PER_SECID"
    )

    # Portfolio exposure (aggressive intraday)
    max_portfolio_exposure_pct: float = Field(
        default=0.80, alias="MAX_PORTFOLIO_EXPOSURE_PCT"
    )
    same_ticker_revenge_cooldown_minutes: int = Field(
        default=60, alias="SAME_TICKER_REVENGE_COOLDOWN_MINUTES"
    )
    scheduler_default_next_wake_minutes: int = Field(
        default=30, alias="SCHEDULER_DEFAULT_NEXT_WAKE_MINUTES"
    )
    allow_fast_path_for_high_urgency: bool = Field(
        default=False, alias="ALLOW_FAST_PATH_FOR_HIGH_URGENCY"
    )
    fast_path_max_tickers: int = Field(default=2, alias="FAST_PATH_MAX_TICKERS")

    # Aggressive intraday master + sub-flags (default off)
    enable_aggressive_intraday: bool = Field(
        default=False, alias="ENABLE_AGGRESSIVE_INTRADAY"
    )
    aggressive_tight_stops: bool = Field(default=False, alias="AGGRESSIVE_TIGHT_STOPS")
    aggressive_fast_path: bool = Field(default=False, alias="AGGRESSIVE_FAST_PATH")
    aggressive_relaxed_cooldowns: bool = Field(
        default=False, alias="AGGRESSIVE_RELAXED_COOLDOWNS"
    )
    aggressive_auto_kill_drawdown: bool = Field(
        default=False, alias="AGGRESSIVE_AUTO_KILL_DRAWDOWN"
    )
    aggressive_deterministic_exits: bool = Field(
        default=False, alias="AGGRESSIVE_DETERMINISTIC_EXITS"
    )

    # Position exit / guardian thresholds (%)
    stop_loss_pct_max_long: float = Field(
        default=1.5, alias="STOP_LOSS_PCT_MAX_LONG"
    )
    stop_loss_pct_max_short: float = Field(
        default=1.2, alias="STOP_LOSS_PCT_MAX_SHORT"
    )
    trailing_activate_pnl_pct: float = Field(
        default=0.8, alias="TRAILING_ACTIVATE_PNL_PCT"
    )
    trailing_distance_pct: float = Field(
        default=0.6, alias="TRAILING_DISTANCE_PCT"
    )
    time_stop_minutes_default: int = Field(
        default=90, alias="TIME_STOP_MINUTES_DEFAULT"
    )
    time_stop_minutes_strong: int = Field(
        default=90, alias="TIME_STOP_MINUTES_STRONG"
    )
    forced_recheck_pnl_pct_up: float = Field(
        default=1.5, alias="FORCED_RECHECK_PNL_PCT_UP"
    )
    forced_recheck_pnl_pct_down: float = Field(
        default=-1.0, alias="FORCED_RECHECK_PNL_PCT_DOWN"
    )
    exit_trim_on_flow_reversal_pnl_pct: float = Field(
        default=0.6, alias="EXIT_TRIM_ON_FLOW_REVERSAL_PNL_PCT"
    )
    exit_trim_stagnation_minutes: int = Field(
        default=10, alias="EXIT_TRIM_STAGNATION_MINUTES"
    )
    exit_hard_loss_pct: float = Field(default=-0.5, alias="EXIT_HARD_LOSS_PCT")
    chase_max_move_pct_5m: float = Field(
        default=1.2, alias="CHASE_MAX_MOVE_PCT_5M"
    )
    add_blocked_if_drawdown_pct: float = Field(
        default=-0.5, alias="ADD_BLOCKED_IF_DRAWDOWN_PCT"
    )

    # Aggressive risk guard
    hard_daily_drawdown_pct: float = Field(
        default=3.0, alias="HARD_DAILY_DRAWDOWN_PCT"
    )
    hard_per_ticker_drawdown_pct: float = Field(
        default=2.0, alias="HARD_PER_TICKER_DRAWDOWN_PCT"
    )
    loss_streak_cooldown_count: int = Field(
        default=5, alias="LOSS_STREAK_COOLDOWN_COUNT"
    )
    loss_streak_cooldown_minutes: int = Field(
        default=30, alias="LOSS_STREAK_COOLDOWN_MINUTES"
    )
    alert_corridor_pct_min: float = Field(
        default=0.15, alias="ALERT_CORRIDOR_PCT_MIN"
    )
    alert_corridor_pct_max: float = Field(
        default=0.5, alias="ALERT_CORRIDOR_PCT_MAX"
    )

    # ArenaGo commission economics (single source of truth)
    arena_commission_pct: float = Field(
        default=0.0005, alias="ARENA_COMMISSION_PCT"
    )
    arena_slippage_buffer_pct: float = Field(
        default=0.0005, alias="ARENA_SLIPPAGE_BUFFER_PCT"
    )
    arena_min_profitable_move_pct: float = Field(
        default=0.0020, alias="ARENA_MIN_PROFITABLE_MOVE_PCT"
    )
    arena_breakeven_buffer_pct: float = Field(
        default=0.0015, alias="ARENA_BREAKEVEN_BUFFER_PCT"
    )
    daily_commission_budget_pct: float = Field(
        default=0.05, alias="DAILY_COMMISSION_BUDGET_PCT"
    )
    per_ticker_commission_budget_pct: float = Field(
        default=0.005, alias="PER_TICKER_COMMISSION_BUDGET_PCT"
    )
    commission_anti_churn_trades_per_hour: int = Field(
        default=8, alias="COMMISSION_ANTI_CHURN_TRADES_PER_HOUR"
    )
    commission_auto_calibration: bool = Field(
        default=True, alias="COMMISSION_AUTO_CALIBRATION"
    )
    min_expected_net_pnl_pct: float = Field(
        default=0.0005, alias="MIN_EXPECTED_NET_PNL_PCT"
    )

    # Modes
    dry_run: bool = Field(default=False, alias="DRY_RUN")
    kill_switch: bool = Field(default=False, alias="KILL_SWITCH")

    # MOEX ISS
    moex_iss_base_url: str = Field(
        default="https://iss.moex.com/iss", alias="MOEX_ISS_BASE_URL"
    )
    moex_iss_batch_prices: bool = Field(
        default=True, alias="MOEX_ISS_BATCH_PRICES"
    )
    moex_iss_cache_ttl_sec: int = Field(
        default=45, alias="MOEX_ISS_CACHE_TTL_SEC"
    )
    moex_iss_request_delay_sec: float = Field(
        default=0.15, alias="MOEX_ISS_REQUEST_DELAY_SEC"
    )
    arena_http_cache_ttl_sec: int = Field(
        default=12, alias="ARENA_HTTP_CACHE_TTL_SEC"
    )
    candle_interval: int = Field(default=60, alias="CANDLE_INTERVAL")
    history_days: int = Field(default=60, alias="HISTORY_DAYS")
    moex_news_rss_url: str = Field(
        default="https://www.moex.com/export/news.aspx?cat=100",
        alias="MOEX_NEWS_RSS_URL",
    )

    # Paths
    log_dir: str = Field(default="logs", alias="LOG_DIR")
    data_dir: str = Field(default="data", alias="DATA_DIR")
    ledger_db_path: str = Field(
        default="data/main_agent.sqlite3", alias="LEDGER_DB_PATH"
    )
    sqlite_journal_mode: str = Field(
        default="WAL",
        alias="SQLITE_JOURNAL_MODE",
        description="WAL on local disk; use DELETE on Docker bind-mounts to avoid I/O errors.",
    )

    @model_validator(mode="after")
    def _merge_feature_flags(self) -> "Settings":
        if self.enable_technical_only_buys:
            object.__setattr__(self, "allow_technical_only_buys", True)
        return self

    @model_validator(mode="after")
    def _validate_order_sizing_limits(self) -> "Settings":
        if self.max_single_order_pct > 0 and self.min_order_cash_rub > 0:
            max_by_pct = self.initial_capital_rub * self.max_single_order_pct
            if self.min_order_cash_rub > max_by_pct:
                raise ValueError(
                    f"MIN_ORDER_CASH_RUB ({self.min_order_cash_rub:.0f}) exceeds "
                    f"INITIAL_CAPITAL_RUB * MAX_SINGLE_ORDER_PCT "
                    f"({max_by_pct:.0f}). Raise MAX_SINGLE_ORDER_PCT or lower MIN_ORDER_CASH_RUB."
                )
        if (
            self.max_single_order_cash_rub > 0
            and self.min_order_cash_rub > self.max_single_order_cash_rub
        ):
            raise ValueError(
                f"MIN_ORDER_CASH_RUB ({self.min_order_cash_rub:.0f}) exceeds "
                f"MAX_SINGLE_ORDER_CASH_RUB ({self.max_single_order_cash_rub:.0f})."
            )
        min_slots = self.min_order_cash_rub * self.max_open_positions
        if min_slots > self.initial_capital_rub:
            raise ValueError(
                f"MIN_ORDER_CASH_RUB * MAX_OPEN_POSITIONS ({min_slots:.0f}) "
                f"exceeds INITIAL_CAPITAL_RUB ({self.initial_capital_rub:.0f})."
            )
        max_deployable = self.initial_capital_rub * (1.0 - self.min_cash_pct)
        if max_deployable < self.min_order_cash_rub:
            raise ValueError(
                f"INITIAL_CAPITAL * (1 - MIN_CASH_PCT) ({max_deployable:.0f}) "
                f"must be >= MIN_ORDER_CASH_RUB ({self.min_order_cash_rub:.0f})."
            )
        if self.hard_daily_trade_limit < (
            self.soft_daily_trade_limit + self.reserved_exit_trades
        ):
            raise ValueError(
                "HARD_DAILY_TRADE_LIMIT must be >= SOFT_DAILY_TRADE_LIMIT + RESERVED_EXIT_TRADES"
            )
        if self.default_strong_order_cash_rub > 150_000:
            raise ValueError("DEFAULT_STRONG_ORDER_CASH_RUB must not exceed 150000")
        if self.min_order_cash_rub > self.default_strong_order_cash_rub:
            raise ValueError("MIN_ORDER_CASH_RUB must be <= DEFAULT_STRONG_ORDER_CASH_RUB")
        return self

    @model_validator(mode="after")
    def _validate_commission_economics(self) -> "Settings":
        rt = self.arena_round_trip_cost_pct
        if self.arena_min_profitable_move_pct < rt + self.arena_slippage_buffer_pct:
            raise ValueError(
                "ARENA_MIN_PROFITABLE_MOVE_PCT must be >= "
                "ARENA_ROUND_TRIP_COST_PCT + ARENA_SLIPPAGE_BUFFER_PCT"
            )
        if self.arena_breakeven_buffer_pct <= rt:
            raise ValueError(
                "ARENA_BREAKEVEN_BUFFER_PCT must be > ARENA_ROUND_TRIP_COST_PCT"
            )
        stop_min = self.stop_loss_pct_min
        if self.stop_loss_pct_max_long < stop_min:
            raise ValueError(
                f"STOP_LOSS_PCT_MAX_LONG must be >= STOP_LOSS_PCT_MIN ({stop_min})"
            )
        if self.stop_loss_pct_max_short < stop_min:
            raise ValueError(
                f"STOP_LOSS_PCT_MAX_SHORT must be >= STOP_LOSS_PCT_MIN ({stop_min})"
            )
        return self

    @model_validator(mode="after")
    def _apply_aggressive_intraday_profile(self) -> "Settings":
        """When ENABLE_AGGRESSIVE_INTRADAY=true, apply tuned defaults unless overridden."""
        if not self.enable_aggressive_intraday:
            return self
        aggressive_overrides = {
            "soft_daily_trade_limit": 120,
            "hard_daily_trade_limit": 180,
            "reserved_exit_trades": 25,
            "max_trades_per_cycle": 6,
            "same_ticker_max_trades_per_day": 10,
            "max_open_positions": 8,
            "max_portfolio_exposure_pct": 0.95,
            "min_cash_pct": 0.05,
            "max_position_pct": 0.12,
            "max_single_order_pct": 0.15,
            "default_probe_order_cash_rub": 100_000.0,
            "default_normal_order_cash_rub": 130_000.0,
            "default_strong_order_cash_rub": 150_000.0,
            "buy_cooldown_minutes": 8,
            "sell_cooldown_minutes": 5,
            "same_ticker_revenge_cooldown_minutes": 20,
            "safety_max_sleep_minutes": 20,
            "safety_min_sleep_seconds": 10,
            "scheduler_default_next_wake_minutes": 10,
            "portfolio_manager_batch_window_seconds": 5,
            "cascade_max_tickers_per_cycle": 8,
            "llm_call_budget_per_hour": 180,
            "llm_call_budget_hard_limit_per_day": 1200,
            "alert_default_ttl_minutes": 30,
            "alert_replan_fast_interval_minutes": 15,
            "max_active_alerts_per_ticker": 5,
            "alert_watch_interval_seconds": 10,
            "alert_trigger_cooldown_minutes": 3,
            "aggressive_tight_stops": True,
            "aggressive_fast_path": True,
            "aggressive_relaxed_cooldowns": True,
            "aggressive_auto_kill_drawdown": True,
            "aggressive_deterministic_exits": True,
            "allow_fast_path_for_high_urgency": True,
            "stop_loss_pct_max_long": 0.9,
            "stop_loss_pct_max_short": 0.7,
            "trailing_activate_pnl_pct": 0.4,
            "trailing_distance_pct": 0.3,
            "time_stop_minutes_default": 30,
            "time_stop_minutes_strong": 45,
            "forced_recheck_pnl_pct_up": 0.6,
            "forced_recheck_pnl_pct_down": -0.4,
            "hard_daily_drawdown_pct": 2.5,
            "hard_per_ticker_drawdown_pct": 1.5,
        }
        for key, val in aggressive_overrides.items():
            object.__setattr__(self, key, val)
        return self

    @property
    def arena_round_trip_cost_pct(self) -> float:
        return self.arena_commission_pct * 2.0

    @property
    def stop_loss_pct_min(self) -> float:
        return self.arena_round_trip_cost_pct * 3.0 * 100.0

    @property
    def take_profit_pct_min(self) -> float:
        return (self.arena_round_trip_cost_pct + self.arena_breakeven_buffer_pct) * 100.0

    @property
    def time_stop_flat_pnl_pct(self) -> float:
        return self.arena_round_trip_cost_pct * 2.0 * 100.0

    @property
    def effective_max_short_position_pct(self) -> float:
        if self.max_short_position_pct > 0:
            return self.max_short_position_pct
        return self.max_position_pct

    @property
    def effective_max_open_short_positions(self) -> int:
        if self.max_open_short_positions > 0:
            return self.max_open_short_positions
        return self.max_open_positions

    @property
    def ticker_list(self) -> list[str]:
        return [t.strip().upper() for t in self.tickers.split(",") if t.strip()]

    @property
    def trading_hours_start(self) -> Tuple[int, int]:
        h, m = self.trade_session_start.split(":")
        return int(h), int(m)

    @property
    def trading_hours_end(self) -> Tuple[int, int]:
        h, m = self.trade_session_end.split(":")
        return int(h), int(m)

    @property
    def trading_days_list(self) -> list[int]:
        return [int(d.strip()) for d in self.trading_days.split(",") if d.strip()]

    @property
    def cash_deploy_universe_list(self) -> list[str]:
        return [
            s.strip().upper()
            for s in self.cash_deploy_universe_raw.split(",")
            if s.strip()
        ]

    @property
    def portfolio_file(self) -> str:
        return f"{self.data_dir}/portfolio.json"

    @property
    def trades_log_file(self) -> str:
        return f"{self.data_dir}/trades_log.json"

    @property
    def log_file(self) -> str:
        return f"{self.log_dir}/moextrade.log"

    @property
    def polza_fallback_model_list(self) -> list[str]:
        from prompt_framework.polza_fallback import parse_model_list

        return parse_model_list(self.polza_fallback_models)

    @property
    def effective_ticker_analyst_model(self) -> str:
        return self.ticker_analyst_model.strip() or self.trading_llm_model

    @property
    def effective_alert_planner_model(self) -> str:
        return self.alert_planner_model.strip() or self.trading_llm_model

    @property
    def effective_portfolio_manager_model(self) -> str:
        return self.portfolio_manager_model.strip() or self.trading_llm_model

    @property
    def agent_bars_by_timeframe(self) -> dict[str, int]:
        from prompt_framework.bars_config import parse_bars_by_timeframe

        return parse_bars_by_timeframe(self.agent_bars_by_timeframe_raw)


@lru_cache
def get_settings() -> Settings:
    return Settings()


# Backward-compatible module-level aliases
_settings = get_settings()

ARENA_TOKEN = _settings.arena_token
POLZA_API_KEY = _settings.polza_api_key
ARENA_BASE_URL = _settings.arena_base_url
BOT_NAME = _settings.bot_name
POLZA_BASE_URL = _settings.polza_base_url
POLZA_TIMEOUT_SEC = _settings.polza_timeout_sec
POLZA_TIMEOUT = _settings.polza_timeout_sec
POLZA_FALLBACK_MODELS = _settings.polza_fallback_models
POLZA_FALLBACK_MODEL_LIST = _settings.polza_fallback_model_list
POLZA_ENABLE_MODEL_FALLBACK = _settings.polza_enable_model_fallback
NEWS_MODEL = _settings.news_model
NEWS_POLZA_TEXT_MODEL = _settings.news_polza_text_model
NEWS_POLZA_FALLBACK_MODELS = _settings.news_polza_fallback_models
TRADING_MODEL = _settings.trading_llm_model
TICKER_ANALYST_MODEL = _settings.effective_ticker_analyst_model
ALERT_PLANNER_MODEL = _settings.effective_alert_planner_model
PORTFOLIO_MANAGER_MODEL = _settings.effective_portfolio_manager_model
NEWS_MODEL_TEMPERATURE = _settings.news_model_temperature
NEWS_MODEL_MAX_TOKENS = _settings.news_model_max_tokens
TRADING_MODEL_TEMPERATURE = _settings.trading_model_temperature
TRADING_MODEL_MAX_TOKENS = _settings.trading_model_max_tokens
ENABLE_LLM = _settings.enable_llm
LLM_STRICT_JSON = _settings.llm_strict_json
LLM_MAX_RETRIES = _settings.llm_max_retries
LLM_TIMEOUT_SECONDS = _settings.llm_timeout_seconds
LLM_TEMPERATURE = _settings.llm_temperature
LLM_LOG_CALLS = _settings.llm_log_calls
LLM_USE_FOR_BORDERLINE_ONLY = _settings.llm_use_for_borderline_only
PROMPT_REGISTRY_PATH = _settings.prompt_registry_path
TELEGRAM_NEWS_BASE_URL = _settings.telegram_news_base_url
TECH_ADVISOR_BASE_URL = _settings.tech_advisor_base_url
TECH_ADVISOR_TIMEOUT = _settings.tech_advisor_timeout
TICKERS = _settings.ticker_list
TRADE_SESSION_START = _settings.trade_session_start
TRADE_SESSION_END = _settings.trade_session_end
TRADING_HOURS_START = _settings.trading_hours_start
TRADING_HOURS_END = _settings.trading_hours_end
TRADING_DAYS = _settings.trading_days_list
CYCLE_INTERVAL_MINUTES = _settings.cycle_interval_minutes
NEWS_LOOKBACK_HOURS = _settings.news_lookback_hours
INITIAL_CAPITAL = _settings.initial_capital_rub
MAX_POSITION_RATIO = _settings.max_position_pct
MAX_POSITION_PCT = _settings.max_position_pct
MAX_SINGLE_ORDER_PCT = _settings.max_single_order_pct
MIN_CASH_RESERVE_RATIO = _settings.min_cash_pct
MIN_CASH_PCT = _settings.min_cash_pct
MAX_OPEN_POSITIONS = _settings.max_open_positions
ENABLE_SHORT_TRADING = _settings.enable_short_trading
MAX_SHORT_POSITION_PCT = _settings.effective_max_short_position_pct
MAX_OPEN_SHORT_POSITIONS = _settings.effective_max_open_short_positions
MAX_DAILY_TRADES = _settings.hard_daily_trade_limit
SOFT_DAILY_TRADE_LIMIT = _settings.soft_daily_trade_limit
HARD_DAILY_TRADE_LIMIT = _settings.hard_daily_trade_limit
RESERVED_EXIT_TRADES = _settings.reserved_exit_trades
BUY_COOLDOWN_MINUTES = _settings.buy_cooldown_minutes
SELL_COOLDOWN_MINUTES = _settings.sell_cooldown_minutes
SAME_TICKER_MAX_TRADES_PER_DAY = _settings.same_ticker_max_trades_per_day
MIN_CONFIDENCE_BUY = _settings.min_confidence_buy
MIN_NEWS_CONFIDENCE = _settings.min_news_confidence
MIN_TECH_CONFIDENCE = _settings.min_tech_confidence
MAX_TRADES_PER_CYCLE = _settings.max_trades_per_cycle
MIN_ORDER_CASH_RUB = _settings.min_order_cash_rub
MAX_LOSS_THRESHOLD = _settings.max_loss_threshold
PROFIT_TARGET_THRESHOLD = _settings.profit_target_threshold
ALLOW_TECHNICAL_ONLY_BUYS = _settings.allow_technical_only_buys
ENABLE_TECHNICAL_ONLY_BUYS = _settings.allow_technical_only_buys
ENABLE_UNIVERSE_SCAN = _settings.enable_universe_scan
ENABLE_PORTFOLIO_ROTATION = _settings.enable_portfolio_rotation
UNIVERSE_SCAN_INTERVAL_MINUTES = _settings.universe_scan_interval_minutes
ROTATION_SCAN_INTERVAL_MINUTES = _settings.rotation_scan_interval_minutes
POSITION_REVIEW_INTERVAL_MINUTES = _settings.position_review_interval_minutes
MAX_BUY_CANDIDATES_PER_SCAN = _settings.max_buy_candidates_per_scan
MAX_EXIT_CANDIDATES_PER_SCAN = _settings.max_exit_candidates_per_scan
MIN_ROTATION_SCORE_GAP = _settings.min_rotation_score_gap
MIN_BUY_SCORE_WITH_NEWS = _settings.min_buy_score_with_news
MIN_BUY_SCORE_FOR_TECH_ONLY = _settings.min_buy_score_for_tech_only
NEGATIVE_NEWS_TECH_OVERRIDE_SCORE = _settings.negative_news_tech_override_score
NEWS_MAX_STALENESS_SECONDS = _settings.news_max_staleness_seconds
TECH_MAX_STALENESS_SECONDS = _settings.tech_max_staleness_seconds
MOEX_MARKETDATA_MAX_STALENESS_SECONDS = _settings.moex_marketdata_max_staleness_seconds
DEFAULT_ORDER_CASH_RUB = _settings.default_order_cash_rub
MARKET_SCHEDULE_ENABLED = _settings.market_schedule_enabled
MARKET_WEEKDAY_OPEN = _settings.market_weekday_open
MARKET_WEEKDAY_CLOSE = _settings.market_weekday_close
MARKET_SHORT_OPEN = _settings.market_short_open
MARKET_SHORT_CLOSE = _settings.market_short_close
AGENT_PREOPEN_MINUTES = _settings.agent_preopen_minutes
AGENT_STOP_BEFORE_CLOSE_MINUTES = _settings.agent_stop_before_close_minutes
MARKET_SCHEDULE_USE_CALENDAR = _settings.market_schedule_use_calendar
ENTRY_GATES_ENABLED = _settings.entry_gates_enabled
ENTRY_WINDOW_START = _settings.entry_window_start
ENTRY_WINDOW_END = _settings.entry_window_end
ENTRY_BLACKOUT_END = _settings.entry_blackout_end
MARKET_REGIME_ENABLED = _settings.market_regime_enabled
MARKET_REGIME_SCORE_BONUS = _settings.market_regime_score_bonus
MARKET_REGIME_MIN_TREND = _settings.market_regime_min_trend
MARKET_REGIME_BREADTH_BEAR = _settings.market_regime_breadth_bear
MARKET_REGIME_AVG_SCORE_BEAR = _settings.market_regime_avg_score_bear
MARKET_REGIME_BLOCK_LONGS = _settings.market_regime_block_longs
MAX_NEW_BUY_ENTRIES_PER_DAY = _settings.max_new_buy_entries_per_day
ENABLE_GIGA_MOMENTUM_VETO = _settings.enable_giga_momentum_veto
GIGA_MOMENTUM_VETO_BOTTOM_PCT = _settings.giga_momentum_veto_bottom_pct
GIGA_SPREAD_Q80_MAX = _settings.giga_spread_q80_max
ENABLE_AGENTIC_DECISIONS = _settings.enable_agentic_decisions
AGENTIC_USE_TICKER_AGENTS = _settings.agentic_use_ticker_agents
AGENTIC_USE_PORTFOLIO_MANAGER = _settings.agentic_use_portfolio_manager
MAX_SINGLE_ORDER_CASH_RUB = _settings.max_single_order_cash_rub
DEFAULT_PROBE_ORDER_CASH_RUB = _settings.default_probe_order_cash_rub
DEFAULT_NORMAL_ORDER_CASH_RUB = _settings.default_normal_order_cash_rub
DEFAULT_STRONG_ORDER_CASH_RUB = _settings.default_strong_order_cash_rub
LLM_MAX_TOKENS = _settings.llm_max_tokens
AGENTIC_REQUIRE_VALID_JSON = _settings.agentic_require_valid_json
AGENTIC_FALLBACK_ON_LLM_ERROR = _settings.agentic_fallback_on_llm_error
AGENTIC_TICKER_CONCURRENCY = _settings.agentic_ticker_concurrency
AGENTIC_PREFILTER_ENABLED = _settings.agentic_prefilter_enabled
AGENT_TIMEFRAMES = [
    s.strip() for s in _settings.agent_timeframes_raw.split(",") if s.strip()
]
AGENT_BARS_PER_TIMEFRAME = _settings.agent_bars_per_timeframe
AGENT_BARS_BY_TIMEFRAME = _settings.agent_bars_by_timeframe
AGENT_BARS_FULL_TAIL = _settings.agent_bars_full_tail
AGENT_USE_LIVE_FEATURES = _settings.agent_use_live_features
ENABLE_EVENT_DRIVEN_TRADING = _settings.enable_event_driven_trading
ENABLE_ALERT_PLANNER = _settings.enable_alert_planner
ENABLE_ALERT_WATCHER = _settings.enable_alert_watcher
ALERT_WATCH_INTERVAL_SECONDS = _settings.alert_watch_interval_seconds
ALERT_REPLAN_INTERVAL_MINUTES = _settings.alert_replan_interval_minutes
ALERT_REPLAN_FAST_INTERVAL_MINUTES = _settings.alert_replan_fast_interval_minutes
ALERT_REPLAN_SLOW_INTERVAL_MINUTES = _settings.alert_replan_slow_interval_minutes
ALERT_TRIGGER_COOLDOWN_MINUTES = _settings.alert_trigger_cooldown_minutes
ALERT_DEFAULT_TTL_MINUTES = _settings.alert_default_ttl_minutes
MAX_ACTIVE_ALERTS_PER_TICKER = _settings.max_active_alerts_per_ticker
MAX_PRICE_ENTRY_DEFERS = _settings.max_price_entry_defers
ENABLE_CASH_DEPLOYMENT = _settings.enable_cash_deployment
CASH_DEPLOY_BUFFER = _settings.cash_deploy_buffer
CASH_DEPLOY_UNIVERSE = _settings.cash_deploy_universe_list
HIGH_IDLE_CASH_PCT = _settings.high_idle_cash_pct
HIGH_IDLE_CASH_WAKE_SECONDS = _settings.high_idle_cash_wake_seconds
ENABLE_AGENT_STATE_CHECKPOINT = _settings.enable_agent_state_checkpoint
MEMORY_DECAY_LAMBDA_PER_DAY = _settings.memory_decay_lambda_per_day
MEMORY_STRENGTH_ARCHIVE_THRESHOLD = _settings.memory_strength_archive_threshold
MAX_WAKE_EVENTS_PER_CYCLE = _settings.max_wake_events_per_cycle
WAKE_EVENT_POLL_INTERVAL_SECONDS = _settings.wake_event_poll_interval_seconds
SCHEDULED_REVIEW_INTERVAL_MINUTES = _settings.scheduled_review_interval_minutes
SUPER_NEWS_MIN_CONFIDENCE = _settings.super_news_min_confidence
SUPER_NEWS_MIN_POSTS = _settings.super_news_min_posts
NEWS_SIGNAL_DOMINANCE_RATIO = _settings.news_signal_dominance_ratio
NEWS_MIN_SIGNAL_CONFIDENCE = _settings.news_min_signal_confidence
SPREAD_NORMALIZED_MAX_BPS = _settings.spread_normalized_max_bps
VOLUME_CONFIRMATION_ZSCORE = _settings.volume_confirmation_zscore
MEGA_ALERT_TIER1_IMMEDIATE_WAKE = _settings.mega_alert_tier1_immediate_wake
MEGA_ALERT_BUFFER_MAX_PER_TICKER = _settings.mega_alert_buffer_max_per_ticker
MEGA_ALERT_BUFFER_TTL_HOURS = _settings.mega_alert_buffer_ttl_hours
MEGA_ALERT_ATTACH_ON_WAKE = _settings.mega_alert_attach_on_wake
ENABLE_AGENT_SCHEDULER = _settings.enable_agent_scheduler
ENABLE_NEXT_WAKE_POLICY = _settings.enable_next_wake_policy
ENABLE_AGENT_THESES = _settings.enable_agent_theses
ENABLE_THESIS_GUARD = _settings.enable_thesis_guard
ENABLE_CONVICTION_DECAY = _settings.enable_conviction_decay
ENABLE_POSITION_GUARDIAN = _settings.enable_position_guardian
ENABLE_MARKET_REGIME_AGENT = _settings.enable_market_regime_agent
MARKET_REGIME_USE_LLM = _settings.market_regime_use_llm
REGIME_REVIEW_INTERVAL_MINUTES = _settings.regime_review_interval_minutes
ENABLE_AGENT_JOURNAL = _settings.enable_agent_journal
ENABLE_CASCADE_WAKE_HANDLING = _settings.enable_cascade_wake_handling
ENABLE_LLM_CALL_BUDGET = _settings.enable_llm_call_budget
SKIP_PORTFOLIO_MANAGER_IF_NO_ACTIONABLE = _settings.skip_portfolio_manager_if_no_actionable
ENABLE_HEALTH_AWARE_DOSSIER = _settings.enable_health_aware_dossier
DISABLE_LEGACY_DECISION_ENGINE = _settings.disable_legacy_decision_engine
SAFETY_MAX_SLEEP_MINUTES = _settings.safety_max_sleep_minutes
SAFETY_MIN_SLEEP_SECONDS = _settings.safety_min_sleep_seconds
THESIS_DECAY_REVIEW_THRESHOLD = _settings.thesis_decay_review_threshold
THESIS_DEFAULT_VALID_MINUTES = _settings.thesis_default_valid_minutes
THESIS_MAX_VALID_MINUTES = _settings.thesis_max_valid_minutes
THESIS_FRESH_MINUTES = _settings.thesis_fresh_minutes
PORTFOLIO_MANAGER_BATCH_WINDOW_SECONDS = _settings.portfolio_manager_batch_window_seconds
CASCADE_MAX_TICKERS_PER_CYCLE = _settings.cascade_max_tickers_per_cycle
LLM_CALL_BUDGET_PER_HOUR = _settings.llm_call_budget_per_hour
LLM_CALL_BUDGET_HARD_LIMIT_PER_DAY = _settings.llm_call_budget_hard_limit_per_day
JOURNAL_SHORT_TERM_MAX_PER_SECID = _settings.journal_short_term_max_per_secid
DRY_RUN = _settings.dry_run
KILL_SWITCH = _settings.kill_switch
MAX_PORTFOLIO_EXPOSURE_PCT = _settings.max_portfolio_exposure_pct
SAME_TICKER_REVENGE_COOLDOWN_MINUTES = _settings.same_ticker_revenge_cooldown_minutes
SCHEDULER_DEFAULT_NEXT_WAKE_MINUTES = _settings.scheduler_default_next_wake_minutes
ALLOW_FAST_PATH_FOR_HIGH_URGENCY = _settings.allow_fast_path_for_high_urgency
FAST_PATH_MAX_TICKERS = _settings.fast_path_max_tickers
ENABLE_AGGRESSIVE_INTRADAY = _settings.enable_aggressive_intraday
AGGRESSIVE_TIGHT_STOPS = _settings.aggressive_tight_stops
AGGRESSIVE_FAST_PATH = _settings.aggressive_fast_path
AGGRESSIVE_RELAXED_COOLDOWNS = _settings.aggressive_relaxed_cooldowns
AGGRESSIVE_AUTO_KILL_DRAWDOWN = _settings.aggressive_auto_kill_drawdown
AGGRESSIVE_DETERMINISTIC_EXITS = _settings.aggressive_deterministic_exits
STOP_LOSS_PCT_MAX_LONG = _settings.stop_loss_pct_max_long
STOP_LOSS_PCT_MAX_SHORT = _settings.stop_loss_pct_max_short
TRAILING_ACTIVATE_PNL_PCT = _settings.trailing_activate_pnl_pct
TRAILING_DISTANCE_PCT = _settings.trailing_distance_pct
TIME_STOP_MINUTES_DEFAULT = _settings.time_stop_minutes_default
TIME_STOP_MINUTES_STRONG = _settings.time_stop_minutes_strong
FORCED_RECHECK_PNL_PCT_UP = _settings.forced_recheck_pnl_pct_up
FORCED_RECHECK_PNL_PCT_DOWN = _settings.forced_recheck_pnl_pct_down
EXIT_TRIM_ON_FLOW_REVERSAL_PNL_PCT = _settings.exit_trim_on_flow_reversal_pnl_pct
EXIT_TRIM_STAGNATION_MINUTES = _settings.exit_trim_stagnation_minutes
EXIT_HARD_LOSS_PCT = _settings.exit_hard_loss_pct
CHASE_MAX_MOVE_PCT_5M = _settings.chase_max_move_pct_5m
ADD_BLOCKED_IF_DRAWDOWN_PCT = _settings.add_blocked_if_drawdown_pct
HARD_DAILY_DRAWDOWN_PCT = _settings.hard_daily_drawdown_pct
HARD_PER_TICKER_DRAWDOWN_PCT = _settings.hard_per_ticker_drawdown_pct
LOSS_STREAK_COOLDOWN_COUNT = _settings.loss_streak_cooldown_count
LOSS_STREAK_COOLDOWN_MINUTES = _settings.loss_streak_cooldown_minutes
ALERT_CORRIDOR_PCT_MIN = _settings.alert_corridor_pct_min
ALERT_CORRIDOR_PCT_MAX = _settings.alert_corridor_pct_max
ARENA_COMMISSION_PCT = _settings.arena_commission_pct
ARENA_ROUND_TRIP_COST_PCT = _settings.arena_round_trip_cost_pct
ARENA_SLIPPAGE_BUFFER_PCT = _settings.arena_slippage_buffer_pct
ARENA_MIN_PROFITABLE_MOVE_PCT = _settings.arena_min_profitable_move_pct
ARENA_BREAKEVEN_BUFFER_PCT = _settings.arena_breakeven_buffer_pct
DAILY_COMMISSION_BUDGET_PCT = _settings.daily_commission_budget_pct
PER_TICKER_COMMISSION_BUDGET_PCT = _settings.per_ticker_commission_budget_pct
COMMISSION_ANTI_CHURN_TRADES_PER_HOUR = _settings.commission_anti_churn_trades_per_hour
COMMISSION_AUTO_CALIBRATION = _settings.commission_auto_calibration
MIN_EXPECTED_NET_PNL_PCT = _settings.min_expected_net_pnl_pct
STOP_LOSS_PCT_MIN = _settings.stop_loss_pct_min
TAKE_PROFIT_PCT_MIN = _settings.take_profit_pct_min
TIME_STOP_FLAT_PNL_PCT = _settings.time_stop_flat_pnl_pct
MOEX_ISS_BASE_URL = _settings.moex_iss_base_url
MOEX_ISS_BATCH_PRICES = _settings.moex_iss_batch_prices
MOEX_ISS_CACHE_TTL_SEC = _settings.moex_iss_cache_ttl_sec
MOEX_ISS_REQUEST_DELAY_SEC = _settings.moex_iss_request_delay_sec
ARENA_HTTP_CACHE_TTL_SEC = _settings.arena_http_cache_ttl_sec
CANDLE_INTERVAL = _settings.candle_interval
HISTORY_DAYS = _settings.history_days
MOEX_NEWS_RSS_URL = _settings.moex_news_rss_url
LOG_DIR = _settings.log_dir
DATA_DIR = _settings.data_dir
LEDGER_DB_PATH = _settings.ledger_db_path
SQLITE_JOURNAL_MODE = (_settings.sqlite_journal_mode or "WAL").upper()
PORTFOLIO_FILE = _settings.portfolio_file
TRADES_LOG_FILE = _settings.trades_log_file
LOG_FILE = _settings.log_file
NEWS_CHECK_INTERVAL_MINUTES = 10
