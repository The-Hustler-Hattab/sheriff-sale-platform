"""Atomically publish a checked annual evidence file to the configured application database."""

import csv
import json
from datetime import UTC, date, datetime
from hashlib import sha256
from itertools import batched
from pathlib import Path

from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.engine import Connection

from sheriff_pipeline.assessments.csv_layout import file_hash
from sheriff_pipeline.neighborhood_publication import publish
from sheriff_pipeline.postgres import application_relation


class Source(BaseModel):
    """Published canonical transaction release used by the refresh."""

    content_hash: str
    coverage_end: date


class Manifest(BaseModel):
    """Inputs and reporting watermark for a completed calculation."""

    version: str
    digest: str
    end: date
    source: Source
    inventory: str
    matches: str


def commit_release(
    db: Connection, run: Path, matches: Path, *, verify_sources: bool = True
) -> int:
    """Serialize publication, verify source freshness, and refresh the public snapshot at commit."""
    manifest_bytes = (run / "manifest.json").read_bytes()
    manifest = Manifest.model_validate_json(manifest_bytes)
    annual = run / "annual.csv"
    if file_hash(annual) != manifest.digest or file_hash(matches) != manifest.matches:
        raise ValueError("Release or match archive hash mismatch")
    db.execute(text("SELECT pg_advisory_xact_lock(615699329,9209)"))
    if verify_sources:
        tx = application_relation(db, "transaction_sources")
        assessment = application_relation(db, "assessment_source_documents")
        if db.execute(
            text(f"SELECT content_hash FROM {tx} WHERE published_at IS NOT NULL")
        ).scalars().all() != [manifest.source.content_hash]:
            raise ValueError(
                "Transaction snapshot differs from the published source; refresh upstream evidence"
            )
        if (
            db.scalar(text(f"SELECT content_hash FROM {assessment} WHERE is_current"))
            != manifest.inventory
        ):
            raise ValueError("Assessment archive differs from current inventory")
        if (datetime.now(UTC).date() - manifest.source.coverage_end).days > 65:
            raise ValueError(
                "Transaction coverage is over 65 days old; previous public snapshot retained"
            )
    runs = application_relation(db, "rolling_market_runs")
    metrics = application_relation(db, "rolling_market_metrics")
    canonical = json.dumps(
        json.loads(manifest_bytes), sort_keys=True, separators=(",", ":")
    )
    digest = sha256(canonical.encode()).hexdigest()
    if db.scalar(
        text(f"SELECT EXISTS(SELECT FROM {runs} WHERE cutoff>:cutoff)"),
        {"cutoff": manifest.end},
    ):
        raise ValueError("Newer market evidence is already published")
    run_id = db.scalar(
        text(f"""INSERT INTO {runs}(digest,cutoff,method,manifest)
      SELECT :digest,:end,'turnover-percentile-v2.1',CAST(:manifest AS jsonb)
      WHERE NOT EXISTS (SELECT FROM {runs} WHERE manifest=CAST(:manifest AS jsonb))
      ON CONFLICT DO NOTHING RETURNING id"""),
        {"digest": digest, "end": manifest.end, "manifest": manifest_bytes.decode()},
    )
    if run_id is not None:
        count = 0
        with annual.open(newline="", encoding="utf-8") as stream:
            for batch in batched(csv.DictReader(stream), 2000):
                db.execute(
                    text(f"""INSERT INTO {metrics} SELECT :run,(r->>'cutoff')::date,(r->>'months')::int,
                    r->>'level',r->>'code',r FROM jsonb_array_elements(CAST(:rows AS jsonb)) r"""),
                    {
                        "run": run_id,
                        "rows": json.dumps(
                            [{k: v or None for k, v in row.items()} for row in batch],
                            allow_nan=False,
                        ),
                    },
                )
                count += len(batch)
        if not count or not db.scalar(
            text(
                f"SELECT EXISTS(SELECT FROM {metrics} WHERE run_id=:id AND cutoff=:end AND level='county' AND months=12 AND (evidence->>'transactions')::int>0)"
            ),
            {"id": run_id, "end": manifest.end},
        ):
            raise ValueError("County evidence missing from new release")
    else:
        run_id = db.scalar(
            text(
                f"SELECT id FROM {runs} WHERE manifest=CAST(:source AS jsonb) ORDER BY id DESC LIMIT 1"
            ),
            {"source": canonical},
        )
    publish(db, matches)
    db.exec_driver_sql(
        "REFRESH MATERIALIZED VIEW sheriff_sale_public.rolling_market_current"
    )
    db.exec_driver_sql(
        "REFRESH MATERIALIZED VIEW sheriff_sale_public.dashboard_market_current"
    )
    return int(run_id)
