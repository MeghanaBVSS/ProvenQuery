#!/usr/bin/env bash
# Starts everything natively: databases, API (:8000), worker and web app (:3000). Ctrl-C stops API, worker and web.
set -euo pipefail
cd "$(dirname "$0")/.."
scripts/local.sh up
(cd backend && uv sync -q && uv run -q provenquery migrate && uv run -q provenquery seed --if-empty --size "${PQ_DATASET_SIZE:-medium}")
trap 'kill 0' EXIT
(cd backend && exec uv run -q provenquery worker) &
(cd backend && exec uv run -q provenquery api) &
(cd frontend && { [ -d node_modules ] || npm ci; } && exec npm run dev) &
wait
