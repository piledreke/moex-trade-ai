# MoexTrade AI

Автономный торговый агент для Московской биржи (MOEX) через [ArenaGo](https://arenago.ru).  
LLM используется **только для ранжирования** уже одобренных кандидатов — жёсткие правила риска нельзя обойти.

## Архитектура

```text
news (:8090)          tech-advisor (:8080)
Telegram-сигналы  +   ALGOPACK BUY/EXIT
         \               /
          \             /
           v           v
         trader — оркестратор
    RiskGovernor + ExecutionGateway
                   |
              ArenaGo API
```

| Папка | Роль | Порт |
|-------|------|------|
| [`trader/`](trader/) | Оркестратор, supervisor, риск, исполнение | 9000 API, 8050 dashboard |
| [`news/`](news/) | Парсер Telegram-новостей | 8090 |
| [`tech-advisor/`](tech-advisor/) | Технический советник ALGOPACK | 8080 |
| [`shared/`](shared/) | Общий prompt framework (YAML + Pydantic) | — |

## Быстрый старт

```bash
cd trader
cp .env.example .env    # заполните ARENA_TOKEN и ключи LLM
./start_stack.sh --install
```

После запуска:

| URL | Сервис |
|-----|--------|
| http://127.0.0.1:9000/health | Сводный health API |
| http://127.0.0.1:8050 | Dashboard |
| http://127.0.0.1:8090/health | News API |
| http://127.0.0.1:8080/health | Tech Advisor API |

Проверка окружения без запуска: `./start_stack.sh --check`

Docker (один контейнер):

```bash
docker build -f trader/Dockerfile -t moex-trade-ai .
docker run --env-file trader/.env -p 9000:9000 -p 8050:8050 -p 8090:8090 -p 8080:8080 \
  -v moex-data:/app/data moex-trade-ai
```

## Документация

- [trader/README.md](trader/README.md) — переменные окружения, цикл торговли, тесты
- [trader/docs/MoexTrade_Agent_Map.md](trader/docs/MoexTrade_Agent_Map.md) — карта агентов и воркеров
- [trader/docs/CONTEST_CHECKLIST.md](trader/docs/CONTEST_CHECKLIST.md) — чеклист для конкурса

## LLM

По умолчанию поддерживается [Polza.ai](https://polza.ai) (OpenAI-compatible API).  
Для локальной разработки можно использовать Ollama:

```bash
POLZA_BASE_URL=http://localhost:11434/v1
ENABLE_LLM=false   # или true с локальной моделью
```

## Тесты

```bash
cd trader
export PYTHONPATH="../shared:.:$PYTHONPATH"
python3 -m pytest tests/ -q
```

## История репозиториев

Ранее сервисы `news` и `tech-advisor` публиковались отдельно (`BraveShamanBot`, `MoexTradingAgent`).  
Актуальная версия — в этом монорепо.

## Лицензия

Проект создан в рамках хакатона MOEX / ArenaGo.
