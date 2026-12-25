# Phase 1 production migration readiness

**NO-GO for production execution.** The database layout matches the expected starting point and the disposable rehearsal passed. Recovery of the production database, worker authentication from K3s, storage headroom and a quiet window still need evidence. One app session had held a transaction open for ten days. Review time was 2026-12-25 00:17–00:21 UTC (December 24 Eastern). All production database inspection used read-only transactions. No credentials, Secret values or connection strings are included.

## 1. Completed infrastructure

| Component | Status | Evidence |
|---|---|---|
| Main and worker image | COMPLETED AND VERIFIED | Local and remote main at 584557158de5249c013905671daedfad1d1ff299. CI passed 46 tests, smoke-tested the worker and pushed the image pinned in the review pod. |
| Production database and ownership | COMPLETED AND VERIFIED | Writer postgres-prod, PostgreSQL 18.3, database llc, 1805 MB. Connected as app. This role owns llc, both sheriff schemas and the inspected public relations. |
| Worker identity | COMPLETED AND VERIFIED | sheriff_sync is LOGIN INHERIT, with no superuser, createdb, createrole, replication or bypass-RLS flags. No role membership in either direction or direct local/shared dependency recorded for this role at inspection. |
| Worker password and sheriff-sale/sheriff-sale-sync-postgres | COMPLETED BUT NOT VERIFIED | Operator reports both are set, with key POSTGRES_URL. Current key presence and successful login from the worker namespace need independent checks. |
| Existing public API | COMPLETED AND VERIFIED | Production health returned HTTP 200. The API manifest references sheriff-public-reader/key url. Group sheriff_public_reader and login sheriff_web have the read access described below. |
| Worker deployment | NOT APPLIED | At the reviewed SHA the push run failed during deploy. Historical namespace and registry Secret checks passed. Worker Secret lookup failed before the PVC check or any manifest apply. This predates the reported Secret creation. Live resources unavailable from this workstation. |

[GitHub Actions build and deployment evidence](https://github.com/The-Hustler-Hattab/sheriff-sale-platform/actions/runs/51690966384)

## 2. Remaining database changes

| Area | Production status | Effect |
|---|---|---|
| Ingestion schema | NOT APPLIED | Version table contains 0009_rolling_market. Repository head and only pending revision is 0010_sheriff_sync. |
| Public SQL 011 | NOT APPLIED | No supplemental MV, new swap indexes, before_sync or sync_retired caches found. Current cache chain matches the script guard. |
| Worker permissions | NOT APPLIED | Effective CONNECT and TEMP already exist. Neither target schema grants effective USAGE or CREATE. Checked 36 tables, 24 views, five materialized views and 18 ingestion sequences. Worker had no effective relation reads, writes, maintenance or sequence USAGE. |
| Historical backfill | NOT REQUIRED | Neither migration rewrites historic sale records or reruns historical valuation. Archive file restoration remains a separate, outstanding deployment prerequisite. |
| Initial cache population | NOT APPLIED | SQL 011 reads existing records and populates three materialized views during installation. Subsequent six-view worker refresh and first synchronized publication are separate, outstanding steps. |
| Current API availability | COMPLETED AND VERIFIED | Health reachable at review. Post-migration API compatibility requires a fresh live smoke test. API/frontend restart is NOT REQUIRED by the SQL changes. |
| PVC, archive restore, initial synchronization, publication of new source records, schedule activation | NOT APPLIED | Operator-reported outstanding. No such actions were performed in this review. |

**0010.** Creates sheriff_sale_platform.sheriff_sync_publications with execution_id UUID primary key, completed_at timestamptz non-null default clock_timestamp(), source_ids bigint[] non-null and report jsonb non-null. Creates a primary-key index and a descending completed_at index. Advances sheriff_alembic_version. The ledger starts empty. There is no data backfill, existing sale table alteration, new function or trigger.

**011.** Creates populated sheriff_sale_public.supplemental_postponements and unique supplemental_postponements_case on sale_date, case_number, sale_number. It uses current county postponement records, ranks by printed date, and requires agreement on the source and at most one distinct continued date among the top-ranked rows. Replaces legal_listings with its installed column order/types. A matching current notice can change effective status, continuation, outcome URL/text and update time for an active or postponed listing without an existing outcome URL, subject to printed-date or update-time precedence. Existing terminal outcomes keep precedence.

The script renames dashboard_market_current and rolling_market_current to dashboard_market_before_sync and rolling_market_before_sync with their existing indexes, data and ACLs. It recreates the two populated caches under the original names, calculates current active counts from legal_listings, reuses the installed dashboard definition, creates unique sync_rolling_area_id and sync_dashboard_area_id on (geography,area_id), and rebinds rolling_market_listings to the new OIDs. It copies nonowner SELECT and grant options. The retained caches therefore also remain readable by previous grantees. Reader access to these two additional historical snapshots should be explicitly accepted before proceeding. No new persistent function, trigger or raw sale edit. Public values can change at commit even before the first worker run.

**Catalog baseline.** occurrences (4,808 kB) feeds assessments, calendar, deeds, listings, resolved_listings, rolling_market_current and sale_notices. deeds (664 kB) feeds listings and sale_notices (3,800 kB) feeds legal_listings. The current rolling and dashboard caches are each 320 kB. The downstream chain of the swapped pair is rolling_market_current → dashboard_market_current → rolling_market_listings. Existing indexes cover occurrence identity, calendar, municipality, property and ZIP, deed history and sale-notice identity. The two caches have unique rolling_market_current_id and dashboard_market_current_id indexes. Neither cache had custom nonowner grants other than SELECT. Public baseline was 9,398 listings and 9,398 distinct IDs, 26 source documents and 9,194 raw sale records. Rebaseline immediately before execution.

## 3. Exact order and implementation differences

1. Obtain recovery evidence and capacity checks. Identify the long transaction's owner and confirm the window with the DBA, backup operator and scheduler owner.
2. With separate authorization, authenticate using the existing Secret in the reviewed pod. Record the worker OID/flags, current ACLs, object definitions, counts and API baseline.
3. In the approved migration window, pin main to the reviewed SHA. Confirm no active writers, mixed installation or retired objects. Use schema owner app for 0010, reconnect, then apply 011 once. Reconnect and check publication and reader access before granting worker privileges.
4. As the object owner apply worker-grants.sql, reconnect, compare ACLs and run the post-grant worker preflight and API checks. Stop there for database-only authorization.
5. PVC provisioning, archive transfer and audit, suspended deployment, first controlled sync, inspection of its ledger and deliberate activation are later authorizations. No historical database backfill or manual production refresh is part of the migration.

Bypass prepare-db.sh for this installation. Its CREATEROLE prompt, conditional CREATE ROLE and optional password initialization are unnecessary. Its single supplemental-object installation marker cannot validate a mixed state. Skip worker-secret.sh, which provisions a missing Secret and treats existing name presence as sufficient. Skip prepare-storage.sh, which patches schedules and can create the PVC. No CREATEROLE, worker password, new Secret, workflow dispatch or PVC is needed for owner-side DDL.

## 4. Backup readiness

**BLOCKED.** WAL archiving was enabled. PostgreSQL reported 472 successful archives, zero failures and a last success near 00:12:58 UTC. The timestamp is for a WAL segment. Most recent successful base or logical backup, age, sanitized destination, llc coverage, retention, restore history and actual achievable recovery point are **UNKNOWN — ACCESS UNAVAILABLE**. The workstation had no kube context. Azure CLI had a cached account but the storage inquiry failed authentication (AADSTS9002313). No validated production restore procedure or restore evidence was located in the repository.

Admin: reauthenticate with Azure interactively and run the following on the authorized K3s/backup host. Record timestamps in UTC, age at maintenance time, method, backup ID, Azure account/container/prefix without tokens, encryption/access dependencies and earliest/latest recoverable time.

~~~bash
kubectl -n database get cluster.postgresql.cnpg.io postgres-prod -o custom-columns='CLUSTER:.metadata.name,PRIMARY:.status.currentPrimary,FIRST_RECOVERABLE:.status.firstRecoverabilityPoint,LAST_BACKUP:.status.lastSuccessfulBackup'
kubectl -n database get backups.postgresql.cnpg.io -o custom-columns='NAME:.metadata.name,CLUSTER:.spec.cluster.name,METHOD:.spec.method,PHASE:.status.phase,START:.status.startedAt,STOP:.status.stoppedAt'
kubectl -n database get scheduledbackups.postgresql.cnpg.io
az login
az storage blob list --auth-mode login --account-name "$ACCOUNT" --container-name "$CONTAINER" --prefix "$PREFIX" --num-results '*' --query 'sort_by([].{name:name,modified:properties.lastModified}, &modified)[-10:]' -o table
~~~

Set ACCOUNT, CONTAINER and PREFIX to the backup operator's actual identifiers. If Azure uses a vault or another backup product, inspect that service's recovery-point inventory instead. For physical CNPG recovery match cluster system identity, a completed base backup and contiguous WAL through the intended recovery time. For a logical dump verify archive contents include both llc schemas, data, ACLs and required role/global definitions or a separate globals backup. For a volume snapshot verify all required database/WAL volumes and the documented consistency procedure. A completed job or recent blob alone is insufficient.

**Request a fresh pre-change backup** through the existing approved process, with enough time for verification. Recover to a separate isolated cluster/database, with jobs disabled and isolated credentials/endpoints. Verify llc at 0009, both schemas, row counts, public reads, roles/grants and ability to reach the intended pre-change UTC point. Record restore commands appropriate to the installed CNPG plugin/backup method, elapsed time, recovery point and operator. Freshness, disk capacity for recovery and acceptable recovery time/loss need admin sign-off. [CloudNativePG recovery](https://cloudnative-pg.io/documentation/current/recovery/)

## 5. Maintenance window and locks

Reserve **01:00–02:00 America/New_York on a confirmed non-auction day** as a provisional staffed window. Choose the date only after checking active traffic, Azure/CNPG backup times, county jobs and other scheduled writers. Allow time for verification and rollback. This is a staffing reservation. Neither production migration duration nor full refresh duration has been measured. Time 0010, 011, each of the six sequential refreshes and rollback on an isolated production-sized restore with psql timing enabled. Allow measured rollback time plus margin before starting.

At 00:20:58 UTC there were five other llc sessions. One app session was idle, app PID 3085787 was idle **in transaction for 10 days and 16 minutes**, and three sheriff_web sessions had restricted activity details. The old session held 16 relation locks, zero on sheriff relations at that instant. No visible lock wait. DBA should identify its client, coordinate a clean transaction end or account for its snapshot and confirm a fresh full-visibility lock check. No session was terminated. Production free disk, peak temp use, VM load, other scheduling systems and per-query timings are unknown.

0010 takes catalog/new-table/index locks and updates the version row. SQL 011 reads upstream data, populates and indexes new caches, and takes exclusive DDL locks when replacing views and renaming caches. Readers can delay DDL and queue behind it until commit. Its 15-second lock timeout applies per acquisition. Statement execution, WAL, temp usage and replica lag can still be substantial. Later ordinary REFRESH MATERIALIZED VIEW can block readers of the refreshed object. Rollback also refreshes two caches and needs its own window. [PostgreSQL locking](https://www.postgresql.org/docs/18/explicit-locking.html)

## 6. Risks, tests and mitigations

- Capture version, dependency graph, ACLs and row counts before and after each commit. 0010, 011 and grants are three commit boundaries. Never rerun 011 on a mixed, retired or already-installed publication. Abort on unexpected schema changes, duplicate IDs, unaccounted row loss, reader regressions or unacceptable lock waits.
- **Disposable tests — COMPLETED AND VERIFIED.** On a loopback-only Windows PostgreSQL 17 instance, created 0009 plus public SQL through 010, then tested pinned 0010 twice, 011, grants twice, preservation of an existing worker OID and flags, worker maintenance and protected assessment restrictions, API reader SELECT and denied ingestion writes. Injecting an unexpected downstream view caused 011 to fail and roll back its supplemental object. Removing the disposable dependency allowed install, publication rollback and empty-ledger downgrade. The targeted suite passed **13 tests** covering fixture listing counts, API privacy, status changes, deduplication, failed publication, retry, archive repair and rollback. This verifies logic on fixtures. Production 18.3 scale, storage, actual passwords, Secret and backup restore still require their own checks.
- The public API uses separate credentials. Test the website, listing detail, API and export at the existing origin after changes. The public contract stays on the original relation names. A read-only group has no ingestion access; inherited rights on retained old caches are a specific exception to the original nine-object surface.
- No automation should write during the migration. Kubernetes Forbid is per CronJob. The two schedules share hours, and legacy/external writers can overlap. Inventory other namespaces, VM timers, GitHub workflows and existing Jobs. The worker advisory lock is additional protection.

## 7. Required privileges and their limits

Owner app can install the schema and public SQL and grant rights on its objects. Grant sequence USAGE as the owner of each sequence; verify ownership if any grant fails. No cluster-admin database role is required for the normal path. The worker currently lacks both schema usages and all object/sequence rights below. Existing effective CONNECT/TEMP are sufficient today; the script grants them directly. TEMP is used for prepublication comparison.

| Object in sheriff_sale_platform unless qualified | Proposed rights | Reason |
|---|---|---|
| sheriff_alembic_version, current_property_assessments, assessment_source_documents | SELECT | Revision preflight and matching input |
| source_documents | SELECT INSERT UPDATE | Register documents, processing results and current revision |
| quarantine_records | SELECT INSERT UPDATE | Record parsing failures and resolve or reopen tracked records |
| sale_property_parcels | SELECT INSERT UPDATE | Persist parcel matches and reconcile existing match state |
| sale_records, sale_properties | SELECT INSERT UPDATE DELETE | Parse accepted rows, correct same-document reparses and remove obsolete child rows. Ordinary new revisions create new records. DELETE is confined to these two tables by ACL, but is table-wide within them. |
| parcel_match_history, sheriff_sync_publications | SELECT INSERT | Append match audit history and a transactional publication checkpoint; read previous entries for reconciliation/restart |
| Six identity sequences | USAGE | IDs for source_documents, sale_records, sale_properties, quarantine_records, sale_property_parcels, parcel_match_history |
| Public listings, resolved_listings, legal_listings, rolling_market_listings, calendar, listing_market_areas | SELECT | Preflight, comparisons, publication counts and auction-day lookup |
| Public supplemental_postponements, occurrences, deeds, sale_notices, rolling_market_current, dashboard_market_current | SELECT MAINTAIN | Refresh the six projections and inspect results |

Grant USAGE on sheriff_sale_platform and sheriff_sale_public. Grant no schema CREATE, role membership, blanket table rights, ownership, TRUNCATE or assessment/market input writes. MAINTAIN on the six relations permits other maintenance operations under PostgreSQL 18, including applicable VACUUM, ANALYZE, CLUSTER, REINDEX and LOCK TABLE. Removing DELETE, replacing UPDATE with column privileges or withholding MAINTAIN breaks the current worker preflight or a real reparse/refresh path. Narrowing requires coordinated application changes, for example a fixed-relation owner-controlled refresh interface, or moving destructive reparse work to a separate operator and changing preflight and reconciliation accordingly. [PostgreSQL privileges](https://www.postgresql.org/docs/18/ddl-priv.html)

## 8. Kubernetes readiness and login probe

**UNKNOWN — ACCESS UNAVAILABLE** for live Deployments, Secret/key, PVC, storage classes, VM disk/CPU/memory, current schedules and Jobs. Run on an authorized VM/context. These commands print only Secret presence/type and key booleans.

~~~bash
kubectl config current-context
kubectl get namespace sheriff-sale database
kubectl -n database get service postgres-prod-rw
kubectl -n sheriff-sale get deployment sheriff-public-api sheriff-public-web -o wide
kubectl -n sheriff-sale get secret vultr-regcred -o go-template='{{.type}} {{if index .data ".dockerconfigjson"}}key-present{{else}}key-missing{{end}}{{"\n"}}'
kubectl -n sheriff-sale get secret sheriff-sale-sync-postgres -o go-template='{{.metadata.name}} {{if index .data "POSTGRES_URL"}}key-present{{else}}key-missing{{end}}{{"\n"}}'
kubectl get storageclass,pv
kubectl get pvc -A -o wide
kubectl get nodes -o custom-columns='NAME:.metadata.name,CPU:.status.allocatable.cpu,MEMORY:.status.allocatable.memory,EPHEMERAL:.status.allocatable.ephemeral-storage'
kubectl top nodes
kubectl top pods -A
kubectl get cronjobs -A -o custom-columns='NS:.metadata.namespace,NAME:.metadata.name,SUSPENDED:.spec.suspend,SCHEDULE:.spec.schedule,TZ:.spec.timeZone,ACTIVE:.status.active[*].name'
kubectl get jobs -A -o wide
systemctl list-timers --all
crontab -l
df -h
df -i
~~~

Check VM timers/crontabs under all relevant service identities and other CI schedules. Check the actual backing filesystems for K3s local-path, PGDATA/WAL and temp tablespaces. On the database primary pod, if approved for read-only exec, use the mount check below. Review storage-provider free capacity, reservations, bound volume topology, node pressure and available CPU/memory on its node. The worker PVC requests 10 GiB ReadWriteOnce without a named StorageClass. A Pending claim can be expected with WaitForFirstConsumer, but data access and free bytes still need verification. Database-only migration does not require a worker PVC.

~~~bash
primary=$(kubectl -n database get cluster.postgresql.cnpg.io postgres-prod -o jsonpath='{.status.currentPrimary}')
kubectl -n database exec "$primary" -c postgres -- df -h
kubectl -n database exec "$primary" -c postgres -- df -i
~~~

Both declared CronJobs initially have suspend=true: sheriff-sale-ingestion at 05/11/17/23 Eastern and sheriff-sale-auction-day hourly 08–18 Eastern with an application auction-day check. deploy.sh starts missing/unmanaged jobs suspended but preserves the suspend state of an existing phase1-managed job, including false. It patches the legacy sheriff-sale-ingestion-auction-day if found. A redeploy is therefore not proof of suspension. The main-path push workflow and manual modes deploy, dry-run and run can apply resources; even dry-run mode deploys first. No dispatch during review.

**Authentication plan — READY FOR AUTHORIZATION.** The manifest [phase1-auth-review.yaml](phase1-auth-review.yaml) mounts no volumes, has no service-account token, runs the pinned worker image as nonroot and opens a read-only session. It validates the expected URL fields before opening the connection, rejects unexpected options and checks connected database llc, session/current user sheriff_sync, cluster postgres-prod and primary status. Expected host postgres-prod-rw.database.svc.cluster.local and port 5432. Its strict accepted format mirrors worker-secret.sh. An alternate legitimate TLS configuration requires inspection and an adapted probe. Do not print the environment or Secret. Before grants a PASS means authentication only. Failure before the identity query can be DNS, network policy, TLS or login. Distinguish pod startup/image pull and missing Secret key via pod status.

**Future authorized commands**, from checkout containing the review manifest. A name collision should stop the operator. Delete only the pod just created and inspected. After grants use the same reviewed probe with CHECK_WORKER_GRANTS=true in a local copy and a new pod name.

~~~bash
kubectl create -f docs/phase1-auth-review.yaml
kubectl -n sheriff-sale get pod sheriff-sync-auth-review -w
# Stop the watch after Succeeded or Failed, then inspect the exit code and fixed output.
kubectl -n sheriff-sale get pod sheriff-sync-auth-review -o jsonpath='{.status.containerStatuses[0].state.terminated.exitCode}'
kubectl -n sheriff-sale logs sheriff-sync-auth-review
kubectl -n sheriff-sale delete pod sheriff-sync-auth-review
~~~

## 9. Blocking issues and responsibilities

The pod manifest passed strict Kubernetes schema validation and its embedded Python parsed locally. The baseline catalog/count queries ran successfully in a read-only transaction on llc. A successful pod run will prove the Secret permits this connection under the server's configured authentication policy. If password-specific evidence is required, the DBA must also confirm the matching pg_hba rule requires password authentication. The probe never reads password hashes or performs a negative login test.

| Owner | Required evidence or decision |
|---|---|
| Azure/CNPG backup administrator | Fresh verified recovery point, destination and llc coverage; isolated restore rehearsal with elapsed time. Interactive Azure sign-in or read-scoped backup access is required. |
| K3s/VM administrator | Supply authorized SSH/context, capacity and conflict inventory. Authorize transient auth pod separately. Confirm worker login and network reachability, PVC/storage plan for later deployment. |
| Database/session owner | Resolve or account for PID 3085787, recheck all sessions and locks with suitable monitoring rights, measure runtime on restored data, approve headroom and rollback budget. |
| Release owner | Accept reader access to retained caches, confirm exact revision/digest, compatible baseline, quiet window, no concurrent writers and explicit scope. Stop on drift or failed verification. |
| Codex after access and explicit authorization | Can repeat read-only checks, run the auth probe, execute the pinned migration-only steps as app, reconnect, compare both reader and worker privileges and smoke-test the site. Restore/cutover, worker deployment, synchronization and schedule activation each need their own applicable authorization. |

## 10. Ordered rollback and recovery

1. Stop at the first failed stage. Keep workers suspended and verify no active Job or manual writer. Record failing statement, UTC, version, object names, ACLs, counts and API health. SQL 011 and the grant script each wrap their changes in a transaction. Reconnect to determine the last committed stage.
2. If only 0010 committed, keep the compatible empty ledger while investigating 011. Fix the dependency/lock/storage cause and request authorization to resume. A failed 011 rolls back its own objects. If only grants failed, verify committed 011 first and retry the reviewed grant transaction.
3. If grants committed and must be withdrawn, compare the recorded pre-change direct ACLs with the current ACLs, including object OIDs. For the verified starting state with no direct worker grants, generate the inverse below and review it before applying **while the new caches still have their original names**. Preserve any independently added privileges. The change to database CONNECT/TEMP removes the new direct grants only; inherited PUBLIC privileges persist.
4. For committed 011, use the repository rollback once as app. It restores the pre-sync legal view, renames current caches to *_sync_retired, restores the old names, refreshes the two restored caches and rebinds the listing view. The supplement and retired data remain for diagnosis. A second execution is invalid. Reconnect and rerun section 12 and the site check; compare original supported reader names, definitions, counts and core outcomes.
5. If reverting 0010 is necessary, confirm the ledger is empty, no worker or later revision depends on it, and authorize a pinned Alembic downgrade to 0009_rolling_market with the same connection and advisory lock as below. The revision rejects a nonempty ledger. Retain publication history if any sync occurred. Do not reactivate the worker against a rolled-back release.
6. If SQL recovery cannot restore service, recover the verified pre-change point into a separate CNPG cluster. Validate data and API with a private endpoint, account for writes since that point and obtain explicit cutover authorization. Keep the old cluster intact through acceptance. The actual Azure recovery configuration and credentials must come from the backup owner.

~~~bash
# With the section 11 owner connection, after rechecking the pre-change ACL baseline:
umask 077
undo=$(mktemp)
python3 - "$undo" <<'PY'
from pathlib import Path
import sys
src = Path("deploy/ingestion/worker-grants.sql").read_text()
body = src[src.index("GRANT CONNECT"):src.rindex("COMMIT;")]
body = body.replace("GRANT ", "REVOKE ").replace(" TO sheriff_sync", " FROM sheriff_sync")
Path(sys.argv[1]).write_text("BEGIN;\n" + body + "COMMIT;\n")
PY
cat "$undo"
# Only after review and rollback authorization:
psql -X -v ON_ERROR_STOP=1 -f "$undo"
psql -X -v ON_ERROR_STOP=1 -f deploy/ingestion/rollback-publication.sql
~~~

## 11. Proposed migration-only execution commands

**NOT APPLIED.** Start from Windows PowerShell. Use an operator host with the reviewed main checkout, its locked Python 3.12 environment, psql, kubectl, Bash and jq. Copy the three review files alongside that checkout for checks. Do not pass passwords or DSNs to ssh. Open two SSH sessions to the same host. From this workspace:

~~~powershell
Set-Location 'C:\Users\moham\Documents\ChatGPT\sheriff-sale-platform'
$vm = Read-Host 'Authorized SSH user@host'
ssh $vm
~~~

First SSH terminal, leave this command in the foreground; stop it with Ctrl-C after verification.

~~~bash
kubectl config current-context
kubectl -n database port-forward --address=127.0.0.1 service/postgres-prod-rw 15432:5432
~~~

Second SSH terminal, from the approved checkout root. Advance one block at a time. The environment uses libpq's password prompt input for app only. PGOPTIONS bounds lock acquisition and sets an example five-minute statement ceiling; choose the actual ceiling using the restore rehearsal. Do not enable shell tracing. For pgAdmin use the same verified tunnel/llc/app target and Query Tool for the SQL files in order; the Alembic revision still runs through the pinned CLI/Python environment.

~~~bash
set -euo pipefail
set +x
test "$(git rev-parse HEAD)" = 584557158de5249c013905671daedfad1d1ff299
git diff --exit-code HEAD -- src/sheriff_pipeline deploy/public-platform deploy/ingestion uv.lock
export PGHOST=127.0.0.1 PGPORT=15432 PGDATABASE=llc PGUSER=app PGSSLMODE=require
export PGOPTIONS='-c lock_timeout=15s -c statement_timeout=5min'
trap 'unset PGPASSWORD' EXIT
read -rsp 'Existing schema-owner app password: ' PGPASSWORD
echo
export PGPASSWORD
test "$(psql -XAt -v ON_ERROR_STOP=1 -c "SELECT current_database()='llc' AND current_user='app' AND current_setting('cluster_name')='postgres-prod' AND NOT pg_is_in_recovery()")" = t
psql -X -v ON_ERROR_STOP=1 -f docs/phase1-review-checks.sql
bash deploy/ingestion/verify-site.sh
~~~

Record the results in a protected operator log. Require 0009 only, original definitions and counts, nine supported reader names, expected flags and no worker membership. Require absence of the ledger, supplement, new indexes and old/retired caches; the following guard also rejects a mismatched worker identity. Run only after section 9 clears.

~~~bash
test "$(psql -XAt -v ON_ERROR_STOP=1 <<'SQL'
SELECT (SELECT array_agg(version_num::text) FROM sheriff_sale_platform.sheriff_alembic_version)=ARRAY['0009_rolling_market']
AND EXISTS(SELECT FROM pg_roles WHERE rolname='sheriff_sync' AND rolcanlogin AND NOT (rolsuper OR rolcreatedb OR rolcreaterole OR rolreplication OR rolbypassrls))
AND NOT EXISTS(SELECT FROM pg_auth_members WHERE 'sheriff_sync'::regrole IN (member,roleid))
AND NOT EXISTS(SELECT FROM pg_class WHERE relnamespace IN ('sheriff_sale_platform'::regnamespace,'sheriff_sale_public'::regnamespace)
 AND relname IN ('sheriff_sync_publications','supplemental_postponements','supplemental_postponements_case','rolling_market_before_sync','dashboard_market_before_sync','rolling_market_sync_retired','dashboard_market_sync_retired','sync_rolling_area_id','sync_dashboard_area_id'));
SQL
)" = t

uv run --locked --no-default-groups --python 3.12 python - <<'PY'
from alembic import command
from sqlalchemy import text
from sqlalchemy.engine import URL
from sheriff_pipeline.postgres import alembic_config, checked_connection, create_database_engine, exclusive_run, revision_status
url = URL.create("postgresql+psycopg2", username="app", host="127.0.0.1", port=15432, database="llc", query={"sslmode":"require"})
engine = create_database_engine(url, "sheriff_sale_platform")
with checked_connection(engine) as c, exclusive_run(c):
    target = c.execute(text("SELECT current_database(), current_user, current_setting('cluster_name'), pg_is_in_recovery()")).one()
    status = revision_status(c)
    if tuple(target) != ("llc","app","postgres-prod",False) or status.current != ("0009_rolling_market",) or status.latest != ("0010_sheriff_sync",):
        raise SystemExit("Unexpected target or revision")
    c.commit()
    cfg = alembic_config()
    cfg.attributes["connection"] = c
    command.upgrade(cfg, "0010_sheriff_sync")
PY
test "$(psql -XAt -v ON_ERROR_STOP=1 -c 'SELECT version_num FROM sheriff_sale_platform.sheriff_alembic_version')" = 0010_sheriff_sync
psql -X -v ON_ERROR_STOP=1 -f deploy/public-platform/011-sheriff-sync.sql
psql -X -v ON_ERROR_STOP=1 -f docs/phase1-review-checks.sql
~~~

Inspect counts, bindings and nine reader names before continuing. Run grants, then verify from new connections. For an authorized empty-ledger downgrade use the same Python block with expected current revision 0010_sheriff_sync, the additional empty-ledger check, and command.downgrade(cfg, "0009_rolling_market") in place of upgrade.

~~~bash
psql -X -v ON_ERROR_STOP=1 -f deploy/ingestion/worker-grants.sql
psql -X -v ON_ERROR_STOP=1 -f deploy/ingestion/verify.sql
psql -X -v ON_ERROR_STOP=1 -f docs/phase1-review-checks.sql
bash deploy/ingestion/verify-site.sh
unset PGPASSWORD
~~~

## 12. Post-migration verification SQL and acceptance

[phase1-review-checks.sql](phase1-review-checks.sql) runs read-only before and after installation. [verify.sql](../deploy/ingestion/verify.sql) adds ledger columns, indexes, owner, grants, public definition and latest reports after installation. These queries return evidence; inspect results even when psql exits successfully.

- Require llc/app/postgres-prod primary, head 0010, original worker OID/flags and zero memberships. Verify ledger has the four documented columns, two indexes and zero rows immediately after migration. The empty publication-history query is expected.
- Require all six working MVs populated; original cache pair retained under before_sync names; two new unique area indexes; the effective legal view references the supplement; downstream bindings point to the new current pair. Compare source and sale counts, listing count and unique IDs against the immediate baseline. Investigate changed status distributions against eligible notices.
- Require exact worker rights from section 7, no rights on unrelated ingestion relations, six sequence USAGE grants, zero worker schema CREATE. The read group and sheriff_web should retain SELECT on assessments, calendar, dashboard_market_current, deeds, listing_market_areas, market_quarterly_statistics, rolling_market_current, rolling_market_history and rolling_market_listings, plus the retained caches explained above. Require zero ingestion reads and zero application writes/maintenance for both identities.
- Repeat the auth pod with the read-only preflight enabled. On the VM use the commands below; they validate the live Secret using the actual worker image without starting synchronization. Run the site smoke test against the same origin. Record HTTP/API outcomes and checks independently from publication and ingestion.

~~~bash
postprobe=$(mktemp)
sed -e 's/name: sheriff-sync-auth-review/name: sheriff-sync-grants-review/' -e 's/CHECK_WORKER_GRANTS, value: "false"/CHECK_WORKER_GRANTS, value: "true"/' docs/phase1-auth-review.yaml > "$postprobe"
kubectl create -f "$postprobe"
kubectl -n sheriff-sale get pod sheriff-sync-grants-review -w
# End watch after terminal state. Require both PASS lines and exit 0.
kubectl -n sheriff-sale logs sheriff-sync-grants-review
kubectl -n sheriff-sale get pod sheriff-sync-grants-review -o jsonpath='{.status.containerStatuses[0].state.terminated.exitCode}'
kubectl -n sheriff-sale delete pod sheriff-sync-grants-review
~~~

**Decision: NO-GO.** Approve production migration only after recovery, login, headroom, session review and the measured maintenance window have been verified. Authorization for the database migration can be limited to sections 11–12; ingestion deployment and activation remain separate decisions.
