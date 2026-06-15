"""Application configuration loaded from environment variables."""
from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import AliasChoices, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


DEFAULT_UNIVERSE = (
    "LKOH,SBER,ROSN,GAZP,VTBR,YDEX,PLZL,T,NVTK,X5,"
    "GMKN,MGNT,ALRS,AFLT,CHMF,NLMK,MOEX,SNGSP,MTSS,PIKK"
)


class Settings(BaseSettings):
    """All knobs come from env. Defaults match the project spec."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # ---- Telegram ----
    telegram_api_id: int = 0
    telegram_api_hash: str = ""
    telegram_session_name: str = Field(
        default="telegram_news_parser",
        validation_alias=AliasChoices("TELEGRAM_SESSION_NAME", "TELEGRAM_SESSION"),
    )
    # Optional StringSession (used if provided, otherwise file session under data/).
    telegram_session_string: str = ""
    telegram_channels: str = Field(
        default="",
        validation_alias=AliasChoices("TELEGRAM_CHANNELS", "CHANNELS"),
    )

    # ---- Polza external API ----
    polza_api_key: str = ""
    polza_base_url: str = "https://polza.ai/api/v1"
    polza_text_model: str = Field(
        default="moonshotai/kimi-k2.6",
        validation_alias=AliasChoices("POLZA_TEXT_MODEL", "POLZA_LLM_MODEL"),
    )
    polza_vision_model: str = "qwen/qwen3-vl-30b-a3b-instruct"
    polza_stt_model: str = Field(
        default="openai/whisper-1",
        validation_alias=AliasChoices("POLZA_STT_MODEL", "POLZA_ASR_MODEL"),
    )
    polza_timeout_sec: int = 60
    polza_max_retries: int = 3
    enable_polza_mock: bool = True

    # ---- Storage ----
    db_path: Path = Path("/app/data/news_parser.sqlite3")

    # ---- Logging ----
    log_level: str = "INFO"

    # ---- Retention / cleanup ----
    retention_days: int = 3

    # ---- Media handling ----
    media_tmp_dir: Path = Field(
        default=Path("/tmp/news_media"),
        validation_alias=AliasChoices("MEDIA_TMP_DIR", "MEDIA_CACHE_DIR"),
    )
    max_media_size_mb: int = 25

    # ---- HTTP API ----
    enable_http: bool = True
    http_host: str = "0.0.0.0"
    http_port: int = 8090

    # ---- Feature toggles ----
    enable_telegram: bool = True
    financial_filter_mode: Literal["heuristic", "llm", "hybrid"] = "hybrid"
    ticker_extraction_mode: Literal["dictionary_only", "dictionary_first", "llm_only"] = "dictionary_first"
    universe: str = DEFAULT_UNIVERSE

    #: Один составной Chat Completions + JSON-схема; STT/Vision всё так же раздельно.
    use_composite_llm: bool = True
    #: Если composite упал или JSON невалиден — многоступенчатый legacy pipeline.
    composite_fallback_legacy: bool = True

    @field_validator("log_level")
    @classmethod
    def _upper_log_level(cls, value: str) -> str:
        return (value or "INFO").upper()

    @property
    def channels_list(self) -> list[str | int]:
        items: list[str | int] = []
        for raw in (self.telegram_channels or "").split(","):
            value = raw.strip()
            if not value:
                continue
            try:
                items.append(int(value))
            except ValueError:
                items.append(value)
        return items

    @property
    def universe_set(self) -> set[str]:
        return {item.strip().upper() for item in self.universe.split(",") if item.strip()}


settings = Settings()
