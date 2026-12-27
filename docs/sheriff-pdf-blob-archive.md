# Sheriff PDF originals on Azure Blob Storage

**Production cutover:** Follow the [disposable-worker runbook](azure-blob-production-cutover.md) for the current branch. The PVC deployment, inventory counts and installation sequence below describe the preceding release.


The default archive is local. A worker can select one authoritative archive for sheriff PDF originals. PostgreSQL continues to store the relative key, SHA-256 and length. The PVC remains mounted for /data/sync/reports, conditional HTTP validators and temporary PDF inspection. Keep both CronJobs suspended throughout the migration and rollback rehearsal.

## Configuration

| Setting | Value or purpose |
|---|---|
| SHERIFF_PDF_ARCHIVE | local (default) or azure |
| SHERIFF_BLOB_ACCOUNT | sheriffsaleingest2026 (default) |
| SHERIFF_BLOB_CONTAINER | ingestion (default), private |
| SHERIFF_BLOB_AUTH | federated (Azure default), access-token-file, or sas-connection-string |
| SHERIFF_BLOB_ACCESS_TOKEN_FILE | Absolute path to a mounted raw Entra **Storage access token** for access-token-file mode |
| AZURE_TENANT_ID, AZURE_CLIENT_ID | UUIDs of the separately approved tenant and workload identity |
| AZURE_FEDERATED_TOKEN_FILE | Readable projected service-account assertion file. The client rereads it when acquiring a new access token. |
| SHERIFF_DATA_DIR | Existing data directory, normally /data on the worker PVC |
| POSTGRES_URL, POSTGRES_SCHEMA | Existing ingestion connection and schema used by the inventory and worker |

The adapter uses the already-locked HTTPX package and Azure's public-cloud Blob REST API. Federation exchanges a projected assertion. The opt-in file mode reads a supplied bearer token separately for each request. The SAS mode uses the dedicated AZURE_STORAGE_CONNECTION_STRING environment reference and direct HTTPS. See the [SAS handoff and probe](blob-probe-sas/README.md) for accepted fields and account prerequisites. Token exchange and Blob requests use separate trusted hostnames. The adapter sends conditional Put Blob with If-None-Match: *, then reads back and verifies size and SHA-256, including when a competing request already created the object. This is application-level create-only behavior. Service-enforced retention or WORM is a separate Azure policy decision. [Microsoft's Put Blob reference](https://learn.microsoft.com/en-us/rest/api/storageservices/put-blob) and [federated client credentials flow](https://learn.microsoft.com/en-us/entra/identity-platform/v2-oauth2-client-creds-grant-flow)

The key shape is raw/sheriff-sales/YYYY/MM/kind/SHA256.pdf or raw/sheriff-sales/_undated/kind/SHA256.pdf. The key must match the tracked digest. Reads reject conflicting hashes, sizes, oversized bodies and encoded representations. The PDF limit is 64 MiB. Malformed PDFs within that limit can still be preserved as evidence for quarantine. A missing object can be restored from verified original bytes. A corrupt existing blob stops that operation for investigation. The application never deletes it. A transport or authorization failure fails the operation and can be retried after recovery. A PUT that succeeds before a timeout or database failure may leave an unreferenced valid object; retry verifies and reuses it. Re-keying retains the old object and verifies the destination before recording its key.

## Approval sequence

For the SAS connection-string path, follow the [SAS runbook](blob-probe-sas/README.md). For an Entra bearer token, follow the [access-token handoff and Job overlay](blob-probe-access-token/README.md). It bypasses the issuer transition. The [federated alternative](blob-probe/README.md) remains available. Steps 2–3 below describe federation; use the supplied principal's existing data permissions for access-token-file mode.

1. **Inventory.** Reconcile the two reported PVC PDFs and database-tracked keys against the verified local inventory: 28 canonical PDF keys, 27 distinct digests, and 20,158,969 PDF bytes. Exclude the 22 assessment artifacts under `raw/sheriff-sales/2027/01/listings/data/` when staging. Keep both archives.
2. **Identity design.** Stage the public issuer transition directly on the sole cluster during the approved maintenance window, with independent console recovery and an exact configuration rollback. Keep the worker local.
3. **Authorize access separately.** Bind the dedicated service account to the identity and grant known-key read and create at the ingestion container as detailed in the direct plan.
4. **Canary.** Run the separately approved, deterministic one-object probe in the real ingestion container through the worker identity and network path. Require verified creation, readback and an unchanged ETag after a fresh-process duplicate.
5. **Backfill with the worker still local.** Use a separately authorized one-off process with read-only access to the source trees and database inventory. Set azure only on that process. Provide each source root containing raw/sheriff-sales. Restore scans database references and uploads only verified tracked originals. A first pass may return nonzero while rows can only be satisfied by the second tree. Review missing/corrupt IDs after each pass. Never drop an unmatched original or silently rename a database key. Approve disposition of extra files separately.
6. **Accept or stop.** Require a fresh full Azure audit with verified == registered, zero missing/corrupt IDs and successful exit. Reconcile distinct keys and checksums with both inventories; registered and expected_bytes count database rows and may count shared keys repeatedly. Confirm successful reads without any local PDF fallback, a controlled reparse on disposable data, and the rollback exercise below. Review request volume, runtime, memory, network capacity and costs.
7. **Cutover decision.** Obtain separate approval for image build/deployment and for setting azure on the suspended workers. Check both live suspend flags before and after any future deploy because the deploy script preserves existing activation. An initial monitored manual run and schedule activation each require separate authorization. Verify DB keys and file integrity, PVC reports and validators, and publication outcome after any authorized run. No database migration, grant change, publication refresh or API restart is required for the archive switch.

### Commands for the approved backfill session

Run only in an authorized job/operator environment with the verified identity, approved data mounts and existing database configuration. These examples use Bash. audit-archives reads each entire referenced PDF to check SHA-256. restore-archives modifies the selected archive only. Both use the existing database advisory lock; keep writers idle.

~~~bash
export SHERIFF_DATA_DIR=/data
SHERIFF_PDF_ARCHIVE=local sheriff-pipeline sync audit-archives

# Set Azure identity settings through the approved workload configuration.
SHERIFF_PDF_ARCHIVE=azure sheriff-pipeline sync audit-archives
SHERIFF_PDF_ARCHIVE=azure sheriff-pipeline sync restore-archives --from-dir /data
SHERIFF_PDF_ARCHIVE=azure sheriff-pipeline sync restore-archives --from-dir /mnt/verified-local-archive
SHERIFF_PDF_ARCHIVE=azure sheriff-pipeline sync audit-archives
~~~

### Rollback

Before any Blob-only writes, keep the local archive selected and confirm its inventory covers the required rows. If new objects or re-keyed paths exist only in Blob, first stop writers, retain Blob read access, check PVC free space and copy the missing or damaged tracked originals back. The local restore path checks the database length and digest before atomic replacement. Never roll back by changing the setting alone when coverage differs.

~~~bash
SHERIFF_PDF_ARCHIVE=local sheriff-pipeline sync restore-archives --from-blob
SHERIFF_PDF_ARCHIVE=local sheriff-pipeline sync audit-archives
~~~

Require a complete local audit, spot-check source reads and verify both CronJobs are suspended before selecting local for future runs. Preserve Blob objects, local archives, the PVC and database metadata. If Blob is unavailable, use --from-dir with the verified retained source trees or a verified backup. Stop if any tracked key is unrecoverable. No source PDF deletion is part of this plan.
