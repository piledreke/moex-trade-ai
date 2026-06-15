# MoexTrade AI — Main Orchestrator

Risk-governed trading agent for MOEX / ArenaGo hackathon.  
**LLM ranks only pre-approved candidates** — hard rules cannot be overridden.

## Architecture

```text
Telegram News Parser ──► news signals
ALGOPACK Tech Advisor ──► BUY_CHECK / EXIT_CHECK
         │                        │
         └──────────┬─────────────┘
                    ▼
           Main Orchestrator
         DecisionEngine + RiskGovernor
         Cooldown + TradeBudget
                    │
              LLM (ranking only)
                    ▼
           ExecutionGateway ──► ArenaGo
                    │
              SQLite Ledger
```

| Component | Role |
|-----------|------|
| `clients/telegram_news_client.py` | Primary news source (`/signals/recent`) |
| `clients/tech_advisor_client.py` | Technical permission (`POST /advice`) |
| `orchestration/decision_engine.py` | Deterministic candidate builder |
| `orchestration/llm_ranker.py` | Optional ranking among allowed actions |
| `risk/risk_governor.py` | Hard limits (position, cash, universe) |
| `risk/trade_budget.py` | Soft/hard daily trade limits |
| `risk/cooldown.py` | Per-ticker buy/sell cooldown |
| `execution/execution_gateway.py` | Only path to ArenaGo orders |
| `storage/ledger.py` | Audit SQLite (`data/main_agent.sqlite3`) |

## Quick start (полный стек одной командой)

Структура монорепо:

```text
moex-trade-ai/
  trader/           ← оркестратор + supervisor
  news/             ← news_worker
  tech-advisor/     ← moex_worker
  shared/           ← prompt framework
```

```bash
cd trader
cp .env.example .env   # уже заполнен — проверьте ключи

# Установка + запуск всех воркеров (news, moex, trader, api, dashboard):
./start_stack.sh --install

# Или через Make:
make install && make start
```

Остановка локально: **Ctrl+C**. Docker: `./stop_stack.sh` или `make stop`.

| URL | Сервис |
|-----|--------|
| http://127.0.0.1:9000/health | Сводный API |
| http://127.0.0.1:8050 | Dashboard |
| http://127.0.0.1:8090 | Telegram news |
| http://127.0.0.1:8080 | ALGOPACK advisor |

Реальные заявки (осторожно): `./start_stack.sh --live` или `make start-live`.

Docker: `./start_stack.sh --docker --build`

Подробнее: `./start_stack.sh --help`

## Environment variables

See [`.env.example`](.env.example). Required secrets:

- `ARENA_TOKEN` — ArenaGo API token (never commit)
- `POLZA_API_KEY` — Polza AI key (never commit)

**Polza AI** — three separate API keys (one per worker):

| Variable | Worker |
|----------|--------|
| `POLZA_API_KEY_NEWS` | Telegram news parser |
| `POLZA_API_KEY_MOEX` | ALGOPACK technical advisor |
| `POLZA_API_KEY_TRADER` | Main orchestrator (LLM ranking) |

Key risk settings:

| Variable | Default | Meaning |
|----------|---------|---------|
| `MAX_POSITION_PCT` | 0.10 | Max 10% equity per ticker |
| `MAX_SINGLE_ORDER_PCT` | 0.05 | Max 5% per order |
| `SOFT_DAILY_TRADE_LIMIT` | 120 | After this, only high-confidence buys |
| `HARD_DAILY_TRADE_LIMIT` | 200 | ArenaGo competition cap |
| `DRY_RUN` | false | Log decisions, no orders |
| `KILL_SWITCH` | false | Block all new buys |

## Trading cycle (every 5 min)

1. Sync ArenaGo portfolio  
2. Fetch Telegram news signals  
3. `BUY_CHECK` for positive news tickers  
4. `EXIT_CHECK` for open positions  
5. Apply risk governor + cooldown + trade budget  
6. Optional LLM ranking (max `MAX_TRADES_PER_CYCLE`)  
7. Execute via `ExecutionGateway`  
8. Write to SQLite ledger  

## Buy rules (all required)

- News: `POSITIVE` / `STRONG_POSITIVE`, confidence ≥ `MIN_NEWS_CONFIDENCE`
- Tech: `recommended_action=BUY`, `allow_action=true`, confidence ≥ `MIN_TECH_CONFIDENCE`
- Risk governor + cooldown + trade budget OK

## Sell rules

- Position exists  
- Tech: `TRIM_POSITION` / `EXIT_POSITION`, or negative news + tech confirm, or hard loss alert

## LLM Safety Architecture

All production LLM prompts live in `shared/prompt_framework/` (versioned YAML + Pydantic schemas).

| Component | `prompt_id` | Role |
|-----------|-------------|------|
| Main agent | `trader.rank` v1 | Rank **pre-approved** candidates only |
| Tech advisor | `tech.advisor` v1 | Small score/confidence adjustment; `hard_veto` never lifted |
| Telegram news | `news.composite` v2 | Structured post analysis; universe-only tickers |

Shared guardrails: `BASE_RULES`, `SECURITY_RULE`, `wrap_external_data()` for untrusted text, `extract_json_object()`, post-validation, deterministic fallback on invalid JSON/API errors.

Env (see `.env.example`): `ENABLE_LLM`, `LLM_MAX_RETRIES`, `LLM_TIMEOUT_SECONDS`, `LLM_TEMPERATURE`, `LLM_LOG_CALLS`, `LLM_USE_FOR_BORDERLINE_ONLY`, `PROMPT_REGISTRY_PATH`.

LLM **cannot**: add tickers, exceed quantities, flip actions, open shorts, buy when tech vetoes, or bypass daily/cooldown limits.

## Tests

```bash
pytest tests/ -q
```

## Dashboard API

- `GET /api/decisions` — recent decisions  
- `GET /api/decisions/rejected` — rejected with reasons  
- `GET /api/trade-budget` — daily budget state  
- `GET /api/service-health` — Telegram + tech advisor  
- `GET /api/news-signals` — aggregated news  

## Single-container stack (supervisor)

One Dockerfile runs **four isolated processes** inside one container:

| Worker | Command | Port |
|--------|---------|------|
| `news_worker` | news `python -m app.main run` | 8090 |
| `moex_worker` | tech-advisor `python -m app.main run` | 8080 |
| `trader_worker` | `python main.py` | — |
| `api_worker` | `python -m runtime.api_server` | 9000 |
| `dashboard_worker` | `python dashboard.py` | 8050 |

Supervisor restarts crashed workers and starts `trader_worker` after tech advisor health is OK.

### Local supervisor (sibling repos)

```bash
# trader/, with ../news and ../tech-advisor
cp .env.docker.example .env
python -m runtime.supervisor
```

Optional paths:

```bash
export NEWS_DIR=/path/to/news
export MOEX_DIR=/path/to/tech-advisor
export TRADER_DIR=/path/to/trader
export DATA_DIR=./data
```

### Docker build

From monorepo root:

```bash
docker build -f trader/Dockerfile -t moex-trade-ai .
docker run --env-file trader/.env -p 9000:9000 -p 8050:8050 -p 8090:8090 -p 8080:8080 \
  -v moex-data:/app/data moex-trade-ai
```

- Health: `http://localhost:9000/health`
- Dashboard: `http://localhost:8050`
- Shared SQLite under `/app/data/`:
  - `news_parser.sqlite3`
  - `tech_agent.sqlite3`
  - `main_agent.sqlite3`

## Related projects

- **news** — Telegram news parser (`TELEGRAM_NEWS_BASE_URL`)
- **tech-advisor** — ALGOPACK technical advisor (`TECH_ADVISOR_BASE_URL`)

> Исторические репозитории `BraveShamanBot` и `MoexTradingAgent` на GitHub заменены этим монорепо.
