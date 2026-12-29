#!/usr/bin/env bash
# The sandbox server holds only disposable clones. Its role can create databases here and nothing else.
set -euo pipefail
psql -v ON_ERROR_STOP=1 --username "${POSTGRES_USER:-postgres}" --dbname postgres \
  -v sbx_pw="${QP_SANDBOX_PASSWORD:-qp_sandbox_dev}" <<'SQL'
CREATE ROLE qp_sandbox LOGIN NOSUPERUSER NOCREATEROLE CREATEDB CONNECTION LIMIT 20 PASSWORD :'sbx_pw';
ALTER ROLE qp_sandbox SET lock_timeout = '5s';
ALTER ROLE qp_sandbox SET idle_in_transaction_session_timeout = '10min';
SQL
