"""Transactional ingestion of locally verified geographic market summaries."""

import csv
import json
from itertools import batched
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.engine import Connection

from sheriff_pipeline.assessments.csv_layout import file_hash
from sheriff_pipeline.postgres import application_relation

FIELDS = (
    "geography",
    "area_id",
    "area_name",
    "sale_year",
    "sale_quarter",
    "transactions",
    "properties_sold",
    "median_price",
    "average_price",
    "lower_quartile",
    "upper_quartile",
    "area_sample",
    "median_area",
    "median_ppsf",
)


def store(db: Connection, events: Path, points: Path, statistics: Path) -> int:
    """Insert one complete immutable run, sharing its transaction with the caller."""
    runs = application_relation(db, "market_statistic_runs")
    stats = application_relation(db, "market_quarterly_statistics")
    params = {
        "events": file_hash(events),
        "points": file_hash(points),
        "stats": file_hash(statistics),
        "method": "countywide-residential-v1/centroid-2025-03/quarterly-v1",
    }
    run = db.execute(
        text(f"""INSERT INTO {runs} (event_hash,centroid_hash,statistics_hash,method)
        VALUES (:events,:points,:stats,:method) ON CONFLICT DO NOTHING RETURNING id"""),
        params,
    ).scalar_one_or_none()
    if run is None:
        return int(
            db.execute(
                text(f"""SELECT id FROM {runs} WHERE event_hash=:events
            AND centroid_hash=:points AND statistics_hash=:stats AND method=:method"""),
                params,
            ).scalar_one()
        )
    insert = text(
        f"INSERT INTO {stats} SELECT * FROM jsonb_populate_recordset(NULL::{stats},CAST(:batch AS jsonb))"
    )
    with statistics.open(encoding="utf-8", newline="") as stream:
        reader = csv.DictReader(stream)
        if tuple(reader.fieldnames or ()) != FIELDS:
            raise ValueError("Unexpected statistics columns")
        for batch in batched(reader, 2000):
            db.execute(
                insert,
                {
                    "batch": json.dumps(
                        [
                            {**{k: v or None for k, v in row.items()}, "run_id": run}
                            for row in batch
                        ]
                    )
                },
            )
    return int(run)
