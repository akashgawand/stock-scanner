#!/usr/bin/env bash
# ---------------------------------------------------------------------------
# One-shot local setup for the Purple Setup Scanner backend.
#
# Idempotent: safe to run as many times as you like. It will
#   1. create the virtualenv at <repo>/.venv if it is missing,
#   2. install services/scanner/requirements-dev.txt into it,
#   3. copy .env.example to .env if .env does not exist (NEVER overwrites),
#   4. warn if TOKEN_ENCRYPTION_KEY is still blank,
#   5. run "alembic upgrade head".
#
# Works in Git Bash on Windows and in a normal Linux/macOS shell.
#
# Usage:
#     ./scripts/setup_backend.sh
#     ./scripts/setup_backend.sh --skip-migrations
# ---------------------------------------------------------------------------
set -euo pipefail

SKIP_MIGRATIONS=0
for arg in "$@"; do
  case "$arg" in
    --skip-migrations) SKIP_MIGRATIONS=1 ;;
    -h|--help)
      sed -n '2,20p' "$0"
      exit 0
      ;;
    *)
      echo "Unknown option: $arg" >&2
      exit 2
      ;;
  esac
done

# --- Small helpers ---------------------------------------------------------

step() { printf '\033[36m==> %s\033[0m\n' "$*"; }
ok()   { printf '\033[32m    %s\033[0m\n' "$*"; }
warn() { printf '\033[33m!!  %s\033[0m\n' "$*"; }

# --- Locate the repository -------------------------------------------------

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd -- "$SCRIPT_DIR/.." && pwd)"
SCANNER_DIR="$REPO_ROOT/services/scanner"
VENV_DIR="$REPO_ROOT/.venv"
REQUIREMENTS="$SCANNER_DIR/requirements-dev.txt"
ENV_EXAMPLE="$REPO_ROOT/.env.example"
ENV_FILE="$REPO_ROOT/.env"

# Windows virtualenvs put the interpreter in Scripts/, POSIX ones in bin/.
if [[ -x "$VENV_DIR/Scripts/python.exe" ]]; then
  VENV_PY="$VENV_DIR/Scripts/python.exe"
elif [[ -x "$VENV_DIR/bin/python" ]]; then
  VENV_PY="$VENV_DIR/bin/python"
else
  VENV_PY=""
fi

echo
printf '\033[35mPurple Setup Scanner - backend setup\033[0m\n'
echo "Repository: $REPO_ROOT"
echo

[[ -f "$REQUIREMENTS" ]] || {
  echo "Cannot find $REQUIREMENTS. Run this script from inside the repository." >&2
  exit 1
}

# --- 1. Virtualenv ---------------------------------------------------------

if [[ -n "$VENV_PY" ]]; then
  step "Virtualenv already present, reusing it"
  ok "$VENV_PY"
else
  step "Creating virtualenv at .venv"
  BOOTSTRAP_PY=""
  if command -v py >/dev/null 2>&1; then
    # Windows Python launcher (available in Git Bash too).
    BOOTSTRAP_PY="py -3.13"
  elif command -v python3.13 >/dev/null 2>&1; then
    BOOTSTRAP_PY="python3.13"
  elif command -v python3.12 >/dev/null 2>&1; then
    BOOTSTRAP_PY="python3.12"
  elif command -v python3 >/dev/null 2>&1; then
    warn "Neither python3.13 nor python3.12 found; falling back to python3."
    BOOTSTRAP_PY="python3"
  else
    echo "No Python interpreter found. Install Python 3.12 or newer, then re-run." >&2
    exit 1
  fi
  # shellcheck disable=SC2086
  $BOOTSTRAP_PY -m venv "$VENV_DIR"

  if [[ -x "$VENV_DIR/Scripts/python.exe" ]]; then
    VENV_PY="$VENV_DIR/Scripts/python.exe"
  else
    VENV_PY="$VENV_DIR/bin/python"
  fi
  ok "Created $VENV_DIR"
fi

ok "Interpreter: $("$VENV_PY" --version 2>&1)"

# --- 2. Dependencies -------------------------------------------------------

step "Installing backend dependencies (requirements-dev.txt)"
"$VENV_PY" -m pip install --upgrade pip
"$VENV_PY" -m pip install -r "$REQUIREMENTS"
ok "Dependencies installed"

# --- 3. .env ---------------------------------------------------------------

step "Checking .env"
if [[ -f "$ENV_FILE" ]]; then
  ok ".env already exists - left untouched"
elif [[ -f "$ENV_EXAMPLE" ]]; then
  cp "$ENV_EXAMPLE" "$ENV_FILE"
  ok "Created .env from .env.example"
else
  warn "No .env and no .env.example found. Create .env by hand - see docs/SETUP.md."
fi

# --- 4. TOKEN_ENCRYPTION_KEY ----------------------------------------------

if [[ -f "$ENV_FILE" ]] && grep -Eq '^[[:space:]]*TOKEN_ENCRYPTION_KEY[[:space:]]*=[[:space:]]*[^[:space:]]+' "$ENV_FILE"; then
  ok "TOKEN_ENCRYPTION_KEY is set"
else
  warn "TOKEN_ENCRYPTION_KEY is blank in .env."
  warn "Upstox tokens are encrypted at rest, so the backend needs this key."
  warn "Generate one with:"
  warn "    $VENV_PY scripts/generate_key.py"
  warn "then paste it into .env as  TOKEN_ENCRYPTION_KEY=<value>"
fi

# --- 5. Migrations ---------------------------------------------------------

if [[ "$SKIP_MIGRATIONS" -eq 1 ]]; then
  step "Skipping database migrations (--skip-migrations)"
else
  step "Applying database migrations (alembic upgrade head)"
  if (cd "$SCANNER_DIR" && "$VENV_PY" -m alembic upgrade head); then
    ok "Database schema is up to date"
  else
    warn "Migrations failed. Common causes:"
    warn "  * the database does not exist yet ->"
    warn "      psql -U postgres -h localhost -c \"CREATE DATABASE purple_scanner;\""
    warn "  * PostgreSQL is not running, or DATABASE_URL in .env is wrong"
    warn "  * the wrong password in DATABASE_URL (password authentication failed)"
    warn "See docs/SETUP.md -> Troubleshooting."
    exit 1
  fi
fi

echo
printf '\033[32mBackend setup complete.\033[0m\n'
echo "Start the API with:"
echo "    cd services/scanner"
echo "    $VENV_PY -m uvicorn app.main:app --reload --port 8000"
echo
