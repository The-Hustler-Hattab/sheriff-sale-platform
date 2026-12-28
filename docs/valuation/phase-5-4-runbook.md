# Phase 5.4 • controlled release procedure

Read [the audit and GO/NO-GO table](phase-5-4.md) first. Only the local checks have been authorized. Stop at every unmet gate. All commands assume the reviewed upgraded-model commit or its separately authorized merge on main. The preparation process does not merge code. Never use the Phase 5.2 local SQL template in llc.

## 1. Windows rehearsal

Use PowerShell 7 at the repository root, uv, Node 24, Edge, Docker Desktop and the existing private artifacts. Keep data/avm ignored. Do not upload the parity directory. The package command refuses an existing output path. Verify the existing package when present.

~~~powershell
Set-Location 'C:\Users\moham\Documents\ChatGPT\sheriff-sale-platform'
$ErrorActionPreference='Stop'
$version='allegheny_residential_xgb_v1_bf6fcc73dfaa_105650729aa6'
$zip='data/avm/release54/inference.zip'
git status -sb
git diff --stat main...HEAD
uv run --locked alembic heads
if (!(Test-Path $zip)) { uv run --locked --group ml python -m sheriff_avm.bundle package $zip --version $version }
uv run --locked --group ml python -m sheriff_avm.bundle verify $zip --version $version
if ($LASTEXITCODE) {throw 'Model verification failed'}
uv run ruff format .
uv run ruff check .
uv run mypy --strict src tests
uv run pytest
Push-Location apps/web
npm run typecheck
npm run build
Pop-Location
.scratch/actionlint.exe
.scratch/kubeconform.exe -strict -summary -kubernetes-version 1.32.0 k8s/valuation.yaml deploy/public-platform/api-vultr.yaml
~~~

The disposable cluster is independent of Docker and avm_local. It uses Windows PostgreSQL 18.3 under .scratch/pg54bin and the existing private fixture in .scratch/pg54db. Only use this cluster locally on a trusted, single-user computer. No passwords are used on its loopback test port. Start it only when stopped and stop it at the end.

~~~powershell
$ctl='.scratch/pg54bin/bin/pg_ctl.exe'
& $ctl -D .scratch/pg54db status
if ($LASTEXITCODE) { & $ctl -D .scratch/pg54db -l .scratch/db54.log -o "-p 55497 -h 127.0.0.1 -c shared_buffers=64MB" -w start }
$env:TEST_POSTGRES_URL='postgresql+psycopg2://avmtest@127.0.0.1:55497/postgres'
$env:SHERIFF_TEST_PDF_DIR=(Resolve-Path .scratch).Path
uv run pytest tests/test_public_platform.py -q
$env:AVM_OWNER_URL=$env:TEST_POSTGRES_URL
$env:AVM_DATABASE_URL='postgresql+psycopg2://sheriff_avm@127.0.0.1:55497/postgres'
uv run --group ml python -m sheriff_avm.prepare register $zip
uv run --group ml python -m sheriff_avm.prepare inputs $zip
uv run --group ml python -m sheriff_avm.worker --offline $zip --full
uv run --group ml python -m sheriff_avm.worker --offline $zip
$env:AVM_RELEASE_TEST='1'
uv run --group ml pytest tests/test_production_avm.py -q
pwsh -NoProfile -File deploy/valuation/preview.ps1
Remove-Item Env:AVM_OWNER_URL,Env:AVM_DATABASE_URL,Env:TEST_POSTGRES_URL,Env:AVM_RELEASE_TEST
& $ctl -D .scratch/pg54db -m fast -w stop
~~~

The opt-in tests require the populated real fixture with its candidate already selected. Standard CI uses randomized disposable schemas. The real projection copy is machine-private. Never reuse the test reader authentication or test server for production.

**Linux parity passed locally on December 28, 2026.** Repeat for each changed image, model or input contract. Only the image build needs external network access. The parity script mounts a private input fixture read-only with no cloud credentials or network. It compares a canonical digest across all 2,911 results, including point, endpoints, eligibility, evidence and count. Any cent difference fails. Review peak_bytes, runtime and available K3s headroom. Docker Desktop used the cgroup v1 counter. The worker also supports cgroup v2.

~~~powershell
docker version
.\deploy\valuation\parity.ps1
if ($LASTEXITCODE) {throw 'Stop before production'}
~~~

For a separate Linux-to-PostgreSQL test, use only the already provisioned disposable fixture. The following block starts it after the earlier stop, runs the worker twice with the local bundle and closes the fixture again. Docker Desktop must support host.docker.internal. Do not broaden the database listener or allow trust authentication on a public interface.

~~~powershell
& $ctl -D .scratch/pg54db -l .scratch/db54.log -o "-p 55497 -h 127.0.0.1 -c shared_buffers=64MB" -w start
if ($LASTEXITCODE) { throw 'Disposable database startup failed' }
try {
  $probe=(Resolve-Path $zip).Path
  $env:AVM_DATABASE_URL='postgresql+psycopg2://sheriff_avm@host.docker.internal:55497/postgres'
  foreach ($mode in '--full','--refresh') {
    docker run --rm --read-only --memory 1g --memory-swap 1g --cpus 1 --tmpfs /tmp:rw,size=768m --mount "type=bind,source=$probe,target=/bundle.zip,readonly" -e AVM_DATABASE_URL avm-parity:local --offline /bundle.zip $mode
    if ($LASTEXITCODE) { throw 'Linux database replay failed' }
  }
  $env:AVM_RELEASE_TEST='1'
  uv run --locked --group ml pytest tests/test_production_avm.py -q
  if ($LASTEXITCODE) { throw 'Release verification failed' }
} finally {
  Remove-Item Env:AVM_DATABASE_URL,Env:AVM_RELEASE_TEST -ErrorAction SilentlyContinue
  & $ctl -D .scratch/pg54db -m fast -w stop
}
~~~

Both modes must report the same run and input digest. The first must score all rows and the second must reuse all 2,911 on an unchanged snapshot. Keep the original local Docker preview on port 3000 separate from this test.

## 2. Backup and target checks on Vultr, after approval

Use Bash in the checked-out repository on the authorized Vultr operator host. Require kubectl, jq, gh, PostgreSQL 18 clients and an operator-managed protected credential file. Do not use shell tracing. Give each following stage its own approval. Check the existing writer and running work. Record schedule suspension flags and image digests.

~~~bash
set -euo pipefail
set +x
umask 077
ns=sheriff-sale
work=$(mktemp -d)
kubectl -n database get cluster.postgresql.cnpg.io postgres-prod -o custom-columns='CLUSTER:.metadata.name,PRIMARY:.status.currentPrimary,FIRST_RECOVERABLE:.status.firstRecoverabilityPoint,LAST_BACKUP:.status.lastSuccessfulBackup'
kubectl -n database get backups.postgresql.cnpg.io -o custom-columns='NAME:.metadata.name,CLUSTER:.spec.cluster.name,PHASE:.status.phase,STOP:.status.stoppedAt'
kubectl -n database get svc postgres-prod-rw
kubectl -n "$ns" get jobs
kubectl -n "$ns" get cronjob sheriff-sale-ingestion sheriff-sale-auction-day -o json | jq -S '[.items[]|{name:.metadata.name,suspend:.spec.suspend,schedule:.spec.schedule,image:.spec.jobTemplate.spec.template.spec.containers[0].image}]' > "$work/ingestion-before"
kubectl top node
kubectl -n database port-forward --address 127.0.0.1 svc/postgres-prod-rw 55498:5432 >"$work/tunnel.log" 2>&1 &
tunnel=$!
export PGHOST=127.0.0.1 PGPORT=55498 PGDATABASE=llc PGUSER=app PGSSLMODE=require
export PGPASSFILE="$HOME/.pgpass"
pg_isready -t 10
psql -X -v ON_ERROR_STOP=1 -c "select current_database(),current_user,version(),pg_is_in_recovery(); select * from sheriff_sale_platform.sheriff_alembic_version;"
psql -X -v ON_ERROR_STOP=1 -f deploy/public-platform/avm-preflight.sql
pg_dump -Fc -f "$work/llc-before.dump"
pg_restore --list "$work/llc-before.dump" > "$work/restore-list"
grep -q benchmark_channel "$work/restore-list"
sha256sum "$work/llc-before.dump" > "$work/llc-before.sha256"
sha256sum -c "$work/llc-before.sha256"
~~~

Confirm llc, app, primary, 18.x, 0011_blob_sync and publication 011. Require a recent successful recoverable backup and documented restore test. The listing and checksum alone do not prove restore. Retain the dump in protected backup storage. For an independent rehearsal, supply RESTORE_SERVICE for an empty, disposable, nonproduction libpq service and verify the destination identity first.

~~~bash
: "${RESTORE_SERVICE:?Provide an isolated restore service}"
psql -X "service=$RESTORE_SERVICE" -c 'select current_database(),inet_server_addr(),current_user'
# Only after confirming this is an empty disposable target
pg_restore --exit-on-error --no-owner --no-acl --dbname="service=$RESTORE_SERVICE" "$work/llc-before.dump"
psql -X "service=$RESTORE_SERVICE" -c 'select count(*) from sheriff_sale_public.benchmark_members'
~~~

## 3. DBA and owner migrations

Do not use sheriff_web or sheriff_sync. A DBA with CREATEROLE must provision the dedicated login. The owner app cannot create roles. Enter passwords interactively, never as command arguments. The worker needs database CONNECT and TEMPORARY, private schema USAGE, SELECT on pending and cached, and EXECUTE on stage only. No direct benchmark DML. No role membership, database creation or schema ownership. Check inherited PUBLIC grants too.

~~~bash
read -rp 'DBA role: ' dba
psql -X -v ON_ERROR_STOP=1 -U "$dba" -f deploy/valuation/roles.sql
psql -X -v ON_ERROR_STOP=1 -U "$dba" -c '\password sheriff_avm'
psql -X -v ON_ERROR_STOP=1 -c 'GRANT CONNECT,TEMPORARY ON DATABASE llc TO sheriff_avm'
psql -X -v ON_ERROR_STOP=1 -f deploy/valuation/012-avm.sql
psql -X -v ON_ERROR_STOP=1 -f deploy/valuation/013-avm-cache.sql
psql -X -v ON_ERROR_STOP=1 -f deploy/valuation/verify.sql
psql -X -v ON_ERROR_STOP=1 -c "select has_schema_privilege('sheriff_avm','sheriff_sale_public','CREATE'),has_database_privilege('sheriff_avm','llc','CREATE');select * from sheriff_sale_public.benchmark_channel"
~~~

012 is a one-time additive migration. If it fails, its transaction rolls back. If only 013 fails, retry 013 after resolving the cause. Stop if the worker has any unintended writes, or sheriff_web can stage or promote. The app owner grants only the resolver SELECT and the required hash helper execution to the reader. In pgAdmin use the llc connection and Query Tool separately as DBA for roles.sql and as app for the GRANT and ordered migrations. Use Login/Group Roles to set the worker password. Reconnect before verify.sql. No ingestion migration, base refresh or OLS backfill is required.

## 4. Private Azure package, only with upload authorization

Use a separate private models container in sheriffsaleingest2026. Keep ingestion SAS credentials and the ingestion container separate. Require storage-owner approval, HTTPS, anonymous access disabled, and a documented retention policy. Azure access, container existence and policy were not probed. The following PowerShell uses an already authorized Azure CLI session. A user-delegation SAS needs permission to request a delegation key and appropriate blob data access. Never echo SAS values.

~~~powershell
$account='sheriffsaleingest2026'
$name="allegheny-residential/$version/inference.zip"
az storage container create --account-name $account --name models --auth-mode login --public-access off --only-show-errors -o none
if ($LASTEXITCODE) {throw 'Container check failed'}
$expiry=(Get-Date).ToUniversalTime().AddMinutes(30).ToString('yyyy-MM-ddTHH:mmZ')
$env:AVM_CREATE_SAS=az storage blob generate-sas --account-name $account --container-name models --name $name --permissions c --expiry $expiry --https-only --auth-mode login --as-user -o tsv
try {
  uv run --locked --group ml python -m sheriff_avm.bundle upload $zip --version $version --approve-upload
  if ($LASTEXITCODE) {throw 'Stop. Existing versions must never be replaced.'}
} finally {Remove-Item Env:AVM_CREATE_SAS}
$env:AVM_READ_SAS=az storage blob generate-sas --account-name $account --container-name models --name $name --permissions r --expiry $expiry --https-only --auth-mode login --as-user -o tsv
try {
  $check="data/avm/release54/check-$([guid]::NewGuid()).zip"
  uv run --locked --group ml python -m sheriff_avm.bundle download $check --version $version
  if ($LASTEXITCODE) {throw 'Round-trip verification failed'}
} finally {Remove-Item Env:AVM_READ_SAS}
~~~

A create-only PUT also uses If-None-Match *. A conflict requires verifying the existing package. Never overwrite. Only inference.zip goes to Blob. Do not upload the parity directory, private projection files, OLS crosswalk or training reports.

## 5. Owner registration and reviewed data import

In the Windows workspace use the protected AVM_OWNER_URL SQLAlchemy URL for app on the separately verified llc writer. Supply it via a secret manager or masked prompt. Verify server identity and TLS before continuing. These commands never activate a model. Each requires explicit production approval.

~~~powershell
$env:AVM_OWNER_URL=Read-Host 'Verified llc owner SQLAlchemy URL' -MaskInput
try {
  uv run --locked --group ml python -m sheriff_avm.prepare register $zip --authorize-llc
  if ($LASTEXITCODE) {throw 'Registration failed'}
  uv run --locked --group ml python -m sheriff_avm.prepare inputs $zip --authorize-llc
  if ($LASTEXITCODE) {throw 'Refresh and independently review the source before staging'}
} finally {Remove-Item Env:AVM_OWNER_URL}
~~~

The initial reviewed 2026-12-27 snapshot is pinned. It cannot represent newer records. A changed membership or assessment requires reviewed regenerated inputs, fingerprints and a new reference. Do not just change a hash. The worker only sees the approved projection and cache. Do not issue promotion if an updated extract is needed.

## 6. Kubernetes Secret and suspended deployment

Only after authorization. On Vultr use a read-only SAS scoped to that exact model blob, provisioned through your existing secret manager. Use the dedicated worker URL with percent-encoded password and TLS, pointing at postgres-prod-rw.database.svc.cluster.local:5432/llc. Credential rotation must be tested before scheduling. The short-lived Windows upload verification SAS is unsuitable for a recurring schedule.

~~~bash
set +x
read -rsp 'Worker SQLAlchemy URL: ' worker_url; printf '\n'
read -rsp 'Read-only blob SAS: ' read_sas; printf '\n'
[[ "$worker_url" == postgresql+psycopg2://sheriff_avm:*@postgres-prod-rw.database.svc.cluster.local:5432/llc\?sslmode=require ]]
test -n "$read_sas"
printf '%s' "$worker_url" > "$work/url"
printf '%s' "$read_sas" > "$work/read-sas"
unset worker_url read_sas
kubectl -n "$ns" create secret generic sheriff-avm-worker --from-file=url="$work/url" --from-file=read-sas="$work/read-sas"
rm -f "$work/url" "$work/read-sas"
gh workflow run deploy-sheriff-valuation.yml --ref main -f deploy_suspended=true
gh run list --workflow deploy-sheriff-valuation.yml --limit 3
read -rp 'Approved workflow run ID: ' build_id
gh run watch "$build_id" --exit-status
kubectl -n "$ns" get cronjob sheriff-sale-valuation -o json | jq -e '.spec.suspend and (.spec.jobTemplate.spec.template.spec.containers[0].image|test("@sha256:[0-9a-f]{64}$"))'
~~~

The Secret command is create-only. If it already exists stop for a separate rotation review. The workflow requires the existing registry credentials, protected production environment, KUBE_CONFIG_B64 and vultr-regcred. Audit image provenance and compare the deployed digest to the approved build. Never dispatch the ingestion deployment as part of this procedure.

## 7. Manual full Job and reconciliation

~~~bash
job="avm-manual-$(date -u +%Y%m%d%H%M%S)"
kubectl -n "$ns" create job "$job" --from=cronjob/sheriff-sale-valuation --dry-run=client -o json |
 jq '.spec.template.spec.containers[0].args=["--full"]' |
 kubectl -n "$ns" create -f -
kubectl -n "$ns" wait --for=condition=complete "job/$job" --timeout=1300s
kubectl -n "$ns" logs "job/$job"
psql -X -v ON_ERROR_STOP=1 -f deploy/valuation/verify.sql
psql -X -v ON_ERROR_STOP=1 -c "select run_id,digest from sheriff_avm_private.releases join sheriff_avm_private.feed using(digest)"
~~~

Stop on failure, OOM, digest mismatch, changed source, count discrepancy or reader privilege drift. Review the logs and job events without dumping Secrets. Repeat the manual run for idempotency. For the original snapshot require exactly 2,911 unique property memberships, 2,737 points, 160 unsupported classes, 14 invalid areas, 9,400 distinct occurrences, no unexplained nulls and zero independent checksum differences. Future approved counts must come from that snapshot. The old OLS selection remains active until a separate owner decision.

## 8. Explicit experimental activation and website verification

Require separate owner approval after verifying the release UUID. The code must already be on the reviewed main deployment with the API feature disabled. Only an authorized owner can select a new version. No change to validated status is permitted.

~~~bash
read -rp 'Approved, verified run UUID: ' candidate
[[ "$candidate" =~ ^[0-9a-f-]{36}$ ]]
psql -X -v ON_ERROR_STOP=1 -v candidate="$candidate" <<'SQL'
BEGIN;
SET LOCAL lock_timeout='3s';
SELECT sheriff_avm_private.choose(:'candidate'::uuid);
COMMIT;
SQL
psql -X -v ON_ERROR_STOP=1 -f deploy/valuation/verify.sql
kubectl -n "$ns" set env deployment/sheriff-public-api PUBLIC_AVM_RELEASE=1
kubectl -n "$ns" rollout status deployment/sheriff-public-api --timeout=180s
bash deploy/ingestion/verify-site.sh
site=https://allegheny-sheriff-sales.mtattab.com
curl -fsS "$site/api/v1/listings?sort=estimate" | jq -e 'any(.items[]; .estimate_channel=="experimental" and .model_version=="allegheny_residential_xgb_v1_bf6fcc73dfaa_105650729aa6" and .lower_bound <= .estimate and .estimate <= .upper_bound and .evidence_quality!=null and .comp_count!=null)'
kubectl -n "$ns" get cronjob sheriff-sale-ingestion sheriff-sale-auction-day -o json | jq -S '[.items[]|{name:.metadata.name,suspend:.spec.suspend,schedule:.spec.schedule,image:.spec.jobTemplate.spec.template.spec.containers[0].image}]' > "$work/ingestion-after"
diff -u "$work/ingestion-before" "$work/ingestion-after"
~~~

Compare the active point, range, date, model and evidence against PostgreSQL on desktop and mobile. Check maps, missing explanations and CSV/XLSX. Do not label the model validated. Leave the CronJob suspended until a newer approved input refresh, same-version guard, Secret renewal, concurrency and Linux capacity have been verified. Enabling requires its own authorization.

~~~bash
kubectl -n "$ns" patch cronjob sheriff-sale-valuation --type merge -p '{"spec":{"suspend":false}}'
kubectl -n "$ns" get cronjob sheriff-sale-valuation
~~~

## 9. Rollback

~~~bash
kubectl -n "$ns" patch cronjob sheriff-sale-valuation --type merge -p '{"spec":{"suspend":true}}'
kubectl -n "$ns" get jobs
kubectl -n "$ns" set env deployment/sheriff-public-api PUBLIC_AVM_RELEASE=0
kubectl -n "$ns" rollout status deployment/sheriff-public-api --timeout=180s
psql -X -v ON_ERROR_STOP=1 -f deploy/valuation/rollback.sql
psql -X -v ON_ERROR_STOP=1 -c 'select * from sheriff_sale_public.benchmark_channel; select * from sheriff_avm_private.active'
bash deploy/ingestion/verify-site.sh
kill "$tunnel"
~~~

Suspension leaves running Jobs alone. Wait for them to finish before channel rollback. The restored OLS selection must match the captured preflight. To restore a previous compatible XGBoost run instead, review its history entry and re-run the owner transaction in step 8 with that UUID. Do not drop shared tables, rewrite historical memberships or downgrade ingestion. If database integrity is in doubt, retain the ledger and use the separately verified DBA recovery process.
