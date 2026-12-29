#!/usr/bin/env bash
# Starts everything natively: databases, API (:8000), worker and web app (:3000). Ctrl-C stops API, worker and web.
set -euo pipefail
cd "$(dirname "$0")/.."
scripts/local.sh up
(cd backend && uv sync -q && uv run -q querypilot migrate && uv run -q querypilot seed --if-empty --size "${QP_DATASET_SIZE:-medium}")
trap 'kill 0' EXIT
(cd backend && exec uv run -q querypilot worker) &
(cd backend && exec uv run -q querypilot api) &
(cd frontend && { [ -d node_modules ] || npm ci; } && exec npm run dev) &
wait
