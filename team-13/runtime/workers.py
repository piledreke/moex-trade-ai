"""Worker definitions for the single-container stack."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional


def _resolve_dir(env_key: str, default_relative: str, base: Path) -> Path:
    raw = os.environ.get(env_key)
    if raw:
        return Path(raw).resolve()
    return (base / default_relative).resolve()


def get_project_paths() -> dict[str, Path]:
    """Resolve trader / news / moex directories (Docker or local siblings)."""
    trader = Path(
        os.environ.get("TRADER_DIR", os.environ.get("TRADER_PROJECT_DIR", "."))
    ).resolve()
    if trader.name == "runtime":
        trader = trader.parent
    base = Path(os.environ.get("PROJECT_ROOT", trader.parent))
    return {
        "trader": trader,
        "news": _resolve_dir("NEWS_DIR", "BraveShamanBot", base),
        "moex": _resolve_dir("MOEX_DIR", "MoexTradingAgent", base),
        "shared": _resolve_dir("SHARED_DIR", "shared", base),
        "data": Path(os.environ.get("DATA_DIR", trader / "data")).resolve(),
    }


@dataclass
class WorkerSpec:
    name: str
    command: list[str]
    cwd: Path
    env: dict[str, str] = field(default_factory=dict)
    health_url: Optional[str] = None
    startup_grace_sec: int = 15
    required_for_trader: bool = False
    requires_preflight: bool = False
    autorestart: bool = True
    max_restarts: int = 50


def build_workers(paths: dict[str, Path], python: str) -> list[WorkerSpec]:
    data = paths["data"]
    data.mkdir(parents=True, exist_ok=True)

    shared_root = paths["shared"]
    prompts_path = shared_root / "prompt_framework" / "prompts"
    shared_env = {
        "PYTHONUNBUFFERED": "1",
        "DATA_DIR": str(data),
        "SHARED_DIR": str(shared_root),
        "PROMPT_REGISTRY_PATH": os.environ.get(
            "PROMPT_REGISTRY_PATH", str(prompts_path)
        ),
    }

    news_env = {
        **shared_env,
        "DB_PATH": str(data / "news_parser.sqlite3"),
        "HTTP_HOST": "0.0.0.0",
        "HTTP_PORT": os.environ.get("NEWS_HTTP_PORT", "8090"),
    }
    news_env.update(_pick_env("TELEGRAM_", "ENABLE_", "NEWS_"))
    news_env.update(_polza_env("news"))
    news_env.update(_pick_polza_shared_only())
    news_env.update(_news_polza_model_env())

    moex_env = {
        **shared_env,
        "DB_PATH": str(data / "tech_agent.sqlite3"),
        "ENABLE_HTTP": "true",
        "HTTP_HOST": "0.0.0.0",
        "HTTP_PORT": os.environ.get("MOEX_HTTP_PORT", "8080"),
        "CURSOR_DEBUG_LOG": str(data / "logs" / "debug-5c2ed3.log"),
        "CURSOR_DEBUG_SESSION": "5c2ed3",
    }
    moex_env.update(
        _pick_env(
            "MOEX_",
            "ALGOPACK_",
            "ARENAGO_",
            "UNIVERSE_LOOKBACK_",
            "BACKFILL_",
            "BUY_SCORE_",
            "HOLD_SCORE_",
            "MIN_CONFIDENCE_BUY",
            "CANDLE_",
            "AGENT_BARS",
            "AGENT_TIMEFRAMES",
            "RAW_CACHE_",
        )
    )
    if os.environ.get("UNIVERSE"):
        moex_env["UNIVERSE"] = os.environ["UNIVERSE"]
    moex_env.update(_polza_env("moex"))
    moex_env.update(_pick_polza_shared_only())
    if os.environ.get("ARENA_TOKEN") and not moex_env.get("ARENAGO_TOKEN"):
        moex_env["ARENAGO_TOKEN"] = os.environ["ARENA_TOKEN"]

    trader_env = {
        **shared_env,
        "TELEGRAM_NEWS_BASE_URL": os.environ.get(
            "TELEGRAM_NEWS_BASE_URL", "http://127.0.0.1:8090"
        ),
        "TECH_ADVISOR_BASE_URL": os.environ.get(
            "TECH_ADVISOR_BASE_URL", "http://127.0.0.1:8080"
        ),
        "LEDGER_DB_PATH": str(data / "main_agent.sqlite3"),
    }
    trader_env.update(_polza_env("trader"))
    trader_env.update(_pick_polza_shared_only())
    trader_env.update(
        _pick_env(
            "ARENA_",
            "BOT_",
            "DRY_",
            "KILL_",
            "MAX_",
            "MIN_",
            "SOFT_",
            "HARD_",
            "BUY_",
            "SELL_",
            "SAME_",
            "TRADE_",
            "NEWS_",
            "INITIAL_",
            "TRADING_",
            "ALLOW_",
            "ENABLE_",
            "AGENT_",
            "AGENTIC_",
            "ALERT_",
            "WAKE_",
            "SCHEDULED_",
            "SUPER_",
            "SPREAD_",
            "VOLUME_",
        )
    )

    api_port = os.environ.get("API_HTTP_PORT", "9000")
    dashboard_port = os.environ.get("DASHBOARD_PORT", "8050")

    return [
        WorkerSpec(
            name="news_worker",
            command=[python, "-m", "app.main", "run"],
            cwd=paths["news"],
            env=news_env,
            health_url=f"http://127.0.0.1:{news_env['HTTP_PORT']}/health",
            startup_grace_sec=30,
            required_for_trader=True,
        ),
        WorkerSpec(
            name="moex_http",
            command=[python, "-m", "app.main", "serve"],
            cwd=paths["moex"],
            env=moex_env,
            health_url=f"http://127.0.0.1:{moex_env['HTTP_PORT']}/health",
            startup_grace_sec=20,
            required_for_trader=True,
        ),
        WorkerSpec(
            name="moex_ingest",
            command=[python, "-m", "app.main", "run"],
            cwd=paths["moex"],
            env={
                **moex_env,
                "ENABLE_HTTP": "false",
                "POLL_INTERVAL_SECONDS": os.environ.get("MOEX_POLL_INTERVAL_SECONDS", "120"),
            },
            health_url=None,
            startup_grace_sec=45,
            required_for_trader=False,
        ),
        WorkerSpec(
            name="alert_watcher_worker",
            command=[python, "-m", "alerting.watcher_main"],
            cwd=paths["trader"],
            env=trader_env,
            health_url=None,
            startup_grace_sec=10,
            required_for_trader=False,
            requires_preflight=True,
        ),
        WorkerSpec(
            name="alert_planner_worker",
            command=[python, "-m", "alerting.planner_main"],
            cwd=paths["trader"],
            env=trader_env,
            health_url=None,
            startup_grace_sec=10,
            required_for_trader=False,
            requires_preflight=True,
        ),
        WorkerSpec(
            name="trader_worker",
            command=[python, "main.py"],
            cwd=paths["trader"],
            env=trader_env,
            startup_grace_sec=10,
            required_for_trader=False,
            requires_preflight=True,
            autorestart=True,
        ),
        WorkerSpec(
            name="api_worker",
            command=[python, "-m", "runtime.api_server"],
            cwd=paths["trader"],
            env={**shared_env, "API_HTTP_PORT": api_port, **trader_env},
            health_url=f"http://127.0.0.1:{api_port}/health",
            startup_grace_sec=5,
        ),
        WorkerSpec(
            name="dashboard_worker",
            command=[python, "dashboard.py"],
            cwd=paths["trader"],
            env={**shared_env, "FLASK_RUN_PORT": dashboard_port, **trader_env},
            health_url=f"http://127.0.0.1:{dashboard_port}/api/portfolio",
            startup_grace_sec=8,
            autorestart=True,
        ),
    ]


def _pick_env(*prefixes: str) -> dict[str, str]:
    out = {}
    for key, val in os.environ.items():
        if any(key.startswith(p) for p in prefixes):
            out[key] = val
    return out


def env_bool(name: str, default: bool = False) -> bool:
    val = os.environ.get(name)
    if val is None:
        return default
    return val.strip().lower() in ("1", "true", "yes", "on", "y", "t")


_POLZA_KEY_BY_WORKER = {
    "news": "POLZA_API_KEY_NEWS",
    "moex": "POLZA_API_KEY_MOEX",
    "trader": "POLZA_API_KEY_TRADER",
}

# Shared Polza settings (models, timeouts) — never copy a global POLZA_API_KEY here.
_POLZA_SHARED_KEYS = (
    "POLZA_BASE_URL",
    "POLZA_TEXT_MODEL",
    "POLZA_VISION_MODEL",
    "POLZA_STT_MODEL",
    "POLZA_MODEL",
    "LLM_MODEL",
    "POLZA_TIMEOUT",
    "POLZA_TIMEOUT_SEC",
    "POLZA_FALLBACK_MODELS",
    "POLZA_ENABLE_MODEL_FALLBACK",
    "POLZA_MAX_RETRIES",
    "ENABLE_LLM",
    "TRADING_LLM_MODEL",
    "TICKER_ANALYST_MODEL",
    "ALERT_PLANNER_MODEL",
    "PORTFOLIO_MANAGER_MODEL",
    "LLM_STRICT_JSON",
    "LLM_MAX_RETRIES",
    "LLM_TIMEOUT_SECONDS",
    "LLM_TEMPERATURE",
    "LLM_LOG_CALLS",
    "LLM_USE_FOR_BORDERLINE_ONLY",
    "PROMPT_REGISTRY_PATH",
    "SHARED_DIR",
)


def _resolve_polza_key(worker: str) -> str:
    specific = os.environ.get(_POLZA_KEY_BY_WORKER[worker], "").strip()
    if specific:
        return specific
    return os.environ.get("POLZA_API_KEY", "").strip()


def _polza_env(worker: str) -> dict[str, str]:
    """Per-worker Polza API key (each service gets its own POLZA_API_KEY)."""
    key = _resolve_polza_key(worker)
    env: dict[str, str] = {
        "POLZA_BASE_URL": os.environ.get(
            "POLZA_BASE_URL", "https://polza.ai/api/v1"
        ),
    }
    if key:
        env["POLZA_API_KEY"] = key
        if worker == "moex":
            env["POLZA_AI_API_KEY"] = key
    return env


def _pick_polza_shared_only() -> dict[str, str]:
    return {k: os.environ[k] for k in _POLZA_SHARED_KEYS if k in os.environ}


def _news_polza_model_env() -> dict[str, str]:
    """News worker always uses the cheapest text models (override trader/moex shared keys)."""
    text = os.environ.get(
        "NEWS_POLZA_TEXT_MODEL",
        os.environ.get("POLZA_TEXT_MODEL", "deepseek/deepseek-v4-flash"),
    )
    fallbacks = os.environ.get(
        "NEWS_POLZA_FALLBACK_MODELS",
        "deepseek/deepseek-v4-flash,qwen/qwen3.6-flash",
    )
    return {
        "POLZA_TEXT_MODEL": text,
        "POLZA_FALLBACK_MODELS": fallbacks,
    }
