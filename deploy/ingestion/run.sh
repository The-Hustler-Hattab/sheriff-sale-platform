#!/usr/bin/env bash
set -euo pipefail
mode=${1:?Use dry-run or run}
case "$mode" in dry-run|run) ;; *) exit 2 ;; esac
k=(kubectl -n sheriff-sale)
# An operator records a full inventory reconciliation before manual or scheduled work.
"${k[@]}" get cronjob sheriff-sale-ingestion -o json | jq -e '
 (.metadata.annotations["sheriff-sale/archive-audited-image"] == .spec.jobTemplate.spec.template.spec.containers[0].image) and all(.spec.jobTemplate.spec.template.spec.volumes[]; has("persistentVolumeClaim")|not)' >/dev/null ||
 { echo "Reconcile the archive for this digest before running synchronization."; exit 1; }
job="sheriff-sync-$(date -u +%y%m%d%H%M%S)-$RANDOM"
"${k[@]}" create job --from=cronjob/sheriff-sale-ingestion "$job" --dry-run=client -o json |
  jq --arg mode "$mode" '.metadata.labels["sheriff-sale/manual-mode"]=$mode | if $mode=="dry-run" then .spec.template.spec.containers[0].args+=["--dry-run"] else . end' |
  "${k[@]}" create -f -
deadline=$((SECONDS+3500))
while (( SECONDS < deadline )); do
  status=$("${k[@]}" get job "$job" -o json)
  if jq -e '.status.conditions[]? | select(.status=="True" and (.type=="Complete" or .type=="Failed"))' <<< "$status" >/dev/null; then
    if ! jq -e '.status.conditions[]? | select(.type=="Complete" and .status=="True")' <<< "$status" >/dev/null; then
      "${k[@]}" get pods -l "job-name=$job" -o wide
      "${k[@]}" logs "job/$job" --tail=1 || true
      exit 1
    fi
    pod=$("${k[@]}" get pods -l "job-name=$job" --field-selector=status.phase=Succeeded -o json |
      jq -er '.items|sort_by(.metadata.creationTimestamp)|last.metadata.name')
    report=$("${k[@]}" logs "$pod" --tail=1)
    printf '%s\n' "$report"
    # A skipped concurrent manual run cannot verify an initial installation.
    jq -e --arg mode "$mode" '(.report_upload_status=="delivered") and (if $mode=="dry-run" then .status=="preview" else .status=="success" end)' <<< "$report" >/dev/null
    exit 0
  fi
  sleep 10
done
echo "Timed out waiting for $job" >&2
exit 1
