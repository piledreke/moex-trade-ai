# Карта MoexTrade AI — полная архитектура агента

**Дата:** 21 мая 2026  
**Версия:** agentic + aggressive + live  
**Проект:** team-13 / MoexTrade AI Orchestrator

---

## 1. Что это

**MoexTrade AI** — автономный торговый агент для MOEX через **ArenaGo**. Работает в Docker-контейнере как набор воркеров, принимает решения через LLM (Polza.ai), но **жёсткие правила риска LLM не отменяет**.

Текущий боевой профиль: **agentic + aggressive + live** (`DRY_RUN=false`).

---

## 2. Стек воркеров (один контейнер `moex-trade-stack`)

Supervisor (`runtime/supervisor.py`) поднимает все процессы в одном Docker-контейнере.

| Воркер | Порт | Роль |
|--------|------|------|
| **news_worker** | 8090 | Слушает Telegram, парсит посты (текст/фото/аудио), LLM → сигналы по тикерам |
| **moex_http** | 8080 | HTTP API tech advisor: features, recommendations, market context |
| **moex_ingest** | — | Фоновый ingest ALGOPACK (свечи, tradestats, alerts, hi2) |
| **alert_watcher_worker** | — | Каждые ~10 с проверяет ценовые алерты → wake events |
| **alert_planner_worker** | — | Периодически LLM планирует алерты по всем тикерам |
| **trader_worker** | — | Главный цикл: sync → анализ → риск → исполнение |
| **api_worker** | 9000 | Сводный health/status API |
| **dashboard_worker** | 8050 | Web UI: портфель, P&L, overview |

**Данные:** `team-13/data/` (bind-mount):

- `main_agent.sqlite3` — ledger, алерты, wake events, agent cycles
- `tech_agent.sqlite3` — ALGOPACK / свечи
- `news_parser.sqlite3` — Telegram посты и сигналы
- `portfolio.json`, `logs/`

**Запуск:**

```bash
./team-13/start_stack.sh --docker --build --competition --aggressive --live
```

---

## 3. Главный цикл trader_worker

### 3.1 Режимы сна (приоритет)

1. **AgentScheduler** (`ENABLE_AGENT_SCHEDULER=true`) — спит до `next_wake`, просыпается по wake events или scheduled review
2. **Event-driven** (`ENABLE_EVENT_DRIVEN_TRADING`) — poll wake_events каждые N секунд
3. **Timer** — фиксированный интервал `CYCLE_INTERVAL_MINUTES` (3 мин в aggressive)

### 3.2 Шаги `run_cycle` (main.py)

1. Sync портфеля с **ArenaGo** (cash, positions)
2. Цены **MOEX ISS** (batch)
3. Новости **Telegram** (`NEWS_LOOKBACK_HOURS`, по умолчанию 8 ч)
4. Tech recommendations + **market context** (regime, breadth)
5. **Trade budget** (soft/hard лимит сделок в день)
6. **Agentic decision** (или legacy DecisionEngine)
7. **ExecutionGateway** → ArenaGo (если `DRY_RUN=false`)
8. Snapshot в ledger + analytics

---

## 4. Agentic pipeline (основной режим решений)

### 4.1 Поток данных

```
TickerDossier → TickerAnalystAgent → PortfolioManagerAgent → RiskGovernor → ExecutionGateway
                      ↓
              sticky_thesis + price_entry_defer → SQLite ledger
```

### 4.2 TickerDossier (что видит аналитик)

Файл: `agents/ticker_dossier.py`

- цена, multi-TF свечи (5m/10m/1h/4h/1d), VWAP/EMA/RSI/ATR
- ALGOPACK: volume flow, orderbook, MegaAlerts, HI2
- новости (обёрнуты как data, не инструкции)
- текущая позиция + unrealized P&L
- `wake_alert_intent` / `sticky_thesis` — прошлый план
- `entry_defer_context` — счётчик price-отложений (aggressive: max 3)
- `consolidated_memory` — HYDRATE: `active_phase`, checkpoint, sticky, journal, defer
- `data_quality` (stale → нельзя BUY)
- market regime, agent memory (`ENABLE_AGENT_JOURNAL`)

### 4.3 TickerAnalystAgent

- **Модель:** `TICKER_ANALYST_MODEL` (Polza)
- **Действия:** BUY, ADD, HOLD, WATCH, TRIM, EXIT, SHORT, COVER, TRIM_SHORT, …
- **Sizing (aggressive):** PROBE ~100k / NORMAL ~130k / STRONG ~150k RUB
- **Правило цены входа:** при WATCH/HOLD без позиции — обязательны `preferred_entry_price`, `entry_side` (LONG/SHORT), `entry_price_rationale`
- После `MAX_PRICE_ENTRY_DEFERS` price-wake без сделки → `force_entry_required` → промпт требует BUY/SHORT; при игноре PM → `request_replan_secid`

### 4.4 PortfolioManagerAgent

- Получает мнения по тикерам → выбирает 0–3 сделки за цикл
- Учитывает regime, commission budget, `_allow_buys` / `_allow_shorts`
- **Fast path:** при HIGH wake urgency PM может быть пропущен
- **Cash deployment pass** (`ENABLE_CASH_DEPLOYMENT`): если PM не дал BUY и cash > `MIN_CASH_PCT` + `CASH_DEPLOY_BUFFER`, код добавляет до 3 PROBE BUY по `CASH_DEPLOY_UNIVERSE` (SBER/LKOH/GAZP) → далее RiskGovernor

### 4.5 RiskGovernor (жёсткий слой)

LLM **не может** обойти:

- universe, max positions, max exposure, min cash
- min order size, max single order
- daily trade budget (soft 120 / hard 180 в aggressive)
- cooldown per ticker
- stale data block
- entry window (расписание MOEX)
- commission guard, aggressive drawdown kill
- short isolation (long и short не одновременно на secid)

---

## 5. Подсистема алертов и пробуждения

### 5.1 Цепочка

```
AlertReplanner (~30 min) → active_alerts (LLM AlertPlanner)
TickerAnalyst WATCH + price → request_replan_secid (on-demand)
AlertWatcher (~10 s) → PRICE_ALERT_TRIGGERED / SCHEDULED_REVIEW
wake_events → trader run_cycle (wake mode)
```

### 5.2 Типы ценовых алертов

| Тип | Назначение |
|-----|------------|
| BUY_PULLBACK_ZONE | Long: откат в зону |
| BUY_BREAKOUT_ZONE | Long: пробой вверх |
| SHORT_WATCH | Short: зона входа |
| STOP_ZONE / TAKE_PROFIT_ZONE | Управление позицией |
| TIME_RECHECK | Запасной таймер пересмотра |

**AlertWatcher** сравнивает LAST с `price_from`/`price_to` → создаёт `PRICE_ALERT_TRIGGERED`.

**Inject-validator:** если LLM дал только TIME_RECHECK, но есть `preferred_entry_price` — код добавляет ценовую зону автоматически.

### 5.3 Price defer (лимит `MAX_PRICE_ENTRY_DEFERS`, aggressive=3)

| Событие | Действие |
|---------|----------|
| Price-wake, intent BUY/SHORT, сделки нет | defer_count += 1 |
| Сделка исполнена | reset |
| Новая цена / сторона | reset счётчика |
| defer_count >= max | force_entry_required=true в dossier |

Таблица: `ticker_price_entry_defer` в `main_agent.sqlite3`.  
Модуль: `entry/price_defer_tracker.py`.

### 5.4 Hydrate–Reason–Mutate (память)

| Шаг | Модули |
|-----|--------|
| HYDRATE | `memory/hydrate.py` → `consolidated_memory` в dossier |
| REASON | TickerAnalyst / PM (layered prompts: `agents/prompt_messages.py`) |
| MUTATE | `memory/mutate.py` — defer, checkpoint, journal compaction, `memory/consolidation.py` |

Таблица: `agent_state_checkpoint` (фаза FLAT/TREND_LONG/…).  
При высоком idle cash: `idle_cash_accelerator` сокращает portfolio wake (`HIGH_IDLE_CASH_WAKE_SECONDS`).

**Вне scope (фаза C):** виртуальная лимитная сетка через `active_alerts` + MARKET при trigger.

---

## 6. Фоновые агенты (между циклами)

| Агент | Что делает |
|-------|------------|
| MarketRegimeAgent | BULL/BEAR/RISK_OFF → фильтр новых long/short |
| PositionGuardianAgent | Мониторинг открытых поз → TRIM/EXIT wake |
| ThesisGuard | Проверка invalidation условий тезиса |
| ConvictionDecay | Ослабление conviction → SCHEDULED_REVIEW |
| AgentScheduler | next_wake_policy от analyst → когда спать/проснуться |

---

## 7. Исполнение сделок

**Единственный путь в биржу:** `execution/execution_gateway.py`

```
ValidatedTradeDecision → TradeDecision → ArenaGo POST order
```

- `DRY_RUN=true` → логирует, не шлёт
- `DRY_RUN=false` (live) → реальные заявки боту «Байкальск»
- Комиссия Arena: 0.05% на сторону
- Idempotency по decision_id

---

## 8. Источники данных

| Источник | Назначение |
|----------|------------|
| Telegram (7+ каналов) | Новости, sentiment, trade signals → news_parser.sqlite3 |
| MOEX ISS | Live цены LAST |
| MOEX ALGOPACK | Свечи, tradestats, obstats, alerts, hi2 → tech_agent.sqlite3 |
| ArenaGo API | Positions, cash, trades, order submission |
| Polza.ai | LLM для news, analyst, alert planner, regime |

**Universe:** ~20 тикеров (SBER, GAZP, LKOH, ROSN, …) — `config.TICKERS`.

---

## 9. Хранилища (main_agent.sqlite3)

| Сущность | Содержимое |
|----------|------------|
| decisions, orders | Аудит сделок |
| agent_cycles, ticker_agent_decisions | Циклы LLM |
| active_alerts, wake_events | Алерты и пробуждения |
| ticker_sticky_thesis | Последний план analyst |
| ticker_price_entry_defer | Счётчик price-отложений |
| agent_schedule | next_wake policies |
| agent_theses, market_regime | Тезисы и режим |
| portfolio_snapshots | История equity |

---

## 10. Aggressive + Live профиль

| Параметр | Значение |
|----------|----------|
| ENABLE_AGGRESSIVE_INTRADAY | true |
| DRY_RUN | false (реальные заявки) |
| Цикл | ~3 мин + event-driven wake |
| Сделок/день | soft 120 / hard 180 |
| Min order | 100 000 ₽ |
| Short | разрешён |
| Fast path | HIGH wake → без PM |
| Alert watch | каждые 10 с |
| SQLite | JOURNAL_MODE=DELETE (Docker volume) |

---

## 11. Dashboard и мониторинг

**URL:** http://127.0.0.1:8050

- Equity, P&L за день, vs INITIAL
- Позиции (long/short), live цены
- Active alerts, pending wake events
- Последние решения агентов
- Health: Telegram, MOEX, Polza

**Логи:** `team-13/data/logs/trader_worker.log`, `alert_planner_worker.log`, …

**Repair DB:** `./team-13/scripts/repair_ledger_db.sh`

---

## 12. Два пути принятия решений

| | Agentic (основной) | Legacy |
|--|-------------------|--------|
| Включение | ENABLE_AGENTIC_DECISIONS=true | DISABLE_LEGACY_DECISION_ENGINE=false |
| Логика | LLM analyst + PM + dossier | DecisionEngine + LLM ranker |
| Wake | Cascade по trigger tickers | Полный universe scan |

---

## 13. Типичный сценарий «от идеи до сделки»

1. TickerAnalyst на wake: «ROSN WATCH, вход LONG при 396» → sticky + defer tracker
2. AlertReplanner (или on-demand replan): ставит BUY_PULLBACK_ZONE 394–398
3. AlertWatcher: цена 396 → PRICE_ALERT_TRIGGERED
4. Trader wake cycle по ROSN: dossier + defer_count
5. TickerAnalyst: если сигнал слабый → снова WATCH, defer+1
6. После 8 таких циклов → force_entry_required → промпт требует BUY
7. PortfolioManager → intent BUY 100k
8. RiskGovernor approve/adjust
9. ExecutionGateway → ArenaGo

---

## 14. Ограничения и риски

- LLM может игнорировать force_entry — только warning `price_defer_force_ignored` в логах
- Polza 429 / parse errors → fallback TIME_RECHECK (inject-validator частично компенсирует)
- SQLite на Docker bind-mount — WAL исторически ломался; сейчас DELETE mode
- Telegram — отдельная Telethon-сессия; backfill тяжёлый по LLM
- Arena vs INITIAL_CAPITAL — dashboard «vs INITIAL» может не совпадать с реальным депозитом Arena

---

## 15. Ключевые файлы

| Файл | Назначение |
|------|------------|
| team-13/main.py | Главный цикл trader |
| team-13/orchestration/agentic_decision_engine.py | Agentic pipeline |
| team-13/agents/ticker_dossier.py | Сборка dossier |
| team-13/agents/prompts.py | Промпты analyst/PM |
| team-13/alerting/alert_replanner.py | Планирование алертов |
| team-13/alerting/alert_watcher.py | Мониторинг цен |
| team-13/entry/price_defer_tracker.py | Счётчик отложений |
| team-13/risk/risk_governor.py | Жёсткий риск |
| team-13/execution/execution_gateway.py | Исполнение |
| team-13/start_stack.sh | Запуск стека |

---

*Документ сгенерирован автоматически на основе кодовой базы MoexTrade AI.*
