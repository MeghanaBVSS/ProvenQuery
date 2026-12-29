#!/usr/bin/env bash
# Creates the metadata database and the read-only demo "production" database.
# Runs inside the postgres container (docker-entrypoint-initdb.d) and from scripts/local.sh.
set -euo pipefail
P=(psql -v ON_ERROR_STOP=1 --username "${POSTGRES_USER:-postgres}")
"${P[@]}" --dbname postgres \
  -v app_pw="${PQ_APP_PASSWORD:-pq_app_dev}" -v owner_pw="${PQ_SHOP_OWNER_PASSWORD:-shop_owner_dev}" \
  -v reader_pw="${PQ_READER_PASSWORD:-pq_reader_dev}" <<'SQL'
CREATE ROLE pq_app     LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD :'app_pw';
CREATE ROLE shop_owner LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD :'owner_pw';
-- The only role ProvenQuery ever uses against a source database.
CREATE ROLE pq_reader  LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE CONNECTION LIMIT 10 PASSWORD :'reader_pw';
ALTER ROLE pq_reader SET default_transaction_read_only = on;
ALTER ROLE pq_reader SET statement_timeout = '60s';
ALTER ROLE pq_reader SET lock_timeout = '2s';
CREATE DATABASE provenquery OWNER pq_app;
CREATE DATABASE shop OWNER shop_owner;
REVOKE ALL ON DATABASE provenquery, shop FROM PUBLIC;
GRANT CONNECT ON DATABASE shop TO pq_reader;
SQL
"${P[@]}" --dbname provenquery -c 'CREATE EXTENSION IF NOT EXISTS vector'
"${P[@]}" --dbname shop <<'SQL'
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT ALL ON SCHEMA public TO shop_owner;
GRANT USAGE ON SCHEMA public TO pq_reader;
ALTER DEFAULT PRIVILEGES FOR ROLE shop_owner IN SCHEMA public GRANT SELECT ON TABLES TO pq_reader;
ALTER DEFAULT PRIVILEGES FOR ROLE shop_owner IN SCHEMA public GRANT SELECT ON SEQUENCES TO pq_reader;
SQL
