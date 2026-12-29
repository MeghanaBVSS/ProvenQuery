#!/usr/bin/env bash
# Runs PostgreSQL (x2) and Redis natively, for machines without Docker.
#   scripts/local.sh up | down | status | reset | bin
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"; D="${PQ_LOCAL_DIR:-$ROOT/.local}"
if [ -z "${PGBIN:-}" ]; then # the newest server that has pgvector
  for b in $(ls -d /usr/lib/postgresql/*/bin /opt/homebrew/opt/postgresql@*/bin /usr/local/opt/postgresql@*/bin 2>/dev/null | sort -V); do
    if [ -f "$("$b/pg_config" --sharedir 2>/dev/null)/extension/vector.control" ] || [ -f "/usr/share/postgresql/$(basename "$(dirname "$b")")/extension/vector.control" ]; then PGBIN="$b"; fi
  done
fi
[ -n "${PGBIN:-}" ] || { echo "No PostgreSQL with pgvector found" >&2; exit 1; }
export PATH="$PGBIN:$PATH"
MAIN_PORT="${PQ_MAIN_PORT:-5440}"; SBX_PORT="${PQ_SANDBOX_PORT:-5441}"; REDIS_PORT="${PQ_REDIS_PORT:-6390}"
LOCALE=C; if locale -a 2>/dev/null | grep -qi "^C.utf-\?8$"; then LOCALE=C.UTF-8; fi
as_pg() { if [ "$(id -u)" = 0 ]; then runuser -u postgres -- "$@"; else "$@"; fi; }
mkdir -p "$D"; [ "$(id -u)" = 0 ] && chown postgres "$D"
start() { # name port extra-conf init-script
  local dir="$D/$1"
  if [ ! -f "$dir/PG_VERSION" ]; then
    as_pg "$PGBIN/initdb" -D "$dir" -U postgres --auth-local=trust --auth-host=scram-sha-256 -E UTF8 --locale="$LOCALE" >/dev/null
    if [ -n "$3" ]; then as_pg sh -c "cat '$3' >> '$dir/postgresql.conf'"; fi
    local fresh=1
  fi
  as_pg "$PGBIN/pg_ctl" -D "$dir" status >/dev/null 2>&1 || \
    as_pg "$PGBIN/pg_ctl" -D "$dir" -w -l "$dir/server.log" -o "-p $2 -k $D -c listen_addresses=127.0.0.1" start >/dev/null
  if [ "${fresh:-}" = 1 ]; then PGHOST="$D" PGPORT="$2" bash "$4" >/dev/null; fi
}
case "${1:-up}" in
  up)
    start main "$MAIN_PORT" "" "$ROOT/infra/postgres/init-main.sh"
    start sandbox "$SBX_PORT" "$ROOT/infra/postgres/sandbox.conf" "$ROOT/infra/postgres/init-sandbox.sh"
    redis-cli -p "$REDIS_PORT" ping >/dev/null 2>&1 || redis-server --port "$REDIS_PORT" --bind 127.0.0.1 --save "" --daemonize yes --dir /tmp >/dev/null
    echo "main :$MAIN_PORT  sandbox :$SBX_PORT  redis :$REDIS_PORT" ;;
  down)
    for n in main sandbox; do as_pg "$PGBIN/pg_ctl" -D "$D/$n" -m fast stop >/dev/null 2>&1 || true; done
    redis-cli -p "$REDIS_PORT" shutdown nosave 2>/dev/null || true ;;
  status) for n in main sandbox; do as_pg "$PGBIN/pg_ctl" -D "$D/$n" status | head -1 || true; done; redis-cli -p "$REDIS_PORT" ping ;;
  bin) echo "$PGBIN" ;;
  reset) "$0" down; rm -rf "$D/main" "$D/sandbox"; "$0" up ;;
  *) echo "usage: $0 up|down|status|reset|bin" >&2; exit 2 ;;
esac
