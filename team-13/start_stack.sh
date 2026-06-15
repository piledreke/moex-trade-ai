#!/usr/bin/env bash
# =============================================================================
# MoexTrade — полный запуск стека (все воркеры)
#
# Локально (5 процессов через supervisor):
#   ./start_stack.sh
#   ./start_stack.sh --install          # установить зависимости
#   ./start_stack.sh --live             # DRY_RUN=false (реальные заявки!)
#
# Docker (один контейнер, те же воркеры):
#   ./start_stack.sh --docker
#   ./start_stack.sh --docker --build
#   ./start_stack.sh --docker --build --aggressive   # + .env.aggressive overlay
#
# Только проверка окружения:
#   ./start_stack.sh --check
#
# После запуска:
#   API / health : http://127.0.0.1:9000/health
#   Dashboard    : http://127.0.0.1:8050
#   News API     : http://127.0.0.1:8090/health
#   Tech API     : http://127.0.0.1:8080/health
# =============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"

TRADER_DIR="${TRADER_DIR:-${SCRIPT_DIR}}"
NEWS_DIR="${NEWS_DIR:-${PROJECT_ROOT}/BraveShamanBot}"
MOEX_DIR="${MOEX_DIR:-${PROJECT_ROOT}/MoexTradingAgent}"
DATA_DIR="${DATA_DIR:-${TRADER_DIR}/data}"
ENV_FILE="${ENV_FILE:-${TRADER_DIR}/.env}"
AGENT_SCHEDULING_FILE="${AGENT_SCHEDULING_FILE:-${TRADER_DIR}/.env.agent_scheduling}"
PILOT_ENV_FILE="${PILOT_ENV_FILE:-${TRADER_DIR}/.env.aggressive}"

DOCKER_IMAGE="${DOCKER_IMAGE:-moex-trade-stack}"
DOCKER_CONTAINER="${DOCKER_CONTAINER:-moex-trade-stack}"

DO_INSTALL=false
DO_DOCKER=false
DO_BUILD=false
DO_CHECK_ONLY=false
DO_WAIT=true
DO_LIVE=false
DO_COMPETITION=false
DO_AGGRESSIVE=false
SKIP_CONNECTIVITY=false

usage() {
  sed -n '2,22p' "$0" | sed 's/^# \{0,1\}//'
  echo ""
  echo "Options:"
  echo "  --install       pip install -r requirements-docker.txt"
  echo "  --docker        запуск через Docker"
  echo "  --build         пересобрать образ (с --docker)"
  echo "  --check         только проверки, без запуска"
  echo "  --no-wait       не ждать health после старта"
  echo "  --live          DRY_RUN=false (осторожно!)"
  echo "  --competition   Docker: 4 CPU, 16G RAM (как на конкурсе)"
  echo "  --aggressive    overlay .env.aggressive (ENABLE_AGGRESSIVE_INTRADAY, частые агенты)"
  echo "  --skip-test     не запускать test_connectivity.py"
  echo "  -h, --help"
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --install) DO_INSTALL=true ;;
    --docker) DO_DOCKER=true ;;
    --build) DO_BUILD=true ;;
    --check) DO_CHECK_ONLY=true ;;
    --no-wait) DO_WAIT=false ;;
    --live) DO_LIVE=true ;;
    --competition) DO_COMPETITION=true; DO_DOCKER=true ;;
    --aggressive) DO_AGGRESSIVE=true ;;
    --skip-test) SKIP_CONNECTIVITY=true ;;
    -h|--help) usage; exit 0 ;;
    *) echo "Unknown option: $1" >&2; usage; exit 1 ;;
  esac
  shift
done

log() { printf '\033[1;34m[stack]\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m[stack]\033[0m %s\n' "$*"; }
err() { printf '\033[1;31m[stack]\033[0m %s\n' "$*" >&2; }

source_env_file() {
  local f="$1"
  if [[ ! -f "${f}" ]]; then
    return 1
  fi
  # shellcheck disable=SC1090
  source "${f}"
  return 0
}

load_env() {
  if [[ ! -f "${ENV_FILE}" ]]; then
    err "Нет файла ${ENV_FILE}"
    err "Скопируйте: cp .env.example .env и заполните ключи"
    exit 1
  fi
  set -a
  source_env_file "${ENV_FILE}" || exit 1
  if [[ -f "${AGENT_SCHEDULING_FILE}" ]]; then
    source_env_file "${AGENT_SCHEDULING_FILE}"
  else
    warn "Нет ${AGENT_SCHEDULING_FILE} — частота агентов только из ${ENV_FILE}"
  fi
  if [[ "${DO_AGGRESSIVE}" == true ]]; then
    if [[ -f "${PILOT_ENV_FILE}" ]]; then
      source_env_file "${PILOT_ENV_FILE}"
      log "Агрессивный профиль: ${PILOT_ENV_FILE}"
    else
      err "Режим --aggressive: не найден ${PILOT_ENV_FILE}"
      exit 1
    fi
  fi
  set +a
  export PROJECT_ROOT TRADER_DIR NEWS_DIR MOEX_DIR DATA_DIR
  export TELEGRAM_NEWS_BASE_URL="${TELEGRAM_NEWS_BASE_URL:-http://127.0.0.1:8090}"
  export TECH_ADVISOR_BASE_URL="${TECH_ADVISOR_BASE_URL:-http://127.0.0.1:8080}"
  if [[ "${DO_LIVE}" == true ]]; then
    export DRY_RUN=false
    warn "Режим --live: DRY_RUN=false, заявки могут уйти в ArenaGo"
  fi
}

require_dir() {
  if [[ ! -d "$1" ]]; then
    err "Не найдена директория: $1"
    err "Ожидается монорепо: Project/{team-13,BraveShamanBot,MoexTradingAgent}"
    exit 1
  fi
}

check_env_keys() {
  local missing=()
  [[ -z "${ARENA_TOKEN:-}" ]] && missing+=("ARENA_TOKEN")
  [[ -z "${POLZA_API_KEY_NEWS:-}" ]] && missing+=("POLZA_API_KEY_NEWS")
  [[ -z "${POLZA_API_KEY_MOEX:-}" ]] && missing+=("POLZA_API_KEY_MOEX")
  [[ -z "${POLZA_API_KEY_TRADER:-}" ]] && missing+=("POLZA_API_KEY_TRADER")
  [[ -z "${MOEX_ALGOPACK_TOKEN:-}" ]] && missing+=("MOEX_ALGOPACK_TOKEN")
  [[ -z "${TELEGRAM_API_ID:-}" ]] && missing+=("TELEGRAM_API_ID")
  [[ -z "${TELEGRAM_API_HASH:-}" ]] && missing+=("TELEGRAM_API_HASH")
  if [[ ${#missing[@]} -gt 0 ]]; then
    err "В ${ENV_FILE} не заданы: ${missing[*]}"
    exit 1
  fi
}

preflight() {
  log "Проверка окружения..."
  require_dir "${TRADER_DIR}"
  require_dir "${NEWS_DIR}"
  require_dir "${MOEX_DIR}"
  load_env
  check_env_keys
  mkdir -p "${DATA_DIR}" "${DATA_DIR}/logs"

  if ! command -v python3 >/dev/null 2>&1; then
    err "Нужен python3"
    exit 1
  fi

  if ! command -v ffmpeg >/dev/null 2>&1; then
    warn "ffmpeg не найден — транскрипция аудио в Telegram может не работать"
    warn "macOS: brew install ffmpeg"
  fi

  log "TRADER_DIR=${TRADER_DIR}"
  log "NEWS_DIR=${NEWS_DIR}"
  log "MOEX_DIR=${MOEX_DIR}"
  log "DATA_DIR=${DATA_DIR}"
  log "DRY_RUN=${DRY_RUN:-false}  KILL_SWITCH=${KILL_SWITCH:-false}"
  log "ENABLE_POLZA_MOCK=${ENABLE_POLZA_MOCK:-false}"
  log "ENABLE_AGGRESSIVE_INTRADAY=${ENABLE_AGGRESSIVE_INTRADAY:-false}"
  log "CYCLE_INTERVAL_MINUTES=${CYCLE_INTERVAL_MINUTES:-?}  LLM_CALL_BUDGET_PER_HOUR=${LLM_CALL_BUDGET_PER_HOUR:-?}"
}

docker_env_args() {
  local args=(--env-file "${ENV_FILE}")
  if [[ -f "${AGENT_SCHEDULING_FILE}" ]]; then
    args+=(--env-file "${AGENT_SCHEDULING_FILE}")
  fi
  if [[ "${DO_AGGRESSIVE}" == true ]]; then
    args+=(--env-file "${PILOT_ENV_FILE}")
  fi
  printf '%s\n' "${args[@]}"
}

install_deps() {
  log "Установка зависимостей (requirements-docker.txt)..."
  python3 -m pip install -q -r "${TRADER_DIR}/requirements-docker.txt"
}

wait_url() {
  local url="$1"
  local name="$2"
  local max="${3:-120}"
  local i=0
  while [[ $i -lt $max ]]; do
    if curl -fsS --max-time 3 "${url}" >/dev/null 2>&1; then
      log "OK ${name} → ${url}"
      return 0
    fi
    sleep 2
    i=$((i + 2))
  done
  warn "Таймаут ожидания ${name} (${url})"
  return 1
}

wait_for_stack() {
  log "Ожидание готовности сервисов (до ~3 мин)..."
  wait_url "http://127.0.0.1:8090/health" "news_worker" 90 || true
  wait_url "http://127.0.0.1:8080/health" "moex_http" 120 || true
  wait_url "http://127.0.0.1:9000/health" "api_worker" 60 || true
  wait_url "http://127.0.0.1:8050/api/portfolio" "dashboard" 30 || true
}

print_urls() {
  echo ""
  log "Стек запущен. Откройте в браузере:"
  echo "  • Сводный health : http://127.0.0.1:9000/health"
  echo "  • Статус / сделки: http://127.0.0.1:9000/status"
  echo "  • Dashboard      : http://127.0.0.1:8050"
  echo "  • Telegram news  : http://127.0.0.1:8090/health"
  echo "  • Tech advisor   : http://127.0.0.1:8080/health"
  echo ""
  log "Логи воркеров: ${DATA_DIR}/logs/"
  echo "  tail -f ${DATA_DIR}/logs/trader_worker.log"
  echo ""
  if [[ "${DRY_RUN:-false}" == "true" ]]; then
    log "DRY_RUN=true — заявки в ArenaGo не отправляются"
  fi
}

run_connectivity() {
  if [[ "${SKIP_CONNECTIVITY}" == true ]]; then
    return
  fi
  log "Быстрая проверка API (test_connectivity.py)..."
  (cd "${TRADER_DIR}" && python3 test_connectivity.py) || warn "connectivity: есть ошибки (сервисы могут ещё подниматься)"
}

start_local() {
  preflight
  [[ "${DO_INSTALL}" == true ]] && install_deps

  if [[ "${DO_CHECK_ONLY}" == true ]]; then
    run_connectivity
    log "Проверка завершена (--check)"
    exit 0
  fi

  log "Запуск supervisor (news + moex + trader + api + dashboard)..."
  echo ""
  echo "  Воркеры:"
  echo "    news_worker      — Telegram, Whisper STT, HTTP :8090"
  echo "    moex_worker      — ALGOPACK ingest, HTTP :8080"
  echo "    trader_worker    — оркестратор, цикл торговли"
  echo "    api_worker       — сводный API :9000"
  echo "    dashboard_worker — UI :8050"
  echo ""
  echo "  Остановка: Ctrl+C"
  echo ""

  if [[ "${DO_WAIT}" == true ]]; then
    (cd "${TRADER_DIR}" && python3 -m runtime.supervisor) &
    SUP_PID=$!
    sleep 5
    wait_for_stack || true
    run_connectivity || true
    print_urls
    wait "${SUP_PID}"
  else
    cd "${TRADER_DIR}" && exec python3 -m runtime.supervisor
  fi
}

# DNS для docker run: Яндекс из VM часто недоступен — берём резолверы с Mac (VPN/провайдер).
# Переопределение: DOCKER_DNS=77.88.8.8,77.88.8.1 ./start_stack.sh --docker
docker_dns_servers() {
  local servers=()
  if [[ -n "${DOCKER_DNS:-}" ]]; then
    local IFS=,
    read -ra servers <<< "${DOCKER_DNS}"
  elif [[ "$(uname -s)" == "Darwin" ]]; then
    while IFS= read -r ns; do
      [[ -n "$ns" && "$ns" != "127.0.0.1" ]] && servers+=("$ns")
    done < <(scutil --dns 2>/dev/null | awk '/nameserver\[/ {print $3}' | head -2)
  elif [[ -r /etc/resolv.conf ]]; then
    while IFS= read -r ns; do
      [[ -n "$ns" ]] && servers+=("$ns")
    done < <(awk '/^nameserver / {print $2; if (++n>=2) exit}' /etc/resolv.conf)
  fi
  if [[ ${#servers[@]} -eq 0 ]]; then
    servers=(77.88.8.8 77.88.8.1)
  fi
  printf '%s\n' "${servers[@]}"
}

start_docker() {
  preflight
  if ! command -v docker >/dev/null 2>&1; then
    err "Docker не установлен"
    exit 1
  fi

  if [[ "${DO_BUILD}" == true ]] || ! docker image inspect "${DOCKER_IMAGE}" >/dev/null 2>&1; then
    log "Сборка образа ${DOCKER_IMAGE} из ${PROJECT_ROOT}..."
    docker build -f "${TRADER_DIR}/Dockerfile" -t "${DOCKER_IMAGE}" "${PROJECT_ROOT}"
  fi

  docker rm -f "${DOCKER_CONTAINER}" 2>/dev/null || true

  local docker_args=()
  if [[ "${DO_COMPETITION}" == true ]]; then
    docker_args+=(--cpus=4 --memory=16g --memory-swap=16g)
    log "Режим конкурса: 4 vCPU, 16 GB RAM"
  fi

  local env_files=()
  while IFS= read -r line; do env_files+=("$line"); done < <(docker_env_args)
  if [[ "${DO_AGGRESSIVE}" == true ]]; then
    log "Docker env: ${ENV_FILE} + agent_scheduling + ${PILOT_ENV_FILE}"
  else
    log "Docker env: ${ENV_FILE} + agent_scheduling"
  fi

  local dns_servers=()
  while IFS= read -r ns; do
    dns_servers+=("$ns")
  done < <(docker_dns_servers)
  if [[ ${#dns_servers[@]} -eq 2 && "${dns_servers[0]}" == "77.88.8.8" ]]; then
    log "Docker DNS: Яндекс ${dns_servers[*]} (fallback)"
  else
    log "Docker DNS: ${dns_servers[*]} (с хоста)"
  fi
  for ns in "${dns_servers[@]}"; do
    docker_args+=(--dns "$ns")
  done

  local run_env=(-e DATA_DIR=/app/data -e SQLITE_JOURNAL_MODE=DELETE)
  log "Docker: SQLITE_JOURNAL_MODE=DELETE (стабильнее на bind-mount data/)"
  if [[ "${DO_LIVE}" == true ]]; then
    run_env+=(-e DRY_RUN=false)
    log "Docker: DRY_RUN=false (реальные заявки в ArenaGo)"
  fi
  if [[ "${DO_COMPETITION}" == true ]]; then
    run_env+=(-e CANDLE_PREFLIGHT_SKIP=false)
    log "Docker: CANDLE_PREFLIGHT_SKIP=false (полный backfill свечей перед trader)"
  fi

  log "Запуск контейнера ${DOCKER_CONTAINER}..."
  docker run -d --name "${DOCKER_CONTAINER}" \
    "${docker_args[@]}" \
    "${env_files[@]}" \
    "${run_env[@]}" \
    -p 8090:8090 -p 8080:8080 -p 9000:9000 -p 8050:8050 \
    -v "${DATA_DIR}:/app/data" \
    "${DOCKER_IMAGE}"

  if [[ "${DO_WAIT}" == true ]]; then
    sleep 8
    wait_for_stack || true
    run_connectivity || true
  fi
  print_urls
  log "Логи контейнера: docker logs -f ${DOCKER_CONTAINER}"
}

main() {
  if [[ "${DO_DOCKER}" == true ]]; then
    start_docker
  else
    start_local
  fi
}

main
