#!/usr/bin/env bash
# Runs the tests against their own PostgreSQL clusters and Redis, so development data is never touched.
#   scripts/test.sh unit | integration [pytest args] | e2e [playwright args] | all
set -euo pipefail
cd "$(dirname "$0")/.."
export PQ_LOCAL_DIR="$PWD/.local-test" PQ_MAIN_PORT=5450 PQ_SANDBOX_PORT=5451 PQ_REDIS_PORT=6391
export PQ_ENVIRONMENT=test PQ_LOG_LEVEL=WARNING
export PQ_APP_DSN=postgresql://pq_app:pq_app_dev@127.0.0.1:5450/provenquery
export PQ_SOURCE_DSN=postgresql://pq_reader:pq_reader_dev@127.0.0.1:5450/shop
export PQ_SOURCE_OWNER_DSN=postgresql://shop_owner:shop_owner_dev@127.0.0.1:5450/shop
export PQ_SANDBOX_DSN=postgresql://pq_sandbox:pq_sandbox_dev@127.0.0.1:5451/postgres
export PQ_REDIS_URL=redis://127.0.0.1:6391/0
backend() { (cd backend && uv run -q "$@"); }
unit() { backend pytest -q -n auto -m "not integration" "$@"; }
databases() { scripts/local.sh reset; backend provenquery migrate; backend provenquery seed --size small; }
integration() { databases; backend pytest -q -m integration --durations=8 "$@"; }
e2e() {
  databases
  export PQ_API_URL=http://127.0.0.1:8010
  local pids=()
  trap 'kill "${pids[@]}" 2>/dev/null || true' EXIT
  (cd backend && exec .venv/bin/provenquery worker) > /tmp/pq-e2e-worker.log 2>&1 & pids+=($!)
  (cd backend && exec .venv/bin/provenquery api --port 8010) > /tmp/pq-e2e-api.log 2>&1 & pids+=($!)
  [ -f frontend/.next/standalone/server.js ] || (cd frontend && npm run build)
  mkdir -p frontend/.next/standalone/.next && cp -r frontend/public frontend/.next/standalone/ && cp -r frontend/.next/static frontend/.next/standalone/.next/
  (cd frontend && PORT=3010 HOSTNAME=127.0.0.1 exec node .next/standalone/server.js) > /tmp/pq-e2e-web.log 2>&1 & pids+=($!)
  for _ in $(seq 60); do curl -sf http://127.0.0.1:3010/api/health/ready >/dev/null && break; sleep 0.5; done
  (cd frontend && E2E_URL=http://127.0.0.1:3010 npx playwright test "$@")
}
case "${1:-all}" in
  unit) shift; unit "$@" ;;
  integration) shift; integration "$@" ;;
  e2e) shift; e2e "$@" ;;
  all) unit; integration; e2e ;;
  *) echo "usage: $0 unit|integration|e2e|all" >&2; exit 2 ;;
esac
