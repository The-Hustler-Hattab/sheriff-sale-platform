"""Publish exact archived area identifiers for parcel IDs appearing in listings."""

import csv
import json
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.engine import Connection

from sheriff_pipeline.assessments.csv_layout import file_hash
from sheriff_pipeline.neighborhood import MatchManifest


def publish(db: Connection, matches: Path) -> int:
    """Refresh only the public listing subset within the caller's transaction."""
    digest = file_hash(matches)
    manifest = MatchManifest.model_validate_json(
        matches.with_suffix(".json").read_bytes()
    )
    if manifest.output != digest:
        raise ValueError("Spatial match archive checksum mismatch")
    db.execute(
        text("LOCK TABLE sheriff_sale_public.market_parcel_areas IN EXCLUSIVE MODE")
    )
    wanted = set(
        db.execute(
            text(
                "SELECT DISTINCT county_parid FROM sheriff_sale_public.legal_listings WHERE county_parid IS NOT NULL"
            )
        ).scalars()
    )
    values: dict[str, tuple[str | None, ...]] = {}
    conflicts: set[str] = set()
    with matches.open(newline="", encoding="utf-8") as stream:
        for row in csv.DictReader(stream):
            pin = row["parcel_id"]
            if pin not in wanted:
                continue
            codes = tuple(
                row[k] if row["county"] == "42003" and row[k].isdigit() else None
                for k in ("municipality", "neighborhood", "tract", "zcta")
            )
            if pin in values and values[pin] != codes:
                conflicts.add(pin)
            values[pin] = codes
    if wanted and not values:
        raise ValueError("No public parcels matched the archive")

    records = [
        dict(
            zip(
                ("pin", "muni", "hood", "tract", "zcta", "digest"),
                (pin, *codes, digest),
                strict=True,
            )
        )
        for pin, codes in values.items()
        if pin not in conflicts
    ]
    db.execute(
        text("""CREATE TEMPORARY TABLE staged_market_parcels
        (LIKE sheriff_sale_public.market_parcel_areas INCLUDING CONSTRAINTS) ON COMMIT DROP""")
    )
    if records:
        db.execute(
            text("""INSERT INTO staged_market_parcels SELECT pin,muni,hood,tract,zcta,digest
            FROM jsonb_to_recordset(CAST(:records AS jsonb))
            AS p(pin text,muni text,hood text,tract text,zcta text,digest text)"""),
            {"records": json.dumps(records)},
        )
    db.execute(
        text("""INSERT INTO sheriff_sale_public.market_parcel_areas AS a SELECT * FROM staged_market_parcels
        ON CONFLICT(county_parid) DO UPDATE SET municipality=excluded.municipality,neighborhood=excluded.neighborhood,
        tract=excluded.tract,zcta=excluded.zcta,match_archive_sha256=excluded.match_archive_sha256
        WHERE (a.municipality,a.neighborhood,a.tract,a.zcta,a.match_archive_sha256)
        IS DISTINCT FROM (excluded.municipality,excluded.neighborhood,excluded.tract,excluded.zcta,excluded.match_archive_sha256)""")
    )
    db.execute(
        text("""DELETE FROM sheriff_sale_public.market_parcel_areas a
        WHERE NOT EXISTS(SELECT FROM staged_market_parcels s WHERE s.county_parid=a.county_parid)""")
    )
    return len(records)
