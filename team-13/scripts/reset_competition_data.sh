#!/usr/bin/env bash
# Wipe local DATA_DIR for a fresh competition-style run (candles, ledger, alerts, news DB).
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TRADER_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
DATA_DIR="${DATA_DIR:-${TRADER_DIR}/data}"

log() { printf '\033[1;34m[reset]\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m[reset]\033[0m %s\n' "$*"; }

if [[ "${1:-}" != "--yes" ]]; then
  echo "Удалит SQLite/JSON в ${DATA_DIR} (свечи, ledger, news, portfolio, логи)."
  echo "Повторите с подтверждением: $0 --yes"
  exit 1
fi

log "Остановка контейнера moex-trade-stack (если запущен)..."
docker rm -f moex-trade-stack 2>/dev/null || true

mkdir -p "${DATA_DIR}/logs"

remove_glob() {
  local pattern="$1"
  local n=0
  shopt -s nullglob
  for f in ${pattern}; do
    rm -f "$f" && n=$((n + 1))
  done
  shopt -u nullglob
  if [[ $n -gt 0 ]]; then
    log "Удалено ${n} файлов: ${pattern}"
  fi
}

remove_glob "${DATA_DIR}/tech_agent.sqlite3*"
remove_glob "${DATA_DIR}/news_parser.sqlite3*"
remove_glob "${DATA_DIR}/main_agent.sqlite3*"
remove_glob "${DATA_DIR}/backtest_*.sqlite3*"
remove_glob "${DATA_DIR}/pilot_*.sqlite3*"
remove_glob "${DATA_DIR}/smoke_*.sqlite3*"
remove_glob "${DATA_DIR}/test_*.sqlite3*"
remove_glob "${DATA_DIR}/*.corrupt.*"

rm -f "${DATA_DIR}/portfolio.json" "${DATA_DIR}/trades_log.json"
rm -f "${DATA_DIR}/backtest_"*.json 2>/dev/null || true

if [[ -d "${DATA_DIR}/logs" ]]; then
  find "${DATA_DIR}/logs" -maxdepth 1 -type f -name '*.log' -delete 2>/dev/null || true
  log "Очищены ${DATA_DIR}/logs/*.log"
fi

log "Готово. DATA_DIR=${DATA_DIR} — пустые БД создадутся при preflight/ingest."
