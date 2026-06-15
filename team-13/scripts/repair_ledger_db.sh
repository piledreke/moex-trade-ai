#!/usr/bin/env bash
# Repair corrupted main_agent.sqlite3 (ledger) after WAL/disk issues on Docker volume.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DATA_DIR="${DATA_DIR:-${SCRIPT_DIR}/../data}"
DB="${DATA_DIR}/main_agent.sqlite3"
RECOVERED="${DATA_DIR}/main_agent_recovered.sqlite3"

log() { printf '\033[1;34m[repair]\033[0m %s\n' "$*"; }
err() { printf '\033[1;31m[repair]\033[0m %s\n' "$*" >&2; }

if [[ ! -f "$DB" ]]; then
  err "Нет файла ${DB}"
  exit 1
fi

log "Остановка moex-trade-stack..."
docker rm -f moex-trade-stack 2>/dev/null || true

stamp=$(date +%Y%m%d_%H%M%S)
backup="${DB}.corrupt.${stamp}"
log "Бэкап → ${backup}"
cp "$DB" "$backup"
rm -f "${DB}-wal" "${DB}-shm" "${backup}-wal" "${backup}-shm" 2>/dev/null || true

log "SQLite .recover..."
if ! sqlite3 "$DB" ".recover" 2>/dev/null | sqlite3 "$RECOVERED"; then
  err "recover failed"
  exit 1
fi

check=$(sqlite3 "$RECOVERED" "PRAGMA integrity_check;" | head -1)
if [[ "$check" != "ok" ]]; then
  err "integrity_check: ${check}"
  exit 1
fi

mv "$DB" "${DB}.broken.${stamp}"
mv "$RECOVERED" "$DB"
rm -f "${DB}-wal" "${DB}-shm"
log "Готово: ${DB} восстановлен (integrity ok). Запустите стек: ./team-13/start_stack.sh --docker ..."
