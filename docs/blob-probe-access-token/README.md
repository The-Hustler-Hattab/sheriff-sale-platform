# Supervised Blob probe with a mounted access token

This local overlay describes one synthetic Job in `sheriff-sale` against `sheriffsaleingest2026/ingestion`. It uses the same archive settings and HTTP adapter as the worker. It inherits the pinned-image placeholder, digest approval, five-minute deadline and fresh-process duplicate check from the [base probe](../blob-probe/README.md). The rendered Job uses the default Kubernetes service account with token automount disabled. Its only credential volume is a reference to an operator-managed Secret. The Job has no database connection or PVC mount.

## Permission and credential handoff

1. The operator selects a principal **already authorized** for the intended container and obtains a short-lived Entra access token for Azure Storage (scope when requesting the token: `https://storage.azure.com/.default`). Record principal ID, scope and expiry separately. A management-plane token, SAS, account key, refresh token or Kubernetes assertion will not authenticate through this mode. Bearer-token authentication is independent of the account Shared Key setting. Results apply to the supplied principal; the Kubernetes service account name conveys no Azure grant.
2. For the single-block PUT, GET and HEAD used here, the intended container-level data permissions are `Microsoft.Storage/storageAccounts/blobServices/containers/blobs/add/action` and `Microsoft.Storage/storageAccounts/blobServices/containers/blobs/read`. Use a known-key read condition excluding the `Blob.List` suboperation and restrict the allowed path to `raw/sheriff-sales/*` where appropriate. Check inherited rights. Overwrite, delete, list, delegation keys and management access are unnecessary. Stop and review a duplicate PUT denied under create-only permissions. [Put Blob authorization](https://learn.microsoft.com/en-us/rest/api/storageservices/put-blob) · [Read and list suboperations](https://learn.microsoft.com/en-us/azure/storage/blobs/storage-auth-abac-attributes)
3. Under separate authorization, use your existing secure secret-delivery process to populate namespace `sheriff-sale`, Secret `sheriff-blob-access-token`, key `access-token`. Supply only the raw token as ASCII, optionally followed by a newline. Keep its value out of chat, source, YAML, shell arguments/history, diagnostic dumps and logs. The repository contains only the mount reference. Verify the UID/GID 10001 workload can read the file, and restrict access to the Secret and to workloads able to mount it.
4. Check expiry **before** starting. Allow the whole five-minute probe deadline plus margin; a future ingestion Job can run for 55 minutes. Name an operator responsible for replacement. The application opens the mounted file on every Blob request, including PUT readback and HEAD. Kubernetes directory-mounted Secret updates can take time to propagate. On a 401/403, stop, verify expiry/audience/permissions and projection of the replacement, then reconcile any ambiguous write by known key. There is no automatic renewal or fallback to another identity.

## Local review and later acceptance

From the repository root, choose a fresh UUID and render without contacting the cluster:

~~~powershell
$runId = [guid]::NewGuid().ToString()
.venv/Scripts/python.exe -I -B docs/blob-probe/probe.py $runId
kubectl kustomize docs/blob-probe-access-token
~~~

For a separately approved execution, copy **both** sibling probe directories into the same operator work directory. In the base Job copy set the candidate image by digest, UUID, and approved synthetic SHA-256. Render the **access-token-file overlay**, not the base. Review the final Job and generated script ConfigMap. Require no unresolved placeholders, no workload assertion projection or tenant/client ID, and no live credential values. Confirm the actual worker network policy, node placement and storage endpoint match. Never substitute a secret value into the template.

Accept only explicit BlobNotFound, create and full hash/size readback, then duplicate PUT from a fresh process with the same ETag. Record the non-secret key, digest, ETags, request IDs and exit status. An ambiguous 404, expired/denied credential, existing object at the initial check, or changed ETag fails the gate. Keep the approved synthetic object for the agreed retention. Remove the probe resources and retire the short-lived Secret through the operator's approved process.

Keep ingestion local until this probe and the [backfill and reverse-restore checks](../sheriff-pdf-blob-archive.md) pass. A future worker cutover would require a separately reviewed template change with the same auth selection, Secret directory mount and verified principal. Preserve the existing PVC, reporting paths and both suspend flags. Token mode requires no issuer transition or service restart.
