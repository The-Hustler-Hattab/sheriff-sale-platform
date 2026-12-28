# Local AVM release and recovery

## What ran

On upgraded-model, Docker Desktop serves http://localhost:3000/sheriff-sales. The reader connects to avm-db:5432/avm_local on sheriff-local_default. The isolated owner connects only to 127.0.0.1:55496 as postgres. Its credentials and the avm_reader URL stay in ignored data/avm/local files. Never share the directory or raw Compose configuration. The separate disposable database is avm_test. Both use PostgreSQL 17 and the sheriff_sale_public schema. These are isolated SQL publications with no pipeline Alembic revision. Local schema inputs are the benchmark table and active view section of 002-experimental-benchmarks.sql and avm-local.sql, with its public column placeholder filled by the publisher. Do not run this template directly.

| Activity | Disposable avm_test | Development avm_local | Deployed llc on Vultr |
|---|---|---|---|
| Read-only source inspection | APPLIED AND VERIFIED | APPLIED AND VERIFIED | APPLIED AND VERIFIED |
| Local publication snapshot ingestion | APPLIED AND VERIFIED | APPLIED AND VERIFIED | NOT REQUIRED |
| Benchmark schema and overlay | APPLIED AND VERIFIED | APPLIED AND VERIFIED | NOT REQUIRED |
| Local experimental publication | APPLIED AND VERIFIED | APPLIED AND VERIFIED | NOT REQUIRED |
| Reader permissions | APPLIED AND VERIFIED | APPLIED AND VERIFIED | NOT REQUIRED |
| Historical occurrence backfill with December values | APPLIED AND VERIFIED | APPLIED AND VERIFIED | NOT REQUIRED |
| Materialized view refresh | NOT REQUIRED | NOT REQUIRED | NOT REQUIRED |
| API availability | NOT REQUIRED | APPLIED AND VERIFIED | APPLIED AND VERIFIED for reader compatibility only |

There was no production migration, backfill, refresh, permission change, deployment or merge. The API check used the current code in a local TestClient against the deployed sheriff_web account in a read-only transaction. Health, listing 1, sorted listings and rolling market returned 200. The deployed channel still returned countywide_ols_fhfa_2026q3_v1. No deployed HTTP service was modified or tested. No public.alembic_version was visible. No migration head applies to the local overlay.

The source was the dedicated PUBLIC_DATABASE_URL in .env. A repeatable read, read-only transaction streamed eight public application relations with bounded COPY buffers. It copied no raw ingestion tables. Each target was populated independently. The publication includes the existing party fields needed by the application. The development snapshot is static. Re-running setup leaves populated tables intact. Existing OLS and historical runs stay on their original target. The local overlay publishes experimental results separately and cannot promote them to validated status.

The release is allegheny_residential_xgb_v1_bf6fcc73dfaa_105650729aa6, trained through June 30, 2025 and valued December 27, 2026 in nominal USD. The stored noon UTC timestamp represents the valuation day. The release ID is c96b36ce-f36e-3a94-3bf7-f373a9ffca49. Point SHA-256 is bf6fcc73dfaa79be0718758ef9bd0f8b460de5d733295f6c76a5db7812c62f05. The publisher checks the pinned registry, raw membership, prediction files and a new inference pass against the frozen rolling features. The property source hash omits the listing ZIP because two listings of one property disagreed. Scoring uses the assessment ZIP. The pinned source hash, observed date, identity, eligibility and model checks prevent a changed snapshot from silently inheriting the release. A changed input requires fresh feature extraction, scoring and review of a new release pin. The importer deliberately refuses an unknown snapshot. It does not fetch or fabricate missing characteristics.

One run and 2,911 unique memberships resolved to 2,737 estimates (94.02%), 160 unsupported classes and 14 unusable areas. The overlay preserved 9,400 distinct occurrences, including unverified identities. On December 27 there were 320 distinct estimated upcoming LISTINGS properties and 322 across document types. No missing values lacked explanations and no estimated rows had invalid bounds. The 128-column listings view, 14-column current view and seven-column evidence table were checked after reconnecting. avm_reader has SELECT and default_transaction_read_only, with no schema CREATE or benchmark channel UPDATE. The local owner is responsible for setup and recovery.

## PowerShell reproduction

Use PowerShell 7 with Docker Desktop running, the existing private Phase 5.0 inputs, uv, Edge and the project's Node 24 toolchain. The host had Node 22.12, which emitted a version warning during type checking. Docker built the production bundle with Node 24. Nuxt's experimental entry import map is disabled because its Linux stable-entry hook failed to parse the map chunk. The default startup path remains available.

~~~powershell
Set-Location 'C:\Users\moham\Documents\ChatGPT\sheriff-sale-platform'
.\deploy\public-platform\avm-db.ps1
$publisher = 'sheriff_pipeline.valuations.ml.publish_local'
foreach ($db in 'avm_test','avm_local') {
  foreach ($action in 'setup','dry','publish','publish','verify') {
    uv run --locked --group ml python -m $publisher $db $action
    if ($LASTEXITCODE) { throw "$db $action failed" }
  }
  Get-Content deploy/public-platform/avm-verify.sql | docker exec -i avm-db psql -X -v ON_ERROR_STOP=1 -U postgres -d $db
  if ($LASTEXITCODE) { throw 'Verification failed' }
}
.\start.ps1 -Avm
Invoke-RestMethod http://localhost:3000/api/v1/health
Invoke-RestMethod http://localhost:3000/api/v1/listings/1 | Select-Object model_version,estimate,lower_bound,upper_bound,evidence_quality,comp_count
~~~

For pgAdmin, connect to 127.0.0.1 port 55496, database avm_local, user postgres with the local admin secret. Open Query Tool and execute deploy/public-platform/avm-verify.sql. The SQL is read-only. Use the Python importer for COPY, locking, integrity checks and transactional activation.

Training is unnecessary to start the preview. To reproduce the experiment on the frozen private inputs, run these from the same directory. Checkpoints resume. Completed JSON reports are immutable. Preserve the existing phase51 directory outside the output path if performing a clean rerun. Do not move thorough-v2.

~~~powershell
$env:OMP_NUM_THREADS='6'
uv run --locked --group ml python -c "from sheriff_pipeline.valuations.ml.challenge import search; search()"
uv run --locked --group ml python -c "from sheriff_pipeline.valuations.ml.backtest import replay; replay()"
uv run --locked --group ml python -c "from sheriff_pipeline.valuations.ml.compare import OUT,development,compare; (OUT/'development.json').exists() or development(); (OUT/'scores.json').exists() or compare()"
uv run --locked --group ml python -m sheriff_pipeline.valuations.ml.sensitivity
uv run ruff format .
uv run ruff check .
uv run mypy --strict src tests
uv run pytest
$env:AVM_BROWSER='1'
$env:AVM_DISPOSABLE='1'
$env:VALUATION_PREVIEW_URL='http://localhost:3000'
$env:VALUATION_SAMPLE_DIR='data/avm/screens'
uv run pytest tests/test_avm_release.py tests/test_avm_preview.py tests/test_valuation_browser.py -q
Push-Location apps/web
npm run typecheck
npm run build
Pop-Location
~~~

For the repository's full PostgreSQL suite use its separate disposable cluster and downloaded PDF fixtures. Never point TEST_POSTGRES_URL at either publication.

~~~powershell
.\.scratch\tx-pg-bin\bin\pg_ctl.exe -D .scratch/avm-test2 -l .scratch/avm-test2.log -o "-p 55492 -h 127.0.0.1 -c shared_buffers=64MB -c max_connections=32" -w start
if ($LASTEXITCODE) { throw 'Disposable database startup failed' }
$env:TEST_POSTGRES_URL='postgresql+psycopg2://avm_test@127.0.0.1:55492/postgres'
$env:SHERIFF_TEST_PDF_DIR=(Resolve-Path .scratch).Path
try { uv run pytest -ra } finally { .scratch/tx-pg-bin/bin/pg_ctl.exe -D .scratch/avm-test2 -m fast -w stop }
~~~

## Rollback and failure handling

A failed import rolls back the transaction. Resolve the source discrepancy before retrying. The first local release has no earlier ML run. To test rollback disable the experiment, then restore the recorded ID. Later releases can restore a prior eligible UUID. No restart is needed for a channel change. Docker restart recovery uses avm-db.ps1 and the setup, publish and verification sequence above. Retain the private environment files alongside the named volume. A database that has lost tables must pass verification again.

~~~powershell
uv run --locked --group ml python -m sheriff_pipeline.valuations.ml.publish_local avm_local off
uv run --locked --group ml python -m sheriff_pipeline.valuations.ml.publish_local avm_local restore --run c96b36ce-f36e-3a94-3bf7-f373a9ffca49
# Optional switch back to the deployed read-only publication
.\start.ps1
# Return to the isolated AVM preview
.\start.ps1 -Avm
~~~

## Future production decision

Production candidate publication is pending separate authorization and additional validation. Only the existing deployed reader is approved. For a future review, use a secure libpq service entry for sheriff_web on llc, or open the same SQL file in pgAdmin on that connection.

~~~powershell
psql -X -v ON_ERROR_STOP=1 'service=sheriff_web' -f deploy/public-platform/avm-preflight.sql
~~~

The libpq service entry must already be configured. Do not enter a password in the command. The deployed reader lacks schema CREATE, benchmark_models INSERT and benchmark_channel UPDATE, as intended. A future production release needs a separately reviewed resolver migration owned by the publication schema owner, a dedicated writer with SELECT and INSERT on immutable benchmark tables, switch log INSERT and sequence USAGE, and a restricted activation role for channel changes. Retain SELECT-only access for sheriff_web. Record the prior channel, backfill a fresh verified snapshot in staging, compare counts and identities, verify effective grants, then obtain approval before activation or deployment. Restore the prior channel on regression. No production write command is enabled in this local publisher. Running the local SQL template on the live schema would bypass the existing validated-model precedence and is unsupported.

Browser artifacts are in ignored data/avm/screens. The desktop and mobile screenshots, property detail, map and export dialog use the actual published values. The 24 checked cards span 23 verified properties in 14 municipalities, 845–3,960 ft² and $50,770.80–$1,209,071.00. Display amounts round to dollars. The API and downloaded data preserve cents. The tests also reopen December CSV and Excel exports and exercise a suppressed property, selected rows, range filtering and descending estimates.

