# telegram-news-parser

Telegram-микросервис, который превращает шумные финансовые каналы в чистые
структурированные новости для торгового агента.

Он **не** принимает торговых решений и **не** отправляет заявки. Его задача —
ingestion: подписаться на каналы, отфильтровать мусор, обработать медиа,
вытащить тикеры MOEX, сложить нормализованный summary в SQLite и отдавать
данные торговому агенту через Python API (`DataRetriever`) или HTTP.

## Pipeline

```
Telegram post
  └─> deduplication (UNIQUE blogger_id + message_id)
       └─> financial relevance filter по режиму (или лёгкий prefilter перед composite)
            └─> temporary media download (/tmp/news_media)
                 ├─> speech-to-text (audio/voice/video)
                 └─> vision analysis (фото / графики)
                      └─> single composite LLM (JSON): финансовый пост, summary, sentiment,
                           importance, manipulation risk, post type, universe-тикеры, trade signals
                           — или при выключенном composite / ошибке: legacy пайплайн
                           ├─> ticker extraction (regex + словарь + опционально LLM)
                           └─> summary + sentiment + importance
                                └─> SQLite (posts + post_tickers + post_signals + FTS5)
                                     └─> DataRetriever / FastAPI
```

Сервис хранит только текстовые результаты. Любой медиафайл — временный:
скачиваем → отправляем во внешний API → получаем текст → удаляем в `finally`.

## Структура

```
app/
  __init__.py
  main.py                 # CLI: run / serve / doctor / cleanup / backfill
  config.py               # pydantic-settings из env
  logging_config.py       # JSON-логи в stdout c редактированием секретов
  telegram/
    client.py             # build Telethon client, resolve channels
    handlers.py           # MessageProcessor + register_handlers + backfill
    media.py              # temp download, ffmpeg extract, transcribe/vision
  processing/
    filter.py             # FinancialPostFilter (hybrid)
    composite.py          # один JSON-call: метаданные + тикеры + signals
    prefilter.py          # бюджетный фильтр до composite без лишних LLM
    ticker_extractor.py   # regex + словарь + LLM fallback
    summarizer.py         # deterministic + LLM
    sentiment.py          # лексический + LLM
    prompts.py
  clients/
    polza_client.py       # Polza.ai (text/vision/STT), mock support
  storage/
    db.py / migrations.py / models.py / repository.py
  retriever/
    data_retriever.py     # API торгового агента
  api/
    server.py / schemas.py
  jobs/
    cleanup.py            # APScheduler daily cleanup + VACUUM
  utils/
    time.py / text.py / retry.py

tests/                    # pytest + pytest-asyncio
Dockerfile
requirements.txt
.env.example
```

## Быстрый старт

1. Скопировать `.env.example` в `.env` и заполнить.
2. Один раз сгенерировать сессию Telegram (локально, не в Docker):

```bash
pip install -r requirements.txt
TELEGRAM_API_ID=... TELEGRAM_API_HASH=... python scripts/gen_session.py
```

Скопировать вывод в `TELEGRAM_SESSION_STRING`.

3. Сборка и запуск:

```bash
docker build -t telegram-news-parser .
docker run --rm \
  --env-file .env \
  -p 8090:8090 \
  -v "$(pwd)/data:/app/data" \
  telegram-news-parser
```

4. Проверки:

```bash
python -m app.main doctor
curl http://localhost:8090/health
curl 'http://localhost:8090/news/recent?ticker=SBER&hours=3'
curl 'http://localhost:8090/sentiment?hours=3'
curl 'http://localhost:8090/signals/recent?hours=72&ticker=SBER'
```

## CLI

| Команда | Назначение |
|---|---|
| `python -m app.main run` | Telegram listener + HTTP API + cleanup scheduler (default Docker CMD). |
| `python -m app.main serve` | Только HTTP API (например, sidecar для второго контейнера). |
| `python -m app.main doctor` | Проверка env, БД, tmp dir, ffmpeg, FTS5. |
| `python -m app.main cleanup [--retention-days N]` | Принудительный запуск чистки + VACUUM. |
| `python -m app.main backfill --hours 24` | Подтянуть историю каналов за N часов. |

## HTTP API

```
GET /health
GET /news/recent?ticker=SBER&hours=3
GET /signals/recent?hours=72&ticker=SBER&trade_only=true&action=LONG,SHORT&min_confidence=0.5
GET /sentiment?hours=3
GET /search?q=дивиденды&hours=24&limit=20
GET /tickers
GET /bloggers
```

Параметр `ticker` у `/signals/recent` необязательный — без него возвращаются
сигналы по всем тикерам в указанном окне (вместе с `limit`).

Пример ответа `/news/recent`:

```json
{
  "ticker": "SBER",
  "hours": 3,
  "items": [
    {
      "post_id": 1,
      "ticker": "SBER",
      "timestamp": "2026-05-19T10:00:00+00:00",
      "channel_name": "Some Blogger",
      "channel_url": "https://t.me/some_blogger",
      "reputation_score": 1.0,
      "final_llm_summary": "…",
      "sentiment_score": 0.6,
      "importance_score": 0.8,
      "source_url": "https://t.me/some_blogger/1234"
    }
  ]
}
```

## Использование из торгового агента (без HTTP)

Если торговый агент живёт в том же Python-процессе или импортирует пакет:

```python
from app.storage.db import Database
from app.storage.repository import NewsRepository
from app.retriever.data_retriever import DataRetriever

db = Database("/app/data/news_parser.sqlite3")
await db.connect()
retriever = DataRetriever(NewsRepository(db))

news = await retriever.get_recent_news("SBER", hours=3)
signals = await retriever.get_recent_signals(ticker="SBER", hours=72, limit=50)
signals_all = await retriever.get_recent_signals(ticker=None, hours=72, limit=100)
sentiment = await retriever.get_market_sentiment(hours=3)
```

## База данных

SQLite + WAL + FTS5 (best-effort: если рантайм без FTS5, сервис лишь логирует
warning и продолжает работать через `LIKE`). Все ключевые индексы создаются
автоматически при старте.

Таблица `post_signals` хранит структурированные идеи с действием LONG / SHORT /
HOLD / NONE и уровнями, если они есть в composite JSON.

Хранятся **только текстовые** артефакты: `raw_text`, `transcribed_audio_text`,
`vision_analysis_text`, `final_llm_summary`. Никаких изображений / аудио /
видео ни в файловой системе после обработки, ни в БД.

## Безопасность / ограничения

- Все секреты только из ENV. `.env.example` шаблонный, без реальных ключей.
- Логи структурированные JSON; ключи `api_key`/`token`/`session_string`/`secret`
  автоматически редактируются (`***redacted:<len>***`).
- Внешние медиа: skip-по-размеру через `MAX_MEDIA_SIZE_MB`, файлы удаляются
  в `finally` даже при падении Polza.
- Cleanup job раз в сутки удаляет посты старше `RETENTION_DAYS` и запускает
  VACUUM (вне транзакции).

## Тесты

```bash
pip install -r requirements.txt
pytest -q
```

Покрывают:

- ticker extraction (явные тикеры, сленг, неизвестные тикеры),
- фильтр (реклама / финансовое / тикер),
- репозиторий (insert / duplicate / связи / выборки),
- cleanup (старое удаляется, новое остаётся),
- DataRetriever (`get_recent_news`, `get_market_sentiment`),
- временные файлы (удаляются даже при ошибке Polza),
- HTTP API (`/health`, `/news/recent`, `/signals/recent`, `/sentiment`).
