#!/usr/bin/env bash
# Use an interactive prompt and stdin to keep credentials out of arguments and output.
set -euo pipefail
k=(kubectl -n sheriff-sale)
existing=$("${k[@]}" get secret sheriff-sale-sync-postgres --ignore-not-found -o name)
if [[ -n $existing ]]; then
  echo "Worker secret already exists. Its key and target will be checked during deployment and preflight."
  exit 0
fi
python3 -c '
from getpass import getpass
from urllib.parse import quote
import sys
password=getpass("Database password for sheriff_sync: ")
if not password:
    raise SystemExit("A password is required")
sys.stdout.write("postgresql+psycopg2://sheriff_sync:"+quote(password,safe="")+"@postgres-prod-rw.database.svc.cluster.local:5432/llc?sslmode=require")
' | "${k[@]}" create secret generic sheriff-sale-sync-postgres --from-file=POSTGRES_URL=/dev/stdin
