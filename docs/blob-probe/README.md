# Direct Blob cutover on the sole Vultr K3s cluster

For a user-supplied Entra Storage access token, use the [access-token probe overlay](../blob-probe-access-token/README.md). The following procedure covers the federated alternative.

**Decision now: preparation only.** This path uses the existing single-node cluster and the real private container. Each numbered gate needs its own applicable operator approval. Stop at any failed gate. Keep both CronJobs suspended and the existing PVC bound and mounted throughout. The production ingestion container's contents are unknown. A denied portal list operation provides no inventory.

## 1. Establish a recoverable starting point

The K3s owner needs a console path independent of Kubernetes, a staffed restart window, the installed K3s version and effective server arguments, and a recoverable snapshot suitable for the actual datastore. Record the exact previous K3s configuration and service startup overrides in the operator's existing secure backup system. Preserve the database, volume, local PDF sources, and the exact deployed worker deployment inputs, image digest and suspend flags. Verify no active/manual ingestion Jobs or other writers. Record node readiness, DNS, CNPG primary health, and public API/site health before the change. If there is no independent way to restore the server configuration and restart K3s, stay on local storage.

Select a DNS/TLS owner, a stable public HTTPS issuer URL and a public JWKS URL. The repository has no confirmed operator-owned issuer host. An existing application origin alone is insufficient. Confirm external DNS resolution and certificate renewal, the exact issuer spelling, reachability from Entra, and restricted write access to public discovery and JWKS. Keep signing keys private. Assign an owner for overlap during public-key rotation and endpoint monitoring. If no operator-owned hostname is available, defer this route or separately authorize the documented Arc-hosted issuer route.

## 2. Change the issuer while the worker still uses local storage

Publish the discovery document and **public keys only** at the approved endpoints. Verify issuer, JWKS URL, public key IDs, and TLS chain. On a compatible K3s version, preserve existing API audiences and all unrelated arguments. Under kube-apiserver-arg in the effective K3s server configuration, stage repeated service-account-issuer values: current internal issuer first, new public issuer second. Set service-account-jwks-uri to the public JWKS URL as applicable. Confirm the installed version supports the repeated flags and determine how K3s merges its defaults and service overrides before restarting. Do not add the Azure exchange audience to Kubernetes API audiences.

From the independent console restart the single K3s server in the approved window. Check the actual accepted issuers, node readiness, existing Kubernetes API clients, DNS, CNPG, and application baseline. Only then switch order to issue new tokens with the public issuer first and retain the previous issuer for validation. Restart and repeat health checks. Verify a newly projected token has the exact new issuer and intended audience without printing it, and verify existing service accounts can still use the Kubernetes API. No writes to Azure Storage are necessary at this gate.

**Rollback on either restart:** restore the saved configuration/order and service overrides through the console, restart K3s, and recheck the baseline. Where supported, restore the old issuer as primary while temporarily accepting the new issuer so issued tokens can drain. If a full config restore drops that acceptance, expect affected pods to need fresh projected tokens; account for them in the maintenance window. Do not rotate signing keys during the issuer switch. Keep the discovery endpoint and overlapping verification keys available through token expiry and cache overlap. [Kubernetes issuer discovery](https://kubernetes.io/docs/tasks/configure-pod-container/configure-service-account/) · [K3s workload identity configuration](https://learn.microsoft.com/en-us/azure/azure-arc/kubernetes/workload-identity)

## 3. Authorize one identity and the production-scope synthetic probe

Prepare a dedicated service account sheriff-blob-writer in sheriff-sale with no application Kubernetes RBAC grants. Bind a user-assigned managed identity through a federated credential with the exact new issuer, subject system:serviceaccount:sheriff-sale:sheriff-blob-writer, and audience api://AzureADTokenExchange. Use its client UUID for the pod and principal ID for role assignment. Review who can run a pod as that service account or request its tokens.

Assign a custom Azure data role only on the following resource. Use empty management Actions and the two DataActions ending in containers/blobs/read and containers/blobs/add/action under Microsoft.Storage/storageAccounts/blobServices/. Exclude the Blob.List suboperation of read by a version 2.0 assignment condition, restrict allowed blob paths to raw/sheriff-sales/*, and review inherited roles. Do not grant overwrite/delete or enable shared key to make a duplicate attempt pass. Confirm the actual endpoint DNS, storage firewall and egress path from the node, including private routing if required. A private container can use several network configurations. [Put Blob permissions](https://learn.microsoft.com/en-us/rest/api/storageservices/put-blob) · [Blob role assignment conditions](https://learn.microsoft.com/en-us/azure/storage/blobs/storage-auth-abac-attributes)

~~~
/subscriptions/<subscription>/resourceGroups/<storage-rg>/providers/Microsoft.Storage/storageAccounts/sheriffsaleingest2026/blobServices/default/containers/ingestion
~~~

An isolated-container test can help investigate privileges. The gate for this cutover is a successful **one-object probe in ingestion using the exact worker identity, candidate image and network path**. Approve the synthetic key and its retention before submitting the Job. The probe never lists or deletes blobs and never contacts PostgreSQL or mounts the PVC.

### Offline preparation (PowerShell, repository root)

Use a fresh run UUID for each proposed create. The default describe phase computes a small, valid one-page PDF in memory and prints its key, size and SHA-256. It uses no credential, token file, cloud client or network connection.

~~~powershell
$runId = [guid]::NewGuid().ToString()
.venv/Scripts/python.exe -I -B docs/blob-probe/probe.py $runId
kubectl kustomize docs/blob-probe
~~~

For an authorized execution, copy the complete docs/blob-probe directory to a separate operator work directory. In that copy replace the five REPLACE_ markers with the approved worker image **pinned by digest and containing the Blob adapter**, the new run UUID, its approved digest, the tenant UUID, and the exact workload client UUID. Render again and inspect the generated Job and script ConfigMap. The template pins account, container, namespace, service account and token audience. Keep the labels, network policies, node placement, DNS, proxy configuration, security context and registry access equivalent to the actual worker. Check both CronJobs' effective egress if their component labels select different policies; a PASS covers only the tested policy path. Do not push through the main deployment workflow to run this probe. Use a separately approved candidate image build if the deployed image predates the adapter.

### Future operator commands after explicit approval

From the rendered-and-reviewed operator copy, on the authorized context, first confirm the namespace, both live suspend flags and absence of active ingestion Jobs. The fixed Job name must be free. Create only the approved bundle. Record the Job UID, image digest, identity principal/client IDs, role scope, run UUID and output. The script obtains a short-lived assertion only inside the approved pod. It never emits token material.

~~~bash
kubectl create -k .
kubectl -n sheriff-sale get job sheriff-blob-cutover-probe -w
# Stop the watch on Complete or Failed; a timeout or incomplete Job fails acceptance.
kubectl -n sheriff-sale logs job/sheriff-blob-cutover-probe -c probe
kubectl -n sheriff-sale get job sheriff-blob-cutover-probe -o jsonpath='{.status.conditions}'
~~~

Require explicit BlobNotFound for the approved key, conditional creation, verified full readback, then a duplicate PUT in a fresh Python process using newly acquired authentication. Both byte comparisons must pass and the service ETag must remain identical across the duplicate. HEAD request IDs are recorded for correlation. A 403, ambiguous 404, unexpected pre-existing object, mismatch, or changed ETag stops the cutover. On an ambiguous outcome after PUT, keep the key and obtain a separately approved known-key read to reconcile it. The create phase deliberately refuses an existing key. A short-lived probe does not demonstrate projected-token rotation over time. If required, verify that separately before enabling unattended operation.

After recording evidence, remove only the created Job and generated ConfigMap using the same unchanged operator copy (kubectl delete -k .). Leave the synthetic blob for the agreed retention or a separately approved storage administrator cleanup. Recheck both suspend flags. On failure leave the worker local, investigate effective permissions/network, and revoke the new assignment and federated trust if abandoning the trial. Preserve read access until any required reverse copy has finished.

## 4. Backfill and acceptance with worker still local

Under separate data-transfer approval, capture the current database-tracked keys, lengths and hashes and reconcile them against the two reported PVC PDFs and the local inventory. The local tree had 28 canonical PDF keys, 27 different digests, 20,158,969 PDF bytes and 22 unrelated assessment files under 2027/01/listings/data/. Stage only explicitly verified keys. Keep distinct referenced keys even when bytes match. Do not use a recursive tar of the whole tree. Resolve missing sources, legacy keys and existing conflicts individually.

Run the audit/restore commands in the [archive runbook](../sheriff-pdf-blob-archive.md) in a separately approved one-off worker. Classify known keys before copying. Treat access failures independently from missing blobs. Accept only a fresh Azure audit with all registered rows verified, no missing/corrupt IDs and a reconciled key manifest. Exercise reverse restore to a separate empty local directory with adequate free capacity and verify it against the same inventory. Retain the original archives and PVC.

## 5. Change the suspended templates; keep a tested return path

After acceptance, the deployment owner can separately authorize the candidate digest, dedicated service account and projected volume for both existing CronJobs. Keep default token automount false, their schedules and suspend=true, database configuration, and sheriff-sale-data PVC. Mount the explicit Azure audience token read-only at /var/run/secrets/azure/token and supply AZURE_TENANT_ID, AZURE_CLIENT_ID, AZURE_FEDERATED_TOKEN_FILE, SHERIFF_BLOB_ACCOUNT=sheriffsaleingest2026, SHERIFF_BLOB_CONTAINER=ingestion and SHERIFF_PDF_ARCHIVE=azure. Preserve reports, validators and staging on /data. Verify the live rendered templates against the saved baseline. A first manual ingestion is another approval. Schedule activation is outside this cutover.

**Archive rollback:** leave writers idle. Before Blob-only writes, verify local coverage and restore the saved local templates/image. After Blob-only writes or re-keying, keep the Blob-capable image and identity available for a one-off reverse restore: select local, run sync restore-archives --from-blob, then sync audit-archives against the PVC. Require complete hash/size coverage before restoring local worker templates. If Azure is unavailable, recover any missing keys from verified backups; stop until coverage is complete. Then restore saved templates, confirm both suspend flags and PVC binding, and remove temporary access only after acceptance. No database migration, refresh or service restart is part of the archive backend switch. The K3s issuer restart is a separate control-plane operation.
