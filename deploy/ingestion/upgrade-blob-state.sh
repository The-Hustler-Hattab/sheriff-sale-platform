#!/usr/bin/env bash
# Existing 0010 installation only. Run with separate migration and grant approval.
set -euo pipefail
export PGUSER=app PGDATABASE=llc PGHOST=127.0.0.1 PGPORT=15432 PGSSLMODE=require POSTGRES_SCHEMA=sheriff_sale_platform
kubectl -n database port-forward --address=127.0.0.1 service/postgres-prod-rw 15432:5432 &
forward=$!
trap 'kill "$forward" 2>/dev/null || true; unset POSTGRES_URL PGPASSWORD' EXIT
for _ in {1..30}; do kill -0 "$forward"; pg_isready -q && break; sleep 1; done
read -rsp 'Existing app database password: ' PGPASSWORD
echo
export PGPASSWORD
target=$(psql -XAtv ON_ERROR_STOP=1 -c "SELECT current_database(),current_user,current_setting('cluster_name'),pg_is_in_recovery(),version_num FROM sheriff_sale_platform.sheriff_alembic_version")
case "$target" in 'llc|app|postgres-prod|f|0010_sheriff_sync'|'llc|app|postgres-prod|f|0011_blob_sync') ;; *) echo 'Unexpected database identity or revision'; exit 1 ;; esac
POSTGRES_URL=$(python3 -c 'import os; from urllib.parse import quote; print("postgresql+psycopg2://app:"+quote(os.environ["PGPASSWORD"],safe="")+"@127.0.0.1:15432/llc?sslmode=require")')
export POSTGRES_URL
uv run --locked sheriff-pipeline db upgrade
psql -Xv ON_ERROR_STOP=1 -c 'GRANT SELECT,INSERT,UPDATE ON sheriff_sale_platform.sheriff_http_validators,sheriff_sale_platform.sheriff_sync_reports TO sheriff_sync'
psql -Xv ON_ERROR_STOP=1 -f deploy/ingestion/verify.sql
