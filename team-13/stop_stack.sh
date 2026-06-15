#!/usr/bin/env bash
# Остановка Docker-стека (локальный supervisor — Ctrl+C в терминале запуска)
set -euo pipefail

CONTAINER="${DOCKER_CONTAINER:-moex-trade-stack}"

if docker ps -a --format '{{.Names}}' 2>/dev/null | grep -qx "${CONTAINER}"; then
  echo "[stack] Остановка контейнера ${CONTAINER}..."
  docker rm -f "${CONTAINER}"
  echo "[stack] Готово."
else
  echo "[stack] Контейнер ${CONTAINER} не найден."
  echo "[stack] Локальный supervisor: нажмите Ctrl+C в окне, где запущен ./start_stack.sh"
fi
