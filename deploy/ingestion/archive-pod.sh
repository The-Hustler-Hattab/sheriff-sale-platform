#!/usr/bin/env bash
# Start a short-lived archive-maintenance pod from the deployed worker's exact image.
set -euo pipefail
mode=${1:-azure}
case "$mode" in azure|pvc-source|rollback) ;; *) exit 2 ;; esac
k=(kubectl -n sheriff-sale)
"${k[@]}" get cronjob sheriff-sale-ingestion -o json |
 jq --arg mode "$mode" '{apiVersion:"v1",kind:"Pod",metadata:{name:"sheriff-archive-maintenance"},
      spec:(.spec.jobTemplate.spec.template.spec |
        .containers[0].command=["sleep","3600"] | .containers[0].args=[] |
        (if $mode=="azure" then . else
          .volumes += [{name:"legacy",persistentVolumeClaim:{claimName:"sheriff-sale-data",readOnly:($mode=="pvc-source")}}] |
          .containers[0].volumeMounts += [{name:"legacy",mountPath:"/legacy",readOnly:($mode=="pvc-source")}] end) |
        .activeDeadlineSeconds=3600)}' |
 "${k[@]}" create -f -
"${k[@]}" wait --for=condition=Ready pod/sheriff-archive-maintenance --timeout=180s
"${k[@]}" exec sheriff-archive-maintenance -- df -h /data
