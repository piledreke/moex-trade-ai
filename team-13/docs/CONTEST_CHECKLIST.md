# Чеклист перед конкурсом

## День 0 — подготовка

- [ ] Секреты только в `.env`, не в коде (`ARENA_TOKEN`, `POLZA_API_KEY`, `TELEGRAM_*`, `MOEX_*`)
- [ ] Ротация ключей, если они когда-либо попадали в git
- [ ] `python test_connectivity.py` — все сервисы OK
- [ ] `docker build -f team-13/Dockerfile -t moex-trade-stack .` из корня `Project/`
- [ ] `DRY_RUN=true` минимум 1 торговый день

## День 1 — dry run

- [ ] Смотреть `data/logs/trader_worker.log` и `data/main_agent.sqlite3` → decisions
- [ ] Отклонённые сделки: `/api/decisions/rejected` или dashboard
- [ ] `news_worker` пишет в `data/news_parser.sqlite3`
- [ ] `moex_worker` пишет в `data/tech_agent.sqlite3`

## День 2 — осторожный live

- [ ] `DRY_RUN=false`, `MAX_SINGLE_ORDER_PCT=0.02`, `MAX_POSITION_PCT=0.07`
- [ ] `KILL_SWITCH=false`
- [ ] Лимит сделок: soft 120 / hard 200

## Мониторинг

| URL | Что смотреть |
|-----|----------------|
| `:9000/health` | Статус news + tech |
| `:9000/status` | Trade budget, последние решения |
| `:8050` | Dashboard |
| `:8090/health` | Telegram parser |
| `:8080/health` | ALGOPACK advisor |

## Аварийные действия

```env
KILL_SWITCH=true    # только выходы / без новых покупок
DRY_RUN=true        # без заявок в ArenaGo
```
