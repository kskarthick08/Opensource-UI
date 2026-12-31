#!/bin/sh
# Runs once on first database initialisation (docker-entrypoint-initdb.d).
# Creates the read-only role used by the rag MCP server. Table grants are applied by
# backend/sql/0003_rag_readonly_grants.sql after the tables exist.
set -eu

: "${RAG_DB_PASSWORD:?RAG_DB_PASSWORD must be set}"

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<EOSQL
DO \$\$
BEGIN
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'moa_rag_ro') THEN
    CREATE ROLE moa_rag_ro LOGIN PASSWORD '${RAG_DB_PASSWORD}';
  END IF;
END
\$\$;
GRANT CONNECT ON DATABASE "$POSTGRES_DB" TO moa_rag_ro;
EOSQL
