#!/usr/bin/env bash
# Start a short-lived archive-maintenance pod from the deployed worker's exact image.
set -euo pipefail
k=(kubectl -n sheriff-sale)
"${k[@]}" get cronjob sheriff-sale-ingestion -o json |
 jq '{apiVersion:"v1",kind:"Pod",metadata:{name:"sheriff-archive-maintenance"},
      spec:(.spec.jobTemplate.spec.template.spec |
        .containers[0].command=["sleep","3600"] | .containers[0].args=[] |
        .activeDeadlineSeconds=3600)}' |
 "${k[@]}" create -f -
"${k[@]}" wait --for=condition=Ready pod/sheriff-archive-maintenance --timeout=180s
"${k[@]}" exec sheriff-archive-maintenance -- df -h /data
