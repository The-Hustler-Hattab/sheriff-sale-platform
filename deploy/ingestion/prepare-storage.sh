#!/usr/bin/env bash
# Initial installation only. Suspend scheduled writers before provisioning.
set -euo pipefail
kubectl config current-context
kubectl get namespace sheriff-sale
kubectl -n database get service postgres-prod-rw
kubectl -n sheriff-sale get secret vultr-regcred -o name
kubectl -n sheriff-sale get cronjobs,jobs
for name in sheriff-sale-ingestion sheriff-sale-auction-day sheriff-sale-ingestion-auction-day; do
  existing=$(kubectl -n sheriff-sale get cronjob "$name" --ignore-not-found -o name)
  if [[ -n "$existing" ]]; then kubectl -n sheriff-sale patch "$existing" --type=merge -p '{"spec":{"suspend":true}}'; fi
done
# Holding schedules does not terminate existing Jobs. Include unlabeled legacy Jobs.
kubectl -n sheriff-sale get jobs -o json | jq -e '
  [.items[] | select(any(.status.conditions[]?; .status=="True" and (.type=="Complete" or .type=="Failed"))|not)
   | select((.metadata.name|test("^sheriff-(sync-|sale-(ingestion|auction-day))")) or
            any(.spec.template.spec.volumes[]?; .persistentVolumeClaim.claimName=="sheriff-sale-data") or
            .spec.template.metadata.labels["app.kubernetes.io/name"]=="sheriff-sale-ingestion")] | length==0' ||
  { echo "Wait for active ingestion Jobs before cutover."; exit 1; }
