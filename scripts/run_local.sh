#!/usr/bin/env bash
# ---------------------------------------------------------------------------
# Run the Purple Setup Scanner backend and frontend together.
#
#   * FastAPI / uvicorn   -> http://localhost:8000   (API + docs at /docs)
#   * Next.js dev server  -> http://localhost:3000   (the UI)
#
# Each process writes its own log file under tmp/logs/ so the two output
# streams do not interleave. Ctrl-C stops both, including the children that
# "uvicorn --reload" and "next dev" spawn. (tmp/ is already in .gitignore.)
#
# Works in Git Bash on Windows and in a normal Linux/macOS shell.
#
# Usage:
#     ./scripts/run_local.sh
#     ./scripts/run_local.sh --api-port 8080 --web-port 3001
#     ./scripts/run_local.sh --backend-only
#     ./scripts/run_local.sh --frontend-only
# ---------------------------------------------------------------------------
set -euo pipefail

API_PORT=8000
WEB_PORT=3000
RUN_BACKEND=1
RUN_FRONTEND=1

while [[ $# -gt 0 ]]; do
  case "$1" in
    --api-port)      API_PORT="$2"; shift 2 ;;
    --web-port)      WEB_PORT="$2"; shift 2 ;;
    --backend-only)  RUN_FRONTEND=0; shift ;;
    --frontend-only) RUN_BACKEND=0; shift ;;
    -h|--help)       sed -n '2,20p' "$0"; exit 0 ;;
    *) echo "Unknown option: $1" >&2; exit 2 ;;
  esac
done

step() { printf '\033[36m==> %s\033[0m\n' "$*"; }
ok()   { printf '\033[32m    %s\033[0m\n' "$*"; }
warn() { printf '\033[33m!!  %s\033[0m\n' "$*"; }

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd -- "$SCRIPT_DIR/.." && pwd)"
SCANNER_DIR="$REPO_ROOT/services/scanner"
WEB_DIR="$REPO_ROOT/apps/web"
LOG_DIR="$REPO_ROOT/tmp/logs"

if [[ -x "$REPO_ROOT/.venv/Scripts/python.exe" ]]; then
  VENV_PY="$REPO_ROOT/.venv/Scripts/python.exe"
elif [[ -x "$REPO_ROOT/.venv/bin/python" ]]; then
  VENV_PY="$REPO_ROOT/.venv/bin/python"
else
  VENV_PY=""
fi

echo
printf '\033[35mPurple Setup Scanner - local dev\033[0m\n'
echo "Repository: $REPO_ROOT"
echo

# --- Preflight -------------------------------------------------------------

if [[ "$RUN_BACKEND" -eq 1 && -z "$VENV_PY" ]]; then
  echo "Virtualenv not found at $REPO_ROOT/.venv. Run ./scripts/setup_backend.sh first." >&2
  exit 1
fi
if [[ "$RUN_FRONTEND" -eq 1 && ! -f "$WEB_DIR/package.json" ]]; then
  echo "apps/web/package.json not found. The web app has not been created yet." >&2
  exit 1
fi
if [[ "$RUN_FRONTEND" -eq 1 && ! -d "$WEB_DIR/node_modules" ]]; then
  warn "apps/web/node_modules is missing. Run ./scripts/setup_frontend.sh first."
fi

mkdir -p "$LOG_DIR"
API_LOG="$LOG_DIR/backend.log"
WEB_LOG="$LOG_DIR/frontend.log"

PIDS=()
NAMES=()
LOGS=()

# Kill a process and everything it spawned. uvicorn --reload and next dev both
# fork children that keep the port bound if only the parent is signalled.
#
# On Git Bash the shell's $! is an MSYS pid, which taskkill does not understand,
# so the Windows pid is looked up from `ps -W` (column 4 is WINPID) first.
kill_tree() {
  local pid="$1"
  local winpid=""

  if command -v taskkill >/dev/null 2>&1 && command -v ps >/dev/null 2>&1; then
    winpid="$(ps -W 2>/dev/null | awk -v p="$pid" '$1 == p { print $4; exit }')"
    if [[ -n "$winpid" && "$winpid" != "0" ]]; then
      # // stops MSYS from rewriting the /flags into filesystem paths.
      taskkill //PID "$winpid" //T //F >/dev/null 2>&1 || true
    fi
  fi

  # POSIX path, and the fallback when the WINPID lookup found nothing.
  pkill -TERM -P "$pid" >/dev/null 2>&1 || true
  kill -TERM "$pid" >/dev/null 2>&1 || true
}

cleanup() {
  trap - INT TERM EXIT
  echo
  step "Shutting down"
  local i
  for i in "${!PIDS[@]}"; do
    kill_tree "${PIDS[$i]}"
  done
  wait 2>/dev/null || true
  ok "Stopped."
  echo
}
trap cleanup INT TERM EXIT

# --- Start -----------------------------------------------------------------

if [[ "$RUN_BACKEND" -eq 1 ]]; then
  step "Starting FastAPI backend on port $API_PORT"
  : > "$API_LOG"
  (
    cd "$SCANNER_DIR"
    exec "$VENV_PY" -m uvicorn app.main:app --reload --port "$API_PORT"
  ) >"$API_LOG" 2>&1 &
  PIDS+=("$!"); NAMES+=("backend"); LOGS+=("$API_LOG")
  ok "log: $API_LOG"
fi

if [[ "$RUN_FRONTEND" -eq 1 ]]; then
  step "Starting Next.js dev server on port $WEB_PORT"
  : > "$WEB_LOG"
  (
    cd "$WEB_DIR"
    exec npm run dev -- --port "$WEB_PORT"
  ) >"$WEB_LOG" 2>&1 &
  PIDS+=("$!"); NAMES+=("frontend"); LOGS+=("$WEB_LOG")
  ok "log: $WEB_LOG"
fi

echo
if [[ "$RUN_BACKEND" -eq 1 ]]; then
  printf '\033[32m  API    http://localhost:%s\033[0m\n' "$API_PORT"
  printf '\033[32m  Docs   http://localhost:%s/docs\033[0m\n' "$API_PORT"
fi
if [[ "$RUN_FRONTEND" -eq 1 ]]; then
  printf '\033[32m  UI     http://localhost:%s\033[0m\n' "$WEB_PORT"
fi
echo
printf '\033[33mPress Ctrl-C to stop both.\033[0m\n'
echo

# --- Supervise -------------------------------------------------------------

while true; do
  for i in "${!PIDS[@]}"; do
    if ! kill -0 "${PIDS[$i]}" 2>/dev/null; then
      warn "${NAMES[$i]} exited. Last 30 log lines:"
      tail -n 30 "${LOGS[$i]}" | sed 's/^/    /'
      exit 1
    fi
  done
  sleep 1
done
