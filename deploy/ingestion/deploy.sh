#!/usr/bin/env bash
# Apply a digest-pinned worker while preserving each managed schedule's activation.
set -euo pipefail
ref=${1:?Pass the ingestion repository@sha256 digest}
mode=${2:-deploy}
ns=sheriff-sale
image=ewr.vultrcr.com/hattab484964/sheriff-sale-ingestion
digest=${ref##*@}
[[ $digest =~ ^sha256:[0-9a-f]{64}$ && $ref == "$image@$digest" ]]
case "$mode" in deploy|dry-run|run) ;; *) exit 2 ;; esac
k=(kubectl -n "$ns")
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
kubectl get namespace "$ns" -o name
"${k[@]}" get secret vultr-regcred -o json | jq -e '.type=="kubernetes.io/dockerconfigjson" and (.data[".dockerconfigjson"]|length>0)' >/dev/null
"${k[@]}" get secret sheriff-sale-sync-postgres -o json | jq -e '.data.POSTGRES_URL|length>0' >/dev/null
"${k[@]}" get pvc sheriff-sale-data -o json | jq -e '
  (.status.phase=="Bound" or .status.phase=="Pending") and
  (.spec.volumeMode // "Filesystem")=="Filesystem" and
  (.spec.accessModes|any(.=="ReadWriteOnce" or .=="ReadWriteMany"))' >/dev/null
sed "s|__INGESTION_IMAGE__|$ref|g" k8s/ingestion.yaml > "$tmp/base.yaml"
"${k[@]}" create --dry-run=client -f "$tmp/base.yaml" -o json | jq -s '{items: [ .[] | if (.kind // "" | endswith("List")) then .items[] else . end ]}' > "$tmp/base.json"
jq '.items[0]' "$tmp/base.json" > "$tmp/config.json"
names=(sheriff-sale-ingestion sheriff-sale-auction-day)
for name in "${names[@]}"; do
  existing=$("${k[@]}" get cronjob "$name" --ignore-not-found -o json)
  state=true
  version=""
  if [[ -n $existing ]]; then
    state=$(jq 'if .metadata.annotations["sheriff-sale/managed-sync"]=="phase1" then .spec.suspend else true end' <<< "$existing")
    version=$(jq -r '.metadata.resourceVersion' <<< "$existing")
  fi
  jq --arg n "$name" --argjson s "$state" --arg v "$version" '
    .items[]|select(.metadata.name==$n and .kind=="CronJob")|
    .metadata.annotations["sheriff-sale/managed-sync"]="phase1"|.spec.suspend=$s|
    if $v!="" then .metadata.resourceVersion=$v else . end' "$tmp/base.json" > "$tmp/$name.json"
done
files=(-f "$tmp/config.json" -f "$tmp/${names[0]}.json" -f "$tmp/${names[1]}.json")
"${k[@]}" apply --dry-run=server "${files[@]}"
legacy=$("${k[@]}" get cronjob sheriff-sale-ingestion-auction-day --ignore-not-found -o name)
if [[ -n $legacy ]]; then "${k[@]}" patch "$legacy" --type=merge -p '{"spec":{"suspend":true}}'; fi
"${k[@]}" apply "${files[@]}"
for name in "${names[@]}"; do
  actual=$("${k[@]}" get cronjob "$name" -o json)
  jq -e --arg ref "$ref" '.spec.jobTemplate.spec.template.spec.containers[0].image==$ref' <<< "$actual" >/dev/null
  python3 -c '
from datetime import datetime,timedelta,timezone
from zoneinfo import ZoneInfo
import json,sys
job=json.load(sys.stdin)
spec=job["spec"]
t=datetime.now(timezone.utc).replace(second=0,microsecond=0)
zone=ZoneInfo(spec["timeZone"])
hours={5,11,17,23} if spec["schedule"]=="0 5,11,17,23 * * *" else set(range(8,19))
while True:
    t+=timedelta(minutes=1)
    local=t.astimezone(zone)
    if local.minute==0 and local.hour in hours: break
print(job["metadata"]["name"],"suspended" if spec["suspend"] else "active","next slot",local.isoformat())
' <<< "$actual"
done
if [[ $mode != deploy ]]; then bash deploy/ingestion/run.sh "$mode"; fi
