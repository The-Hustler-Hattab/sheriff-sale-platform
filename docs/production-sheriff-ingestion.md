# Production sheriff sale synchronization

**Production cutover:** Follow the [disposable-worker runbook](azure-blob-production-cutover.md) for the current branch. The PVC deployment, inventory counts and installation sequence below describe the preceding release.


The K3s worker in namespace `sheriff-sale` connects to `postgres-prod-rw.database.svc.cluster.local:5432/llc` as `sheriff_sync`. The encrypted connection, public API reader and migration owner use separate credentials. GitHub Actions builds and deploys immutable images. Kubernetes runs the jobs.

## What one run does

PDF originals use the local archive by default. Configuration, verification and recovery for an approved Azure migration are in the [sheriff PDF archive runbook](sheriff-pdf-blob-archive.md).

1. `sheriff-pipeline sync sheriff-sales` opens the PVC report, takes the same session advisory lock used by ingestion and migrations, verifies the Alembic head, effective privileges, projection dependencies and free space. A busy lock or an hourly invocation on a non-auction day produces a successful skip. The hourly gate uses the Eastern date, the public calendar and published continuations.
2. Discover the current sale-information section on the official county site. Static discovery has a Chromium fallback. Process one URL at a time. Requests have 10-second connect and 45-second read timeouts, pacing, at most three transport attempts and exponential backoff on transient failures. A 304 is usable only with the associated SHA-256-verified archive. Servers without validators require fetching the PDF to detect same-URL revisions. The per-file limit is 64 MiB.
3. Reuse the existing source, PDF parser, OCR, legal-notice validation, immutable archive and quarantine paths. Previously seen accepted bytes never reactivate an old version during sync. A readable earlier printed date prevents a newly encountered old report from superseding a later printed report. If neither printing nor publication metadata establishes chronology, first observation is the remaining evidence. Missing source links do not delete history. An empty discovery, failed request or blocking finding stops publication.
4. Match affected properties to the already published assessment snapshot. Printed identifiers, historical spelling conflicts, verified county candidates and shared-address evidence use the existing review policy. Reviewed and approved occurrences retain their decisions. Existing verified parcel IDs link characteristics, deed history, coordinates and archived geographic assignments. Multi-parcel and ambiguous evidence keeps the existing public restrictions. Unavailable coordinates, prices, valuations and county data stay missing.
5. Compare the committed source IDs with the last successful publication checkpoint. On initial installation, match current documents encountered during discovery. Subsequent attempts match newly accepted document IDs, including those committed before a publication failure. The run uses the installed PostgreSQL dependency graph to order refreshes inside one repeatable-read transaction. Listing identity and coverage checks precede the checkpoint commit. A crash or failed refresh leaves the previous public snapshot and checkpoint available.
6. Print a JSON report and atomically replace its persistent copy under `/data/sync/reports/<execution UUID>.json`. A process killed before finalization can leave a running report. Correlate it with the Job status and SQL checkpoint. The database commit is authoritative if the pod stops between commit and report delivery.

### Public projections

The installed pre-Phase-1 graph has five materialized views. `011-sheriff-sync.sql` adds `supplemental_postponements` and incorporates official stand-alone postponements into `legal_listings`. A supplement must match the auction date, sale number and case number. Conflicting dates or competing URLs at the newest printed date suppress the override. Published results take precedence. Bid lists remain source evidence. A bid alone does not establish a completed sale.

`occurrences` retains the advertised and results evidence, `deeds` filters transactions to published properties and `sale_notices` projects privacy-filtered notice details. `rolling_market_current` counts active listings from the effective legal listings and `dashboard_market_current` consumes those counts. The two previous small area caches remain available under names ending in `_before_sync` for rollback. The migration reuses the installed dashboard and final listing definitions. Historical market releases, assessment files, geographies and model training are outside the job.

`listings`, `resolved_listings`, `legal_listings`, `rolling_market_listings`, `listing_market_areas` and `calendar` are ordinary views. The API, map, property detail and both export formats read the effective listing projection. The public calendar counts published occurrences by their advertised auction date. The hourly worker also recognizes explicit continuation dates. Same-day unchanged reruns skip refreshes. A new Eastern date refreshes current-area counts. Detail and map coverage still depend on existing vetted parcel evidence.

A dry run downloads or conditionally checks current sources, parses changed bytes and reports planned views. It writes its execution report on the PVC. It does not register documents, change match decisions, refresh projections, advance the checkpoint or update HTTP validators. Cross-snapshot database guards and the actual publication run during the first real execution.

## Scheduling and deployment

| Worker | Eastern start times | Gate |
| --- | --- | --- |
| sheriff-sale-ingestion | 05:00, 11:00, 17:00, 23:00 daily | Shared database lock |
| sheriff-sale-auction-day | Hourly, 08:00 through 18:00 | Published auction or continuation today and shared lock |

The initial installation suspends both CronJobs. Later deploys preserve each managed CronJob's suspend flag. Deployment suspends the obsolete `sheriff-sale-ingestion-auction-day` if present. Existing Jobs may finish. Two history entries for successes, three for failures and a seven-day Job TTL limit cluster history. The 30-minute starting deadline accommodates missed starts. The 55-minute execution deadline bounds an entire Job, including one permitted retry.

The independent workflow is `.github/workflows/deploy-sheriff-ingestion.yml`. Configure the existing `KUBE_CONFIG_B64`, `VULTR_REGISTRY_USERNAME` and `VULTR_REGISTRY_PASSWORD` secrets and allow deployments to the `production` environment. The deploy identity needs namespace lookup, named Secret/PVC reads, ConfigMap and CronJob get/create/patch, Job create/get and pod/log reads for manual runs. Scope these privileges to the target namespace where Kubernetes permits. Each push to main matching the workflow paths deploys only. Manual dispatch accepts `deploy`, `dry-run` or `run`. The workflow tests with disposable PostgreSQL, smoke-tests the root Dockerfile, pushes a commit tag, deploys its digest and reports the next Eastern schedule slot. A suspended slot has no scheduled execution. A concurrent lock skip cannot satisfy the manual verification step.

## Commands I need to run on my Vultr VM

Run these blocks in order from a checkout containing this release. Use Bash with K3s access, kubectl, jq, curl, Python 3 with timezone data, PostgreSQL client, uv and authenticated GitHub CLI. The repository changes must be on main before workflow dispatch. If the first push arrived before cluster prerequisites, dispatch again after creating them.

### 1. Inspect the cluster and retain the archive claim

```bash
cd ~/sheriff-sale-platform
set -euo pipefail
git pull --ff-only
bash deploy/ingestion/prepare-storage.sh
```

Allow any existing ingestion or migration Job to finish. The existing 10 GiB ReadWriteOnce claim is compatible on this single-node cluster. A new local-path claim can remain Pending until a consumer starts. Inspect the StorageClass, node affinity and events on a persistent scheduling failure. Preserve the bound claim and its reclaim policy. The namespace and storage are provisioned independently of image deployment.

### 2. Install the database version and provision the dedicated Secret

```bash
bash deploy/ingestion/prepare-db.sh
bash deploy/ingestion/worker-secret.sh
```

The first script opens a loopback-only port forward to the internal primary. Use a DBA with CREATEROLE to create the isolated worker login and answer **y** to set its initial password. The script then authenticates separately as schema owner `app`, checks the starting revision, applies the packaged Alembic migration, publication SQL and grants, and reconnects to verify. A new install starts from the existing production platform at Alembic 0009 and publication SQL 010. Version 0010 adds an append-only-by-worker publication ledger with a UUID primary key and completion-time index. Public 011 runs transactionally and may briefly block readers. Schedule installation during a quiet period. Keep a current CNPG backup.

The second script prompts for the worker password and sends the encoded URI directly to the Secret API. It preserves any existing Secret. The worker verifies its username, host, port, schema and database. Use the existing secret-management process to rotate an incorrect value. Only the worker references `sheriff-sale-sync-postgres/POSTGRES_URL`. The API continues using `sheriff-public-reader/url`.

The observed production owner `app` lacks CREATEROLE. A DBA must create `sheriff_sync`. Object owners grant schema USAGE, ingestion table DML, identity sequence USAGE, assessment reads, publication ledger SELECT/INSERT and SELECT/MAINTAIN on the six live materializations. The worker needs database CONNECT and TEMP, ordinarily available through the database defaults. Use PostgreSQL 17+ for MAINTAIN. Production reported 18.3. The exact grant statements are in `deploy/ingestion/worker-grants.sql`.

### 3. Deploy the suspended schedules

```bash
repo=The-Hustler-Hattab/sheriff-sale-platform
workflow=deploy-sheriff-ingestion.yml
gh workflow run "$workflow" --repo "$repo" --ref main -f mode=deploy
gh run list --repo "$repo" --workflow "$workflow" --limit 3
# Enter the ID for the deploy you just dispatched.
read -rp 'Ingestion workflow run ID: ' run_id
gh run watch "$run_id" --repo "$repo" --exit-status
kubectl -n sheriff-sale get cronjobs -l app.kubernetes.io/name=sheriff-sale-ingestion
```

The same dispatch choices are available in GitHub under Actions → Sheriff ingestion to Vultr → Run workflow. The deploy step checks the registry Secret, worker Secret key and PVC, renders both image digests, runs server dry-run and verifies both deployed images. It leaves the API, frontend and database workloads running.

### 4. Reconcile the archive, dry run and publish

```bash
bash deploy/ingestion/archive-pod.sh
kubectl -n sheriff-sale exec sheriff-archive-maintenance -- /app/.venv/bin/sheriff-pipeline sync audit-archives
```

The audit returns nonzero with missing or corrupt IDs. On an empty new volume this is expected. It reads each SHA-256 in bounded memory and reports total registered bytes. During inspection, the database held 26 tracked revisions totaling 18,721,472 bytes, including 24 current revisions totaling 17,292,751 bytes. All 26 files in the Windows data directory matched the registered sizes and SHA-256 values. Allow room for reports, revisions, the staged transfer and at least 192 MiB free for a bounded download. Scheduled discovery can repair currently served bytes. Retired hashes require matching originals from backup.

For an initial Windows transfer, run the following in PowerShell with your actual SSH target. The archive carries the `raw/sheriff-sales` prefix.

```powershell
Set-Location 'C:\Users\moham\Documents\ChatGPT\sheriff-sale-platform'
$vm = Read-Host 'SSH user@Vultr-host'
$bundle = Join-Path $env:TEMP 'sheriff-source-archives.tar'
tar -cf $bundle -C data raw/sheriff-sales
scp $bundle "${vm}:sheriff-source-archives.tar"
```

On the VM, upload into a staging directory and restore only database-registered originals that verify. Repeat the audit. The maintenance pod expires after one hour. The transfer directory remains on the PVC until you remove that specific staged copy after verification.

```bash
kubectl -n sheriff-sale exec sheriff-archive-maintenance -- mkdir -p /data/transfer
kubectl -n sheriff-sale exec -i sheriff-archive-maintenance -- tar -xf - -C /data/transfer < ~/sheriff-source-archives.tar
kubectl -n sheriff-sale exec sheriff-archive-maintenance -- /app/.venv/bin/sheriff-pipeline sync restore-archives --from-dir /data/transfer
kubectl -n sheriff-sale exec sheriff-archive-maintenance -- /app/.venv/bin/sheriff-pipeline sync audit-archives
kubectl -n sheriff-sale delete pod sheriff-archive-maintenance
bash deploy/ingestion/run.sh dry-run
bash deploy/ingestion/run.sh run
bash deploy/ingestion/verify-site.sh
```

If every archive already verified, omit the transfer and restore commands. If a retired hash is unavailable, record the missing ID and recover it from backup. The worker never attempts a countywide or historical archive download. The stock worker image includes tar for kubectl transfers.

### 5. Verify the commit and activate

In pgAdmin, connect to `llc` as `app`, open Query Tool and execute `deploy/ingestion/verify.sql`. The latest row must show the manual execution UUID and a committed publication. Compare the listing count with the distinct-ID count, check the six refresh grants, and confirm the reader-write check is false. Compare a changed case, if present, against its official notice and the public detail/export. After those checks pass:

```bash
bash deploy/ingestion/activate.sh
```

## Monitoring, recovery and rollback

```bash
kubectl -n sheriff-sale get jobs --sort-by=.metadata.creationTimestamp
read -rp 'Job name: ' job
kubectl -n sheriff-sale logs "job/$job"
kubectl -n sheriff-sale describe job "$job"
kubectl -n sheriff-sale get pods -l "job-name=$job" -o wide
kubectl -n sheriff-sale top pod -l "job-name=$job"
```

Each JSON report includes the execution UUID, UTC timestamps, duration, process-tree peak RSS, lifecycle outcome, document counts, inserted/updated sale records, distinct auction status changes/new results, matched/unmatched and review-required properties, geographic links, quarantines, planned and committed views, warnings and last success. Record counters measure accepted sale identities. Listing inserts count newly published occurrence IDs, including IDs issued by a revised PDF. Listing updates count retained IDs with changed status, continuation, result, parcel linkage or source modification time. Match and geography counters measure coverage within changed documents. A property can have both an approved identifier and another identifier awaiting review. Current coordinates and geographic polygons come from existing verified publications. Generalized basemaps do not supply parcel coordinates.

Use the following query in pgAdmin for recent successful synchronizations. Skips, previews and rejected runs have PVC reports. A failed publication leaves this table at its last successful transaction.

```sql
SELECT execution_id,completed_at,report->>'publication_status' AS publication,
       report->'refreshed_views' AS refreshed,cardinality(source_ids) AS accepted_documents
FROM sheriff_sale_platform.sheriff_sync_publications ORDER BY completed_at DESC LIMIT 10;
```

For source downtime, restore reachability and rerun the regular Job. For parser quarantine, inspect the source-document ID and existing restricted quarantine records, correct the parser or obtain a validated revision, then retry. For failed refresh or lock timeout, retain the current publication, check the publisher's effective MAINTAIN grants and blockers, and rerun. On `OOMKilled`, compare pod termination information with the report's peak RSS and OCR/page count. Initial requests are 100m/256 MiB and limits are 750m/1 GiB. In the non-root Linux worker, an archived official January listing PDF produced 392 records across 80 pages, with zero blocking findings, in 11.8 seconds. Peak process-tree RSS was 117,760,000 bytes (112.3 MiB) with those CPU and memory limits. A separate synthetic PostgreSQL end-to-end run sampled about 117 MiB on Windows. Production Chromium/OCR peak RSS and the VM's available memory require measurement during the manual run.

To suspend both schedules immediately:

```bash
for name in sheriff-sale-ingestion sheriff-sale-auction-day; do
  kubectl -n sheriff-sale patch cronjob "$name" --type=merge -p '{"spec":{"suspend":true}}'
done
```

Resume with `bash deploy/ingestion/activate.sh`. Activation checks the latest manual real Job for the deployed digest, verifies its committed outcome in the pod report, and exercises the public endpoints before enabling scheduling. After Job history expires, run a fresh manual verification. To restore a known worker image, use its previously deployed immutable digest. The deploy script preserves suspend flags:

```bash
read -rp 'Previous verified sha256 digest, including sha256: ' digest
bash deploy/ingestion/deploy.sh "ewr.vultrcr.com/hattab484964/sheriff-sale-ingestion@$digest" deploy
```

An image rollback leaves the PVC, source history and database checkpoint intact. A failed 011 transaction rolls itself back. For an explicit return to publication 010, suspend the Phase 1 schedules, wait for active Jobs, and run `deploy/ingestion/rollback-publication.sql` as `app` in pgAdmin. It restores the previous view bindings and current-area caches, preserving the newer data for inspection. Worker 0010 requires publication 011. Keep schedules suspended until a compatible release is restored. Retain a populated ledger during rollback. The Alembic downgrade guard permits removal only when the ledger is empty. With schedules suspended and the empty ledger verified as the owner, the repository-root command for reverting only Alembic 0010 is `uv run alembic -c alembic.ini downgrade 0009_rolling_market`. Reconnect using `uv run sheriff-pipeline db status` to verify the installed revision. A backup restore is a separate DBA operation.

### Windows migration and verification alternative

From the repository root, using the authorized schema-owner environment or local protected .env and a verified connection to `llc`:

```powershell
Set-Location 'C:\Users\moham\Documents\ChatGPT\sheriff-sale-platform'
$env:POSTGRES_SCHEMA = 'sheriff_sale_platform'
uv run sheriff-pipeline db status
# Proceed only for the intended postgres-prod/llc database at 0009_rolling_market.
uv run sheriff-pipeline db upgrade
uv run sheriff-pipeline db status
```

In pgAdmin, use the role-management login to create the standalone login role, set its password in Login/Group Roles, and use `app` in Query Tool to execute, in order, `deploy/public-platform/011-sheriff-sync.sql`, `deploy/ingestion/worker-grants.sql`, and `deploy/ingestion/verify.sql`. The Alembic version and independent public SQL release are separate checks. Creating the Secret, deploying the CronJobs and running the manual checks still happen against K3s. A historical backfill and an API/frontend restart are unnecessary.
