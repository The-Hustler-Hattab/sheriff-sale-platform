# One-shot ingestion SAS probe

The [rendered ConfigMap and Job](probe.yaml) target namespace sheriff-sale. The review copy has one unresolved field, the worker image digest. The standalone Job is held with `spec.suspend: true`. It has no CronJob owner, database reference or PVC mount. The operator reports a 224-byte value under the dedicated Secret key and both production CronJobs suspended on the same image digest. SAS usability and support in the deployed image remain unverified.

| Field | Value for approval |
|---|---|
| Run UUID | b424bde7-f9eb-40cf-b0a2-65388ed55960 |
| Account / container | sheriffsaleingest2026/ingestion |
| Synthetic object | raw/sheriff-sales/_undated/unknown/9744a823a838b70648908c3df76ecac2dde2936f6d17a4f9e61b68e940171b3e.pdf |
| Expected SHA-256 | 9744a823a838b70648908c3df76ecac2dde2936f6d17a4f9e61b68e940171b3e |
| Expected size | 631 bytes |
| Job | sheriff-blob-cutover-probe-b424bde7 |
| ConfigMap | sheriff-blob-probe-code-kh72ht662f-b424bde7 |
| Runtime | UID/GID 10001, default service account, token automount disabled, 300-second deadline, zero Job retries |

## Establish the candidate image

The repository root [Dockerfile](../../../Dockerfile) copies src into the image and installs the project non-editably in /app/.venv. The [ingestion workflow](../../../.github/workflows/deploy-sheriff-ingestion.yml) builds from the repository root, tags the full Git SHA, runs CLI smoke checks, pushes to ewr.vultrcr.com/hattab484964/sheriff-sale-ingestion, and captures the registry manifest digest from the push output as build.outputs.ref. K3s uses vultr-regcred to pull this image. The rendered ConfigMap supplies the probe script. The image must supply the SAS adapter and settings.

1. Obtain separate approval to publish a reviewed candidate containing the local SAS source. Record its exact source revision. Neither the previously documented Phase 1 digest nor the currently deployed CronJob digest establishes that the source was included.
2. Use the standalone [build-only helper](../build/build-worker.ps1) from the repository root on a local, egress-isolated Docker engine. Confirm the node architecture from existing operator evidence. With PowerShell 7, stage the exact inputs and record the working-tree fingerprint:

       pwsh -NoProfile -File docs/blob-probe-sas/build/build-worker.ps1

   With a warm cache for **both** Dockerfile RUN instructions (including the final non-editable installation for these exact sources), the build-only invocation for an amd64 node is:

       pwsh -NoProfile -File docs/blob-probe-sas/build/build-worker.ps1 -Build -Platform linux/amd64

   The helper records the two base image IDs, build-input manifest and local candidate image ID. It uses an empty Docker client config, loads the image into the local daemon and runs no tests. Buildx RUN networking is disabled. Base tags and an offline RUN alone cannot establish a full cache hit or block the builder's own registry resolution. Use this invocation under a no-install constraint only when matching RUN layers and engine egress isolation are already established. Otherwise pause before building. The existing main-branch workflow couples publication with deployment, including its dry-run mode.

   If Docker Desktop is unavailable, the quickest alternative under the same restrictions is an existing warm Linux CI runner or build host with this source fingerprint already present, PowerShell 7, Git, Docker Engine, Buildx, the target architecture, and a persistent local image store for later publication. Run only the build helper there. A fresh hosted runner cannot be assumed to have these inputs. No eligible remote runner was established from the local repository. The SAS source is currently uncommitted, so checking out the current commit alone is insufficient.

   Cache inputs to verify are the uv image ghcr.io/astral-sh/uv:0.13.14 (GHCR), python:3.12-slim-bookworm (Docker Hub library/python), Linux Python packages from the lockfile's package index and the Hatchling build backend, Debian Bookworm apt metadata and packages (including libatomic1, tesseract-ocr, tesseract-ocr-eng, tini and browser system libraries), and the matching Playwright 1.66.0 Chromium headless shell and browser dependencies from Playwright's distribution and Debian. The Windows virtual environment cannot supply these Linux layers.

3. After **separate publication approval**, on the publishing runner with the built image and operator-managed registry access, use the evidence directory printed by the helper. Tag by the recorded source fingerprint and push exactly that local image:

       $repo = 'ewr.vultrcr.com/hattab484964/sheriff-sale-ingestion'
       $id, $localTag, $platform = (Get-Content (Join-Path $evidence 'built-image.txt')) -split ' '
       $release = "$($repo):$($localTag.Split(':')[-1])"
       docker image tag $id $release
       if ($LASTEXITCODE) { throw 'Tag failed' }
       docker image push $release
       if ($LASTEXITCODE) { throw 'Push failed' }

   Record the registry manifest digest printed by this push. Replace REPLACE_WITH_VERIFIED_BUILD_DIGEST_HEX in the review copy with its 64 lowercase hex digits. Retain the source manifest and local image ID alongside that digest. The first runtime test is the synthetic Kubernetes Job below. Publication and probe execution have separate approvals.

## Execution and evidence under separate approval

The object may persist if the Job times out after creation. Approve this object and its retention before execution. Confirm the intended worker placement and egress controls match the probe, the image is pullable, and the operator knows the SAS expiry. The Job needs direct DNS/TLS to the account Blob endpoint.

After approval, in the digest-pinned operator copy change only the standalone Job's suspend field to false. Create that copy once with `kubectl -n sheriff-sale create -f <approved-copy.yaml>`. A name collision must stop the attempt. Inspect any partial creation before retrying. Observe only this Job's status and probe output. Require explicit initial BlobNotFound, conditional creation and full verified readback, matching HEAD ETags across the fresh-process duplicate, the final PASS line and Job Complete. The SAS duplicate path verifies the existing bytes. Record the UUID, image digest, key, size, hash, request IDs, ETags, exit result and timestamp. A denial, ambiguous response, prior object or changing ETag fails the gate. Keep the Secret value and Pod environment out of evidence. Backfill requires separate approval.

## Retention and cleanup

Proposed retention for approval: keep the synthetic PDF and non-secret evidence through cutover and rollback sign-off. Record an owner and review date. If cutover is abandoned, review retention at that date. After capturing evidence, remove only the run-specific Kubernetes resources, including after failure:

    kubectl -n sheriff-sale delete job sheriff-blob-cutover-probe-b424bde7 --cascade=foreground --ignore-not-found
    kubectl -n sheriff-sale delete configmap sheriff-blob-probe-code-kh72ht662f-b424bde7 --ignore-not-found

Job cleanup removes its Pods. The blob remains. At retention review, an authorized storage operator may separately approve deletion of the exact key after verifying size, hash and ETag, using an ETag precondition and respecting storage retention/versioning. Keep the worker SAS read/create-only. After an ambiguous outcome, reconcile this same key first. Use a new UUID and render for a later new-create test. The PVC, both CronJobs and the dedicated Secret are outside this cleanup.
