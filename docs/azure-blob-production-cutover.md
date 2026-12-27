# Azure Blob production cutover

**Decision: hold activation.** The live read-only inventory on December 26, 2026 identified 27 source documents, 27 distinct keys and hashes, and 19,456,370 bytes. The Windows archive supplied 26 verified keys. Document 29 is absent from that tree. Its expected length is 734,898 bytes and its canonical key is `raw/sheriff-sales/2027/01/results/3406939838370b811c16835998c00921c4c8ca0f6677264f83e949633203ab1f.pdf`. A separate read-only retrieval from its tracked official county URL matched the recorded length and SHA-256. The recovered key is under .scratch/azure-blob-recovery in the Windows checkout. Together the two local sources cover all 27 production keys. The live Azure container still needs reconciliation. Repeat the inventory during the maintenance window.

The configured external PostgreSQL endpoint reached `postgres-prod`, database `llc`, as `app`. The internal worker endpoint is `postgres-prod-rw.database.svc.cluster.local:5432/llc` as `sheriff_sync`. The installed revision was `0010_sheriff_sync` with one publication checkpoint. The public API health endpoint returned HTTP 200. This session had no configured Kubernetes context. Live Azure authentication, live Secret contents, PVC coverage and current schedule suspension remain unverified.

## Storage inventory and operation

| Dependency and classification | Previous production location | Azure worker |
|---|---|---|
| Original, revised, historical and quarantined PDFs — durable source archive | Worker PVC under /data/raw/sheriff-sales | Private ingestion container, same raw/sheriff-sales/YYYY/MM/kind/SHA256.pdf and _undated partitions, all existing document types |
| Final JSON — durable execution report | /data/sync/reports/UUID.json | reports/sheriff-sync/YYYY/MM/DD/UUID.json, exact queued bytes in PostgreSQL, terminal JSON on stdout |
| County ETag / Last-Modified — synchronization state | /data/sync/validators/URL-hash.json | sheriff_http_validators links the URL to source_documents.id, county headers and verified Azure URI/ETag. Legacy cache files can be retained. The first run warms the new table. |
| Hash, length, key, source URL, extraction status, quarantine, listings — operational state/evidence | Ingestion PostgreSQL | Existing ingestion schema; no change to CNPG volumes or backup credentials |
| Publication checkpoint, active source IDs, website views — operational state | sheriff_sync_publications and sheriff_sale_public | Same atomic publication transaction. sheriff_sync_reports adds run UUID, immutable payload, readiness, delivery time and key. |
| HTTP bodies and parsing — temporary | Memory plus /data/raw/sheriff-sales/_incoming | Sequential bounded 64 MiB downloads, disposable staging under /data |
| OCR, browser, temp extraction, home, cache — temporary | /tmp and worker staging | TMPDIR=/data, HOME=/tmp; both are emptyDir. Image contains read-only browser/OCR executables. |
| .env, offline archive, reports, development fixtures and optional token files — development | Windows checkout or explicit data directory | Local backend remains available. Production reads env and Secret references. |

Each CronJob retains its Eastern schedule, UID 10001, read-only root, 1 GiB memory limit and disabled API token automount. /data allows 512 MiB and /tmp 256 MiB. Ephemeral-storage request 512 MiB and limit 1 GiB allow staging and pod logs. Startup requires at least 192 MiB free. The worker takes the same database advisory lock as local ingestion. The deployment suspends the managed schedules and checks for unfinished ingestion Jobs before changing the shared ConfigMap. Coordinate operators during cutover and exclude ad hoc local writers. The historical PVC stays available. A migration pod is required only during operator maintenance.

A verified read records the object version. On a later run HEAD on that exact unsigned URI confirms its ETag before using a county validator. A changed or uncached object version requires full SHA-256 and length verification. Explicit BlobNotFound triggers unconditional county retrieval. Unknown 404s, permission errors and mismatched bytes stop the operation. Every new object uses conditional creation and full readback before database registration. Interrupted uploads can be retried by key. An orphan created before database rollback is reused on a matching revision. Same-day unchanged runs skip view refresh. Quality failures preserve the previous publication.

## Production authorization and status

| Item | Status | Evidence or outstanding gate |
|---|---|---|
| Azure authentication implementation | IMPLEMENTED AND TESTED | Offline SAS wire tests, exact container read/create profile |
| Real Azure authentication | UNKNOWN | Explicit production probe approval required |
| PDF archive integration | IMPLEMENTED AND TESTED | Conditional PUT, digest and length checks, missing/corrupt and lost-response tests |
| Execution report storage | IMPLEMENTED AND TESTED | Immutable payload, post-commit failure and retry-only container |
| PostgreSQL synchronization state | IMPLEMENTED AND TESTED | Disposable PostgreSQL and fresh containers |
| Worker PVC removal | IMPLEMENTED AND TESTED | Two clean container filesystems; both templates use emptyDir |
| Existing archive migration | CREATED BUT NOT APPLIED | All 27 tracked keys available and verified locally; production upload and final audit require approval |
| Database migrations | CREATED BUT NOT APPLIED | 0011_blob_sync tested on disposable PostgreSQL; production remains at 0010 |
| Docker image | IMPLEMENTED AND TESTED | Local build and installed worker smoke; registry publication awaits approval |
| GitHub Actions | CREATED BUT NOT APPLIED | Local workflow validation; no production dispatch |
| Kubernetes manifests | CREATED BUT NOT APPLIED | Local Kubernetes schema validation; no cluster changes |
| Production deployment | CREATED BUT NOT APPLIED | Approved digest, database upgrade, reconciliation and manual run pending |
| CronJob activation | BLOCKED | Both manifest defaults are suspended; separate activation approval required |

**Production database change report.** Ingestion schema migration, worker grants and historical Blob backfill are CREATED BUT NOT APPLIED. Publication DDL, historical database backfill, public-view refresh for the migration, API deployment and CNPG changes are NOT REQUIRED. Source counts, existing revision and API health are APPLIED AND VERIFIED observations of the existing target. The owner `app` must create the two new tables and grant `sheriff_sync` SELECT, INSERT and UPDATE on each. No new sequence grant is needed. Production privileges for these future objects await the post-migration check.

## Local verification record

The final worker image ID was `sha256:2af437d640743352d70280aabe024e250b0dde71c4e65b4e3f58f71fc4204aa4` (local image ID only). Its network-isolated SAS smoke test passed conditional create, verified readback and duplicate handling. A separate connection to disposable PostgreSQL 17 confirmed revision 0011_blob_sync, both tables and their expected columns. The full suite used the official PDF fixtures and the final image: **219 passed, 2 skipped**. The skipped tests require unrelated research and valuation browser previews. The suite emitted one dependency deprecation warning. The focused Blob, SAS and sync suite passed all 30 tests. A worker/DB clock-skew issue exposed by the full suite was corrected by keeping parcel last-seen timestamps monotonic; the change requires no data rewrite.

Ruff formatting, lint, strict mypy, Bash syntax checks and actionlint passed. Kubeconform validated the three worker resources and two rendered probe resources. Server-side admission, registry pull and the production SAS wire path still require an approved cluster execution. Historical reports and old validator files on the PVC remain available for retention and investigation.

## SAS and diagnostics

Both templates select SHERIFF_PDF_ARCHIVE=azure, SHERIFF_BLOB_ACCOUNT=sheriffsaleingest2026, SHERIFF_BLOB_CONTAINER=ingestion and SHERIFF_BLOB_AUTH=sas-connection-string. The Secret reference is sheriff-sale/sheriff-blob-ingestion-sas, key AZURE_STORAGE_CONNECTION_STRING. The adapter accepts the explicit HTTPS account BlobEndpoint and SharedAccessSignature. It checks sr=c, sp=rc, spr=https, an explicit active validity interval and the supported service version. It signs direct HTTPS requests inside the transport. Logs and report keys use unsigned locations. Azure enforces the signed container. A 403 alone cannot identify which container was signed. Local filesystem, bearer-token-file and federated alternatives remain available.

Run credential-health in a newly created maintenance pod. It prints the authentication mode, effective expiration timestamp, remaining seconds and most urgent warning below 30, 14, 7 or 1 day. Review these fields in each run report. Expiry, future start, invalid profile, endpoint mismatch, missing Secret key and less than 3,300 seconds of remaining lifetime block the operation. A missing required Kubernetes Secret/key prevents pod startup; inspect pod events without retrieving Secret data. A TLS/network failure warrants checking DNS and egress to the configured account. A 403 warrants checking container, signature, validity, account policy, permissions and IP restrictions with the issuer. A missing container requires correcting the target. A hash/length conflict requires retaining the original evidence and investigating the recorded key.

For authorized rotation, have the credential owner update the existing Secret/key through the organization's secret-management channel. Keep its name, namespace and key. Pods take the new value at creation. Run the health check in a new pod and, with separate write approval, the one-object probe. Retire the prior credential under the issuer's process. The image digest can stay the same.

## Commands I need to run on my Vultr VM

Run these blocks in order **after approval for each production action**. Start from a checkout containing the reviewed changes. The commands assume kubectl targeting this K3s cluster, Bash, jq, Python 3.12, uv, PostgreSQL client tools and an authorized candidate digest already published to the Vultr registry. Publishing the branch/image and dispatching the deployment workflow require separate approval. For initial cutover choose workflow **deploy** only. Its deploy step performs the suspension, Secret-presence checks, server dry-run and digest-pinned apply below; use one deployment path. Both other modes perform a deployment followed by a manual run and require a successful reconciliation for that digest.

~~~bash
cd "$(git rev-parse --show-toplevel)"
git branch --show-current
kubectl config current-context
kubectl -n sheriff-sale get cronjobs,jobs,pvc
kubectl -n database get svc postgres-prod-rw
read -rp 'Reviewed registry image ending in @sha256:<64 hex>: ' REF
test "${REF%@*}" = ewr.vultrcr.com/hattab484964/sheriff-sale-ingestion
[[ ${REF##*@} =~ ^sha256:[0-9a-f]{64}$ ]]
bash deploy/ingestion/prepare-storage.sh
bash deploy/ingestion/deploy.sh "$REF" deploy
kubectl -n sheriff-sale get cronjob sheriff-sale-ingestion sheriff-sale-auction-day -o custom-columns='NAME:.metadata.name,SUSPENDED:.spec.suspend,IMAGE:.spec.jobTemplate.spec.template.spec.containers[0].image'
~~~

After the successful probe and complete archive audit, the owner script below opens a loopback port-forward, guards the cluster/database/role/revision, upgrades, grants the two tables and reconnects for verification. In pgAdmin connect to llc as app, use Query Tool to run `deploy/ingestion/verify.sql` after migration. Check revision 0011_blob_sync, both table definitions and all six privilege rows true. Stop on any discrepancy. For Windows migration administration, open a PowerShell terminal in the checkout and run `kubectl -n database port-forward svc/postgres-prod-rw 15432:5432`. In a second terminal use the existing authorized app connection with POSTGRES_SCHEMA=sheriff_sale_platform. Verify the same target identity in pgAdmin before running `uv run sheriff-pipeline db upgrade`. Execute the GRANT statement in upgrade-blob-state.sh as app and reconnect for verify.sql. Use either migration procedure once.

For an approved probe, the script takes the actual deployed digest, generates a fresh UUID and synthetic PDF, and renders the existing SAS Job overlay. It creates one retained object under probes/sheriff-sync, verifies readback, then checks duplicate handling and stable ETag in another process. It has no DB Secret, service-account token or PVC. Neither deployment nor migration invokes this script.

~~~bash
bash deploy/ingestion/probe.sh
bash deploy/ingestion/archive-pod.sh azure
k=(kubectl -n sheriff-sale)
pod=sheriff-archive-maintenance
cli=/app/.venv/bin/sheriff-pipeline
"${k[@]}" exec "$pod" -- "$cli" sync credential-health
"${k[@]}" exec "$pod" -- "$cli" sync archive-inventory
if "${k[@]}" exec "$pod" -- test -d /legacy; then
  "${k[@]}" exec "$pod" -- "$cli" sync migrate-archives --from-dir /legacy --dry-run
fi
~~~

The default maintenance pod uses emptyDir only. To inventory a retained PVC instead, start archive-pod.sh pvc-source in place of archive-pod.sh azure. A partial source tree can yield a nonzero dry-run with missing IDs. Review every ID. To check an already known Azure object without a write or listing permission, use the exact key, digest and byte count from source_documents.

~~~bash
read -rp 'Known canonical Azure PDF key: ' key
read -rp 'PostgreSQL SHA-256: ' hash
read -rp 'PostgreSQL byte count: ' size
"${k[@]}" exec "$pod" -- "$cli" sync check-object "$key" "$hash" "$size"
~~~

## Windows PowerShell commands for historical archives

Run this from Windows with the existing read-only-capable PostgreSQL configuration. The staging helper selects tracked paths only, validates canonical path, size and SHA-256, and writes a new transfer file. It excludes unrelated assessment trees. Azure credentials stay in Kubernetes. Supply the actual SSH destination for the existing VM.

~~~powershell
Set-Location 'C:\Users\moham\Documents\ChatGPT\sheriff-sale-platform'
$bundle = Join-Path $env:TEMP ("sheriff-verified-" + [guid]::NewGuid() + ".tgz")
uv run python deploy/ingestion/stage-windows-archives.py data $bundle --supplement-from .scratch/azure-blob-recovery
if ($LASTEXITCODE -ne 0) { throw "Staging failed" }
$vmLogin = Read-Host 'Existing SSH user@Vultr-host'
scp $bundle "${vmLogin}:$(Split-Path -Leaf $bundle)"
if ($LASTEXITCODE -ne 0) { throw "Transfer failed" }
Write-Output (Split-Path -Leaf $bundle)
~~~

The already prepared bundle is `.scratch/azure-blob-recovery/verified-archives.tgz`. Its SHA-256 is `80ea3a92d8f42a09d8a1efccabf080ccddfe239fa1b9473f6f452abd6aef7ff5`. A separate readback verified every tar member against the live database. To transfer that exact file after authorization, use:

~~~powershell
Set-Location 'C:\Users\moham\Documents\ChatGPT\sheriff-sale-platform'
$vmLogin = Read-Host 'Existing SSH user@Vultr-host'
scp .scratch/azure-blob-recovery/verified-archives.tgz "${vmLogin}:verified-archives.tgz"
~~~

### Continue on the VM

Stage the Windows bundle inside the maintenance emptyDir. The read-only PVC can also supply the recovered results key if an older bundle omitted it. Other sources can supply the same relative layout. Use a complete dry-run to reconcile the **current** inventory before authorizing writes. Resolve newly missing or conflicting entries by exact key. Keep both schedules suspended. If a maintenance pod expires, create another short-lived pod, restage the bundle, then repeat; verified Azure objects persist.

~~~bash
read -rp 'Transferred bundle filename: ' bundle
test -f "$HOME/$bundle"
if [[ $bundle == verified-archives.tgz ]]; then
  echo "80ea3a92d8f42a09d8a1efccabf080ccddfe239fa1b9473f6f452abd6aef7ff5  $HOME/$bundle" | sha256sum -c -
fi
kubectl -n sheriff-sale exec "$pod" -- mkdir -p /data/staged
kubectl -n sheriff-sale exec -i "$pod" -- tar -xzf - -C /data/staged < "$HOME/$bundle"
key=raw/sheriff-sales/2027/01/results/3406939838370b811c16835998c00921c4c8ca0f6677264f83e949633203ab1f.pdf
if "${k[@]}" exec "$pod" -- test -f "/legacy/$key"; then
  "${k[@]}" exec "$pod" -- mkdir -p "/data/staged/$(dirname "$key")"
  "${k[@]}" exec "$pod" -- cp -n "/legacy/$key" "/data/staged/$key"
fi
"${k[@]}" exec "$pod" -- "$cli" sync migrate-archives --from-dir /data/staged --dry-run
~~~

Require zero missing/corrupt IDs and verified + ready_to_upload equal to registered. An already verified Azure object also satisfies its row. After upload authorization:

~~~bash
set -e
"${k[@]}" exec "$pod" -- "$cli" sync migrate-archives --from-dir /data/staged --apply
bash deploy/ingestion/reconcile.sh
bash deploy/ingestion/upgrade-blob-state.sh
"${k[@]}" delete pod "$pod" --wait=true
bash deploy/ingestion/run.sh dry-run
bash deploy/ingestion/run.sh run
bash deploy/ingestion/verify-site.sh
~~~

Inspect the final JSON and check the latest UUID in sheriff_sync_publications and sheriff_sync_reports using verify.sql. Verify publication_status, delivered_at and report_key. The dry-run writes execution evidence. Only the real run registers changed sources and publishes. With **separate activation approval** run:

~~~bash
bash deploy/ingestion/activate.sh
~~~

## Failure recovery, cost and rollback

A successful publication with failed report delivery returns nonzero and prints the committed publication status. The frozen JSON in the queue records delivery as pending. PostgreSQL delivered_at and terminal stdout record confirmed delivery. Retry by the same execution UUID, including after a lost PUT acknowledgment or a crash after publication commit. Recovery can reconstruct the committed snapshot from sheriff_sync_publications. A running row without a checkpoint or frozen terminal payload identifies an interrupted run. Check live Jobs and rerun synchronization after the original worker exits. If PostgreSQL is unreachable after target validation, the worker attempts direct report delivery and emits delivered_without_database_receipt on verified success. Retain stdout and reconcile this UUID before rerunning. Jobs have zero pod retries so a report failure cannot automatically start a second ingestion. A full disk or failed preflight also stops publication.

~~~bash
bash deploy/ingestion/archive-pod.sh azure
read -rp 'Failed report execution UUID: ' execution
kubectl -n sheriff-sale exec sheriff-archive-maintenance -- /app/.venv/bin/sheriff-pipeline sync retry-report "$execution"
kubectl -n sheriff-sale delete pod sheriff-archive-maintenance --wait=true
~~~

Cost counters in the frozen JSON cover PDF operations before report delivery. SAS create additionally checks whether the target exists; each new report normally needs GET, PUT, GET. RSS includes child processes. temporary_bytes samples files under /data every 100 ms; very short-lived staging files and /tmp are outside that peak estimate. In a one-document offline container trial, changed ingestion uploaded a 1,681-byte PDF, downloaded 3,362 verified bytes, and used three simulated Blob requests before report delivery. Unchanged sync made one HEAD, transferred zero PDF bytes and refreshed zero views. Sampled peak RSS was about 111 MiB in each run and sampled staging usage was zero. These figures use a simulated service, tiny fixture, and bearer-token fixture authentication. Measure actual SAS operation counts and RSS on representative production runs before reducing resource limits.

For approved rollback, stop all writers, finish pending report deliveries, remove any completed maintenance pod by name, and run the script below. It mounts the retained PVC on a short-lived pod, creates a new directory on it, restores from the old archive and Blob, verifies all tracked rows, and selects local storage on the suspended templates using the schema-compatible candidate image. Preserve all Windows, PVC, Blob and database history. If recovery cannot verify every tracked key, leave both schedules suspended. A later return to Azure requires another reconciliation and activation. Reverting only the image to the preceding release would leave its Alembic head incompatible.

~~~bash
bash deploy/ingestion/rollback-storage.sh
kubectl -n sheriff-sale get cronjobs
~~~

The Azure-specific run/activation scripts require delivered Blob reports. For a separately approved local rollback trial, create a one-shot Job from the suspended local CronJob and verify its local report plus SQL checkpoint before making a separate scheduling decision. API, frontend and database service restarts are unnecessary for this storage change.
