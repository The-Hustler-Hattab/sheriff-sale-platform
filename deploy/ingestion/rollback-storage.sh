#!/usr/bin/env bash
# After separate rollback authorization, retain the schema-compatible image and all Azure evidence.
set -euo pipefail
bash deploy/ingestion/prepare-storage.sh
k=(kubectl -n sheriff-sale)
cli=/app/.venv/bin/sheriff-pipeline
pod=sheriff-archive-maintenance
bash deploy/ingestion/archive-pod.sh rollback
# A separate directory preserves every pre-cutover file, including damaged evidence.
rollback_dir=/legacy/rollback-$(date -u +%Y%m%dT%H%M%SZ)
"${k[@]}" exec "$pod" -- mkdir "$rollback_dir"
# A first pass can have missing originals that only exist in Blob.
"${k[@]}" exec "$pod" -- env SHERIFF_PDF_ARCHIVE=local "$cli" --data-dir "$rollback_dir" sync restore-archives --from-dir /legacy || echo 'Inspect first-pass gaps before auditing the combined sources'
"${k[@]}" exec "$pod" -- env SHERIFF_PDF_ARCHIVE=local "$cli" --data-dir "$rollback_dir" sync restore-archives --from-blob
"${k[@]}" exec "$pod" -- env SHERIFF_PDF_ARCHIVE=local "$cli" --data-dir "$rollback_dir" sync audit-archives
"${k[@]}" delete pod "$pod" --wait=true
# Suspend and change both templates before any approved run. Keep the ConfigMap for report recovery.
for job in sheriff-sale-ingestion sheriff-sale-auction-day; do
  patch=$(jq -nc --arg dir "/data/${rollback_dir##*/}" '[
    {op:"replace",path:"/spec/suspend",value:true},
    {op:"test",path:"/spec/jobTemplate/spec/template/spec/volumes/0/name",value:"data"},
    {op:"replace",path:"/spec/jobTemplate/spec/template/spec/volumes/0",value:{name:"data",persistentVolumeClaim:{claimName:"sheriff-sale-data"}}},
    {op:"add",path:"/spec/jobTemplate/spec/template/spec/containers/0/env/-",value:{name:"SHERIFF_DATA_DIR",value:$dir}},
    {op:"add",path:"/spec/jobTemplate/spec/template/spec/containers/0/env/-",value:{name:"SHERIFF_PDF_ARCHIVE",value:"local"}}]')
  "${k[@]}" patch cronjob "$job" --type=json -p "$patch"
done
