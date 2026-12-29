#!/usr/bin/env bash
# Runs ProvenQuery without Docker, using as little disk as it can. Works on Linux, WSL and macOS.
#   scripts/start.sh            prepare what is missing, then run until Ctrl-C
#   scripts/start.sh prepare    only prepare
# Build-only packages are deleted after the build. Use scripts/dev.sh to work on the code.
set -euo pipefail
cd "$(dirname "$0")/.."
export PATH="$PWD/.node/bin:$HOME/.local/bin:$PATH" OBJC_DISABLE_INITIALIZE_FORK_SAFETY=YES
WEB_PORT="${PQ_WEB_PORT:-3000}"; SITE=frontend/.next/standalone
running() { curl -sf -o /dev/null "http://127.0.0.1:$1"; }

if running "$WEB_PORT/api/health/live"; then echo "ProvenQuery is already running on http://localhost:$WEB_PORT"; exit 0; fi
missing=()
for tool in uv node npm redis-server curl git; do command -v "$tool" >/dev/null || missing+=("$tool"); done
scripts/local.sh bin >/dev/null 2>&1 || missing+=("postgresql with pgvector")
if [ "${#missing[@]}" -gt 0 ]; then
  echo "Missing: ${missing[*]}" >&2
  if [ "$(uname)" = Darwin ]; then echo "Install with: brew install uv node redis postgresql@18 pgvector" >&2
  else echo "Install with: scripts/install-ubuntu.sh (Ubuntu 24.04, also inside WSL)" >&2; fi
  exit 1
fi
PGBIN="$(scripts/local.sh bin)"; export PGBIN PATH="$PGBIN:$PATH"

(cd backend && uv sync -q --frozen --no-dev)
version="$(git rev-parse HEAD:frontend)"
if [ "$(cat "$SITE/.version" 2>/dev/null || true)" != "$version" ]; then
  echo "Building the web app. This happens once and takes a few minutes."
  (cd frontend && npm ci --no-audit --no-fund --loglevel=error --cache .npm-cache && npm run build)
  cp -R frontend/public "$SITE/"; cp -R frontend/.next/static "$SITE/.next/"
  echo "$version" > "$SITE/.version"
  rm -rf frontend/node_modules frontend/.npm-cache frontend/.next/cache
fi
scripts/local.sh up
stop() { trap - EXIT INT TERM; [ -z "${pids:-}" ] || kill $pids 2>/dev/null || true; wait 2>/dev/null || true; scripts/local.sh down; }
trap stop EXIT; trap 'exit 0' INT TERM
(cd backend && .venv/bin/provenquery migrate && .venv/bin/provenquery seed --if-empty --size "${PQ_DATASET_SIZE:-small}")
[ "${1:-}" = prepare ] && exit 0

LOG="$PWD/.local/app.log"; : > "$LOG"
(cd backend && exec .venv/bin/provenquery worker >> "$LOG" 2>&1) & pids=$!
(cd backend && exec .venv/bin/provenquery api >> "$LOG" 2>&1) & pids="$pids $!"
(cd "$SITE" && PORT="$WEB_PORT" HOSTNAME=127.0.0.1 exec node server.js >> "$LOG" 2>&1) & pids="$pids $!"
for _ in $(seq 60); do running "$WEB_PORT/api/health/ready" && break; sleep 1; done
running "$WEB_PORT/api/health/ready" || { echo "It did not start. The last lines of $LOG:" >&2; tail -20 "$LOG" >&2; exit 1; }
echo; echo "ProvenQuery is ready: http://localhost:$WEB_PORT   (Ctrl-C stops it, log in .local/app.log)"
wait
