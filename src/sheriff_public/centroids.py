"""Offline exact-PARID import of the WPRDC March 2025 parcel centroid release."""

import argparse
import csv
import os
from datetime import date
from pathlib import Path

from pydantic import BaseModel, Field
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Connection

SOURCE = "https://data.wprdc.org/dataset/2536e5e2-253b-4c58-969d-687828bb94c6/resource/3fab7152-3f11-4788-8372-4c33f86ea813"
VINTAGE = date(2025, 3, 1)


class Centroid(BaseModel):
    """County parcel label point within the county's bounding rectangle."""

    longitude: float = Field(ge=-80.5, le=-79.5)
    latitude: float = Field(ge=40.1, le=40.8)


def import_centroids(db: Connection, path: Path) -> int:
    """Atomically replace this release's subset, suppressing conflicting PINs."""
    wanted = set(
        db.execute(
            text(
                "SELECT DISTINCT county_parid FROM sheriff_sale_public.occurrences WHERE county_parid IS NOT NULL"
            )
        ).scalars()
    )
    points: dict[str, Centroid] = {}
    ambiguous: set[str] = set()
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if not {"PIN", "LAT", "LONG"}.issubset(reader.fieldnames or []):
            raise ValueError("Expected WPRDC PIN, LAT and LONG fields")
        for row in reader:
            pin = row["PIN"].strip()
            if pin not in wanted:
                continue
            point = Centroid.model_validate(
                {"longitude": row["LONG"], "latitude": row["LAT"]}
            )
            if pin in points and points[pin] != point:
                ambiguous.add(pin)
            points[pin] = point
    if wanted and not points:
        raise ValueError("No release PINs matched the publication")
    db.execute(
        text(
            "DELETE FROM sheriff_sale_public.coordinates WHERE coordinate_source=:source"
        ),
        {"source": SOURCE},
    )
    values = [
        {
            "pin": pin,
            "lon": p.longitude,
            "lat": p.latitude,
            "source": SOURCE,
            "vintage": VINTAGE,
        }
        for pin, p in points.items()
        if pin not in ambiguous
    ]
    if values:
        db.execute(
            text("""INSERT INTO sheriff_sale_public.coordinates VALUES
          (:pin,:lon,:lat,:source,:vintage,'Parcel centroid') ON CONFLICT(county_parid) DO NOTHING"""),
            values,
        )
    return len(values)


def main() -> None:
    """Import a locally archived March 2025 CSV using the publisher credential."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", type=Path)
    path = parser.parse_args().csv
    engine = create_engine(os.environ["PUBLIC_PUBLISHER_URL"])
    try:
        with engine.begin() as db:
            print(f"Matched {import_centroids(db, path)} unambiguous parcel centroids")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
