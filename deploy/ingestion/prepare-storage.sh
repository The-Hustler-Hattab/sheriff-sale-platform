#!/usr/bin/env bash
# Initial installation only. Suspend scheduled writers before provisioning.
set -euo pipefail
kubectl config current-context
kubectl get namespace sheriff-sale
kubectl -n database get service postgres-prod-rw
kubectl -n sheriff-sale get secret vultr-regcred -o name
kubectl -n sheriff-sale get cronjobs,jobs,pvc
for name in sheriff-sale-ingestion sheriff-sale-auction-day sheriff-sale-ingestion-auction-day; do
  existing=$(kubectl -n sheriff-sale get cronjob "$name" --ignore-not-found -o name)
  if [[ -n "$existing" ]]; then kubectl -n sheriff-sale patch "$existing" --type=merge -p '{"spec":{"suspend":true}}'; fi
done
claim=$(kubectl -n sheriff-sale get pvc sheriff-sale-data --ignore-not-found -o name)
if [[ -z "$claim" ]]; then kubectl -n sheriff-sale create -f k8s/ingestion-storage.yaml; fi
kubectl -n sheriff-sale get pvc sheriff-sale-data -o wide
