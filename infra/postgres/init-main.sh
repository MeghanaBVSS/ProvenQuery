#!/usr/bin/env bash
# Creates the metadata database and the read-only demo "production" database.
# Runs inside the postgres container (docker-entrypoint-initdb.d) and from scripts/local.sh.
set -euo pipefail
P=(psql -v ON_ERROR_STOP=1 --username "${POSTGRES_USER:-postgres}")
"${P[@]}" --dbname postgres \
  -v app_pw="${QP_APP_PASSWORD:-qp_app_dev}" -v owner_pw="${QP_SHOP_OWNER_PASSWORD:-shop_owner_dev}" \
  -v reader_pw="${QP_READER_PASSWORD:-qp_reader_dev}" <<'SQL'
CREATE ROLE qp_app     LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD :'app_pw';
CREATE ROLE shop_owner LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD :'owner_pw';
-- The only role QueryPilot ever uses against a source database.
CREATE ROLE qp_reader  LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE CONNECTION LIMIT 10 PASSWORD :'reader_pw';
ALTER ROLE qp_reader SET default_transaction_read_only = on;
ALTER ROLE qp_reader SET statement_timeout = '60s';
ALTER ROLE qp_reader SET lock_timeout = '2s';
CREATE DATABASE querypilot OWNER qp_app;
CREATE DATABASE shop OWNER shop_owner;
REVOKE ALL ON DATABASE querypilot, shop FROM PUBLIC;
GRANT CONNECT ON DATABASE shop TO qp_reader;
SQL
"${P[@]}" --dbname querypilot -c 'CREATE EXTENSION IF NOT EXISTS vector'
"${P[@]}" --dbname shop <<'SQL'
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT ALL ON SCHEMA public TO shop_owner;
GRANT USAGE ON SCHEMA public TO qp_reader;
ALTER DEFAULT PRIVILEGES FOR ROLE shop_owner IN SCHEMA public GRANT SELECT ON TABLES TO qp_reader;
ALTER DEFAULT PRIVILEGES FOR ROLE shop_owner IN SCHEMA public GRANT SELECT ON SEQUENCES TO qp_reader;
SQL
