#!/usr/bin/env bash
# Runs the tests against their own PostgreSQL clusters and Redis, so development data is never touched.
#   scripts/test.sh unit | integration [pytest args] | e2e [playwright args] | all
set -euo pipefail
cd "$(dirname "$0")/.."
export QP_LOCAL_DIR="$PWD/.local-test" QP_MAIN_PORT=5450 QP_SANDBOX_PORT=5451 QP_REDIS_PORT=6391
export QP_ENVIRONMENT=test QP_LOG_LEVEL=WARNING
export QP_APP_DSN=postgresql://qp_app:qp_app_dev@127.0.0.1:5450/querypilot
export QP_SOURCE_DSN=postgresql://qp_reader:qp_reader_dev@127.0.0.1:5450/shop
export QP_SOURCE_OWNER_DSN=postgresql://shop_owner:shop_owner_dev@127.0.0.1:5450/shop
export QP_SANDBOX_DSN=postgresql://qp_sandbox:qp_sandbox_dev@127.0.0.1:5451/postgres
export QP_REDIS_URL=redis://127.0.0.1:6391/0
backend() { (cd backend && uv run -q "$@"); }
unit() { backend pytest -q -n auto -m "not integration" "$@"; }
databases() { scripts/local.sh reset; backend querypilot migrate; backend querypilot seed --size small; }
integration() { databases; backend pytest -q -m integration --durations=8 "$@"; }
e2e() {
  databases
  export QP_API_URL=http://127.0.0.1:8010
  local pids=()
  trap 'kill "${pids[@]}" 2>/dev/null || true' EXIT
  (cd backend && exec .venv/bin/querypilot worker) > /tmp/qp-e2e-worker.log 2>&1 & pids+=($!)
  (cd backend && exec .venv/bin/querypilot api --port 8010) > /tmp/qp-e2e-api.log 2>&1 & pids+=($!)
  [ -f frontend/.next/standalone/server.js ] || (cd frontend && npm run build)
  mkdir -p frontend/.next/standalone/.next && cp -r frontend/public frontend/.next/standalone/ && cp -r frontend/.next/static frontend/.next/standalone/.next/
  (cd frontend && PORT=3010 HOSTNAME=127.0.0.1 exec node .next/standalone/server.js) > /tmp/qp-e2e-web.log 2>&1 & pids+=($!)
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
