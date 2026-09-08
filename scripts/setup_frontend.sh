#!/usr/bin/env bash
# ---------------------------------------------------------------------------
# One-shot local setup for the Purple Setup Scanner web frontend.
#
# Idempotent: safe to run repeatedly. It will
#   1. install the Node dependencies in apps/web ("npm ci" when a lockfile
#      exists, otherwise "npm install"),
#   2. create apps/web/.env.local if it is missing - from
#      apps/web/.env.example when that file exists, otherwise from a minimal
#      built-in default. It NEVER overwrites an existing .env.local.
#
# Requires Node.js 20 or newer on PATH. This project is developed on
# Node v20.20.1 with npm 11.16.0.
#
# Usage:
#     ./scripts/setup_frontend.sh
# ---------------------------------------------------------------------------
set -euo pipefail

step() { printf '\033[36m==> %s\033[0m\n' "$*"; }
ok()   { printf '\033[32m    %s\033[0m\n' "$*"; }
warn() { printf '\033[33m!!  %s\033[0m\n' "$*"; }

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd -- "$SCRIPT_DIR/.." && pwd)"
WEB_DIR="$REPO_ROOT/apps/web"
PACKAGE_JSON="$WEB_DIR/package.json"
LOCK_FILE="$WEB_DIR/package-lock.json"
ENV_EXAMPLE="$WEB_DIR/.env.example"
ENV_LOCAL="$WEB_DIR/.env.local"

echo
printf '\033[35mPurple Setup Scanner - frontend setup\033[0m\n'
echo "Repository: $REPO_ROOT"
echo

[[ -f "$PACKAGE_JSON" ]] || {
  echo "Cannot find $PACKAGE_JSON. The web app has not been created yet, or you are outside the repository." >&2
  exit 1
}

command -v node >/dev/null 2>&1 || {
  echo "Node.js is not on PATH. Install Node 20 LTS from https://nodejs.org and re-run." >&2
  exit 1
}

step "Node toolchain"
ok "node $(node --version)"
ok "npm  $(npm --version)"

# --- 1. Dependencies -------------------------------------------------------

cd "$WEB_DIR"
if [[ -f "$LOCK_FILE" ]]; then
  step "Installing Node dependencies (npm ci - lockfile found)"
  if ! npm ci; then
    warn "'npm ci' failed (this happens when the lockfile is out of sync). Retrying with 'npm install'."
    npm install
  fi
else
  step "Installing Node dependencies (npm install - no lockfile yet)"
  npm install
fi
ok "Dependencies installed"
cd "$REPO_ROOT"

# --- 2. apps/web/.env.local ------------------------------------------------

step "Checking apps/web/.env.local"
if [[ -f "$ENV_LOCAL" ]]; then
  ok ".env.local already exists - left untouched"
elif [[ -f "$ENV_EXAMPLE" ]]; then
  cp "$ENV_EXAMPLE" "$ENV_LOCAL"
  ok "Created apps/web/.env.local from apps/web/.env.example"
else
  cat > "$ENV_LOCAL" <<'EOF'
# Base URL of the FastAPI backend. Must be reachable from the BROWSER,
# not just from the Next.js server, because the UI calls it directly.
NEXT_PUBLIC_API_BASE_URL=http://localhost:8000
EOF
  ok "Created apps/web/.env.local with the default API base URL"
  warn "apps/web/.env.example was not found, so a minimal default was written."
fi

echo
printf '\033[32mFrontend setup complete.\033[0m\n'
echo "Start the UI with:"
echo "    cd apps/web"
echo "    npm run dev        # http://localhost:3000"
echo
