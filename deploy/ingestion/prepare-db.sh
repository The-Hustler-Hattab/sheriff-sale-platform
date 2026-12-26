#!/usr/bin/env bash
# Explicit operator installation. This script is never run by Actions or a CronJob.
set -euo pipefail
for cmd in kubectl psql python3 uv; do command -v "$cmd" >/dev/null; done
export PGHOST=127.0.0.1 PGPORT=15432 PGDATABASE=llc PGSSLMODE=require
log=$(mktemp)
kubectl -n database port-forward --address=127.0.0.1 service/postgres-prod-rw "$PGPORT:5432" >"$log" 2>&1 &
forward=$!
trap 'kill "$forward" 2>/dev/null || true; rm -f "$log"; unset PGPASSWORD POSTGRES_URL' EXIT
for i in {1..30}; do
  kill -0 "$forward" || { cat "$log"; exit 1; }
  if grep -q 'Forwarding from' "$log"; then break; fi
  sleep 1
done
grep -q 'Forwarding from' "$log"
read -rp 'CNPG database role with CREATEROLE for provisioning sheriff_sync: ' dba
psql -X -v ON_ERROR_STOP=1 -U "$dba" <<'SQL'
DO $$ BEGIN
 IF current_database()<>'llc' OR current_setting('cluster_name')<>'postgres-prod' THEN
   RAISE EXCEPTION 'Unexpected target';
 END IF;
 IF to_regrole('sheriff_sync') IS NULL THEN
   CREATE ROLE sheriff_sync LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
 ELSIF EXISTS(SELECT FROM pg_roles WHERE rolname='sheriff_sync' AND
   (NOT rolcanlogin OR rolsuper OR rolcreaterole OR rolcreatedb OR rolreplication OR rolbypassrls))
   OR EXISTS(SELECT FROM pg_auth_members WHERE (member=to_regrole('sheriff_sync') OR (roleid=to_regrole('sheriff_sync') AND (inherit_option OR set_option)))) THEN
   RAISE EXCEPTION 'Existing sheriff_sync is not a standalone least-privilege login';
 END IF;
END $$;
SQL
echo 'For a newly created login, use the psql password prompt below. Keep it for worker-secret.sh.'
read -rp 'Set the sheriff_sync password now? [y/N] ' set_password
if [[ $set_password == [yY] ]]; then
  psql -X -v ON_ERROR_STOP=1 -U "$dba" -c '\password sheriff_sync'
fi
export PGUSER=app
read -rsp 'Password for the schema owner app: ' PGPASSWORD
echo
export PGPASSWORD
revision=$(psql -XAt -v ON_ERROR_STOP=1 -c 'SELECT version_num FROM sheriff_sale_platform.sheriff_alembic_version')
case "$revision" in
  0009_rolling_market|0010_sheriff_sync)
    export POSTGRES_SCHEMA=sheriff_sale_platform
    POSTGRES_URL=$(python3 -c 'import os; from urllib.parse import quote; print("postgresql+psycopg2://app:"+quote(os.environ["PGPASSWORD"],safe="")+"@127.0.0.1:15432/llc?sslmode=require")')
    export POSTGRES_URL
    uv run --locked --no-default-groups --python 3.12 sheriff-pipeline db upgrade
    unset POSTGRES_URL
    ;;
  0011_blob_sync) ;;
  *) echo "Unexpected starting revision $revision" >&2; exit 1 ;;
esac
installed=$(psql -XAt -v ON_ERROR_STOP=1 -c "SELECT to_regclass('sheriff_sale_public.supplemental_postponements') IS NOT NULL")
retired=$(psql -XAt -v ON_ERROR_STOP=1 -c "SELECT to_regclass('sheriff_sale_public.dashboard_market_sync_retired') IS NOT NULL")
if [[ $retired == t ]]; then
  echo "This installation was rolled back. Restore a compatible publication release before deploying the worker." >&2
  exit 1
fi
if [[ $installed == f ]]; then
  psql -X -v ON_ERROR_STOP=1 -f deploy/public-platform/011-sheriff-sync.sql
fi
psql -X -v ON_ERROR_STOP=1 -f deploy/ingestion/worker-grants.sql
psql -X -v ON_ERROR_STOP=1 -f deploy/ingestion/verify.sql
