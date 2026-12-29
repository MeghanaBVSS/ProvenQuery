#!/usr/bin/env bash
# Optimizes one query through the web server and checks that an improvement was accepted.
set -euo pipefail
url="${1:-http://127.0.0.1:3000}/api/investigations"
json() { python3 -c "import json,sys; d=json.load(sys.stdin); print(*(d.get(k) for k in sys.argv[1:]))" "$@"; }
id=$(curl -sf "$url" -H 'content-type: application/json' -d '{"connection_id":"demo","sql":"SELECT id, status FROM orders WHERE customer_id = 11"}' | json id)
for _ in $(seq 120); do
  state=$(curl -sf "$url/$id" | json status speedup)
  case "$state" in "completed None"|failed*|cancelled*) break ;; completed*) echo "$state"; exit 0 ;; esac
  sleep 2
done
echo "$state" >&2; exit 1
