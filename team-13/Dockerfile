# Single-container MOEX trading stack
# Build from monorepo root:
#   docker build -f team-13/Dockerfile -t moex-trade-stack .
#
FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    TZ=Europe/Moscow \
    DATA_DIR=/app/data \
    SHARED_DIR=/app/shared \
    PROMPT_REGISTRY_PATH=/app/shared/prompt_framework/prompts \
    PYTHONPATH=/app/shared:/app/trader:/app/news:/app/moex \
    TRADER_DIR=/app/trader \
    NEWS_DIR=/app/news \
    MOEX_DIR=/app/moex \
    TELEGRAM_NEWS_BASE_URL=http://127.0.0.1:8090 \
    TECH_ADVISOR_BASE_URL=http://127.0.0.1:8080

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        ffmpeg ca-certificates curl tzdata procps \
    && ln -sf /usr/share/zoneinfo/Europe/Moscow /etc/localtime \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# --- Trader (main orchestrator) ---
COPY team-13/requirements.txt team-13/requirements-docker.txt /app/trader/
RUN pip install --no-cache-dir -r /app/trader/requirements-docker.txt

COPY team-13/ /app/trader/

# --- Shared prompt framework ---
COPY shared/ /app/shared/

# --- Telegram news parser ---
COPY BraveShamanBot/ /app/news/

# --- MOEX / ALGOPACK technical advisor ---
COPY MoexTradingAgent/ /app/moex/

RUN mkdir -p /app/data /app/data/logs /tmp/news_media \
    && useradd --create-home --uid 1000 appuser \
    && chown -R appuser:appuser /app /tmp/news_media

USER appuser

VOLUME ["/app/data"]

EXPOSE 8090 8080 9000 8050

HEALTHCHECK --interval=30s --timeout=8s --start-period=90s --retries=3 \
    CMD curl -fsS http://127.0.0.1:9000/health || exit 1

WORKDIR /app/trader

CMD ["python", "-m", "runtime.supervisor"]
