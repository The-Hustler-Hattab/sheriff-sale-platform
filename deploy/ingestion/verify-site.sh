#!/usr/bin/env bash
# Exercise the same public origin and export entry point as the browser.
set -euo pipefail
site=https://allegheny-sheriff-sales.mtattab.com
api="$site/api/v1"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
curl -fsS --max-time 30 "$site/sheriff-sales" >/dev/null
for path in health auctions; do curl -fsS --max-time 30 "$api/$path" | jq -e 'type=="object" or type=="array"' >/dev/null; done
curl -fsS --max-time 30 "$api/map/properties" -o "$tmp/map.json"
jq -e '.items|type=="array"' "$tmp/map.json" >/dev/null
property_id=$(jq -r '[.items[]|.property_id|numbers]|first // empty' "$tmp/map.json")
if [[ -n $property_id ]]; then
  curl -fsSL --max-time 30 "$site/property/verified-$property_id" >/dev/null
  curl -fsS --max-time 30 "$api/properties/$property_id" | jq -e --argjson id "$property_id" '.property_id==$id' >/dev/null
fi
id=$(curl -fsS --max-time 30 "$api/listings?limit=1" | jq -er '.items[0].listing_id|numbers')
curl -fsSL --max-time 30 "$site/listing/$id" >/dev/null
curl -fsS --max-time 30 "$api/listings/$id" | jq -e --argjson id "$id" '.listing_id==$id' >/dev/null
for fmt in csv xlsx; do
  curl -fsS --max-time 60 -H 'Content-Type: application/json' -X POST "$api/listings/export" \
    -d "$(jq -nc --arg f "$fmt" --argjson id "$id" '{format:$f,scope:"selected",selected:[$id]}')" -o "$tmp/data.$fmt"
done
python3 - "$tmp" <<'PY'
import csv, sys, zipfile
from pathlib import Path
root=Path(sys.argv[1])
with (root/"data.csv").open(encoding="utf-8-sig",newline="") as f:
    assert len(list(csv.DictReader(f)))==1
with zipfile.ZipFile(root/"data.xlsx") as z:
    assert "xl/workbook.xml" in z.namelist() and not z.testzip()
PY
echo "Public site, API, calendar, map, detail, CSV and XLSX verified for listing $id"
