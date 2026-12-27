#!/usr/bin/env bash
# Release the manual-run gate only after a complete audited inventory.
set -euo pipefail
k=(kubectl -n sheriff-sale)
pod=sheriff-archive-maintenance
image=$("${k[@]}" get pod "$pod" -o jsonpath='{.spec.containers[0].image}')
[[ $image =~ @sha256:[0-9a-f]{64}$ ]]
for name in sheriff-sale-ingestion sheriff-sale-auction-day; do
  "${k[@]}" get cronjob "$name" -o json | jq -e --arg i "$image" '.spec.suspend and .spec.jobTemplate.spec.template.spec.containers[0].image==$i' >/dev/null
done
"${k[@]}" exec "$pod" -- env SHERIFF_PDF_ARCHIVE=azure /app/.venv/bin/sheriff-pipeline sync audit-archives |
  jq -e 'select(.registered>0 and .verified==.registered and .missing_ids==[] and .corrupt_ids==[])'
"${k[@]}" annotate --overwrite cronjob/sheriff-sale-ingestion sheriff-sale/archive-audited-image="$image"
