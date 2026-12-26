#!/usr/bin/env bash
# Explicit activation requires a successful operator run of the deployed image.
set -euo pipefail
k=(kubectl -n sheriff-sale)
image=$("${k[@]}" get cronjob sheriff-sale-ingestion -o jsonpath='{.spec.jobTemplate.spec.template.spec.containers[0].image}')
auction=$("${k[@]}" get cronjob sheriff-sale-auction-day -o jsonpath='{.spec.jobTemplate.spec.template.spec.containers[0].image}')
[[ $image == "$auction" && $image =~ @sha256:[0-9a-f]{64}$ ]]
"${k[@]}" get cronjob sheriff-sale-ingestion -o json | jq -e --arg i "$image" '.metadata.annotations["sheriff-sale/archive-audited-image"]==$i' >/dev/null
"${k[@]}" get configmap sheriff-sale-ingestion -o json | jq -e '.data.SHERIFF_PDF_ARCHIVE=="azure"' >/dev/null
for name in sheriff-sale-ingestion sheriff-sale-auction-day; do
  "${k[@]}" get cronjob "$name" -o json | jq -e '
    all(.spec.jobTemplate.spec.template.spec.volumes[]; has("persistentVolumeClaim")|not)' >/dev/null
done
job=$("${k[@]}" get jobs -l sheriff-sale/manual-mode=run -o json |
  jq -er --arg image "$image" '[.items[]|select(.spec.template.spec.containers[0].image==$image)]|
    sort_by(.metadata.creationTimestamp)|last|
    select(any(.status.conditions[]?;.type=="Complete" and .status=="True"))|.metadata.name')
pod=$("${k[@]}" get pods -l "job-name=$job" --field-selector=status.phase=Succeeded -o json |
  jq -er '.items|sort_by(.metadata.creationTimestamp)|last.metadata.name')
"${k[@]}" logs "$pod" --tail=1 | jq -e '
  select(.report_upload_status=="delivered" and .status=="success" and .dry_run==false and (.publication_status=="published" or .publication_status=="up_to_date"))|
  {execution_id,publication_status}'
bash deploy/ingestion/verify-site.sh
for name in sheriff-sale-ingestion sheriff-sale-auction-day; do
  "${k[@]}" patch cronjob "$name" --type=merge -p '{"spec":{"suspend":false}}'
done
"${k[@]}" get cronjobs -l app.kubernetes.io/name=sheriff-sale-ingestion
