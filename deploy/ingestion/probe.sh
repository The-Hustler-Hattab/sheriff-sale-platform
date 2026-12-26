#!/usr/bin/env bash
# Explicit one-object production write probe. Never called by deploy or activation.
set -euo pipefail
k=(kubectl -n sheriff-sale)
image=$("${k[@]}" get cronjob sheriff-sale-ingestion -o jsonpath='{.spec.jobTemplate.spec.template.spec.containers[0].image}')
[[ $image =~ @sha256:[0-9a-f]{64}$ ]]
id=$(cat /proc/sys/kernel/random/uuid)
# Describe with the same synthetic generator. The host needs the installed project.
digest=$(uv run --locked python docs/blob-probe/probe.py "$id" | jq -er .sha256)
kubectl kustomize docs/blob-probe-sas |
  sed -e "s|REPLACE_WITH_WORKER_IMAGE_AT_SHA256_DIGEST|$image|g" \
      -e "s/REPLACE_WITH_APPROVED_RUN_UUID/$id/g" \
      -e "s/REPLACE_WITH_DESCRIBED_SHA256/$digest/g" \
      -e "s/name: sheriff-blob-cutover-probe$/name: sheriff-blob-cutover-probe-${id:0:8}/" |
  "${k[@]}" apply -f -
job="sheriff-blob-cutover-probe-${id:0:8}"
"${k[@]}" wait --for=condition=complete "job/$job" --timeout=310s || { "${k[@]}" logs "job/$job"; exit 1; }
"${k[@]}" logs "job/$job"
