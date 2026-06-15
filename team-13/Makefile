.PHONY: help install check start start-live start-docker stop status logs test

help:
	@echo "MoexTrade stack"
	@echo ""
	@echo "  make install       — зависимости (requirements-docker.txt)"
	@echo "  make check         — проверка .env и connectivity"
	@echo "  make start         — полный стек (supervisor, DRY_RUN из .env)"
	@echo "  make start-live    — стек + DRY_RUN=false"
	@echo "  make start-docker  — Docker (сборка + запуск)"
	@echo "  make stop          — остановить Docker-контейнер"
	@echo "  make status        — health всех сервисов"
	@echo "  make logs          — tail trader_worker.log"
	@echo "  make test          — pytest"

install:
	./start_stack.sh --install --check

check:
	./start_stack.sh --check

start:
	./start_stack.sh

start-live:
	./start_stack.sh --live

start-docker:
	./start_stack.sh --docker --build

competition:
	./start_stack.sh --competition --build

stop:
	./stop_stack.sh

status:
	@curl -fsS http://127.0.0.1:9000/health 2>/dev/null | python3 -m json.tool || echo "api :9000 недоступен"
	@echo "---"
	@curl -fsS http://127.0.0.1:8090/health 2>/dev/null | python3 -m json.tool || echo "news :8090 недоступен"
	@echo "---"
	@curl -fsS http://127.0.0.1:8080/health 2>/dev/null | python3 -m json.tool || echo "tech :8080 недоступен"

logs:
	tail -f data/logs/trader_worker.log

test:
	python3 -m pytest tests/ -q
