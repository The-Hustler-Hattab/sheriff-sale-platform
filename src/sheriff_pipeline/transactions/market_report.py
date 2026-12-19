"""Reproducible local DuckDB audit of immutable, read-only PostgreSQL evidence."""

import json
import logging
import shutil
import time
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import duckdb
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError

from sheriff_pipeline.assessments.analysis import rows
from sheriff_pipeline.assessments.csv_layout import file_hash
from sheriff_pipeline.postgres import application_relation, database_error
from sheriff_pipeline.transactions.market_rules import (
    RULE_IMPLEMENTATION_SHA256,
    RULE_VERSION,
    MarketEvent,
    classify,
)
from sheriff_pipeline.transactions.market_snapshot import export_snapshot, write_json
from sheriff_pipeline.transactions.snapshot import enforce_read_only

POLICY = (
    "Preview only; production schema and classifications are unchanged. Exact county-published "
    "code/description pairs provide source-reported evidence, not independent deed verification. "
    "The complete validation and instrument code dictionaries remain unavailable. Unknown pairs "
    "and contradictions require review. ELIGIBLE requires coherent complete identity, an active "
    "confirmed parcel link, one parcel, positive nonnominal attributable consideration, usable "
    "dates, code 0 / VALID SALE and DE/DEED, SW/SPECIAL WARRANTY, GW/GENERAL WARRANTY or WD/WARRANTY DEED. "
    "Exact sheriff, love-and-affection and corrective labels support exclusion; contradictory "
    "labels require review. Provisional coherent identity is accepted, not represented as confirmed. "
    "Bundles have no parcel price. Consideration is summed once per nonconflicting canonical event. "
    "Repeat sales retain their canonical IDs. Sheriff-listed means any stored approved LISTINGS "
    "link for a resolved property; it is not a sheriff transfer or a pre-listing cutoff cohort. "
    "Feature readiness is separate: latest assessment at or before sale must be residential, "
    "have positive area and remain effective. Later assessments are proxy evidence only; Phase 3.1B is deferred."
)


class SnapshotMetadata(BaseModel):
    """Snapshot identity retained across offline rule previews."""

    id: str
    at: datetime
    read_only: str
    events: int


class ReplayManifest(BaseModel):
    """Only completed hash-verified reports can be replayed offline."""

    snapshot: SnapshotMetadata
    evidence_sha256: dict[str, str]


def replay(source: Path, root: Path) -> Path:
    """Reclassify verified frozen facts without connecting to any database."""
    started = time.perf_counter()
    manifest = ReplayManifest.model_validate_json(
        (source / "summary.json").read_bytes()
    )
    original = source / "private"
    for name in ("events.jsonl", "sources.csv", "listed.csv", "features.csv"):
        if file_hash(original / name) != manifest.evidence_sha256.get(name):
            raise ValueError("Frozen evidence hash mismatch; replay aborted.")
    folder = (
        root
        / "reports/transactions/market-validation"
        / (datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid4().hex[:8])
    )
    private = folder / "private"
    private.mkdir(parents=True)
    for name in ("sources.csv", "listed.csv", "features.csv"):
        shutil.copyfile(original / name, private / name)
    with (
        (original / "events.jsonl").open(encoding="utf-8") as input_stream,
        (private / "events.jsonl").open("w", encoding="utf-8") as output,
    ):
        count = 0
        for line in input_stream:
            event = MarketEvent.model_validate_json(line)
            output.write(
                classify(event, manifest.snapshot.at.date()).model_dump_json() + "\n"
            )
            count += 1
    if count != manifest.snapshot.events:
        raise ValueError("Frozen snapshot count mismatch.")
    snapshot = manifest.snapshot.model_dump(mode="json")
    write_json(private / "snapshot.json", snapshot)
    result = summarize(folder)
    result["replayed_from_summary_sha256"] = file_hash(source / "summary.json")
    return finish(folder, result, snapshot, started)


def summarize(folder: Path) -> dict[str, object]:
    """Reduce each output at event grain; parcel counts are distinct within each cell."""
    private = folder / "private"
    # Disk-backed storage bounds working data; one worker avoids Windows teardown
    # failures observed with this large nested evidence projection in DuckDB 1.5.6.
    with (
        TemporaryDirectory(prefix=".analytics-", dir=folder) as workspace,
        duckdb.connect(str(Path(workspace) / "audit.duckdb")) as c,
    ):
        c.execute("SET memory_limit='512MB'")
        c.execute("SET threads=1")
        c.execute("SET preserve_insertion_order=false")
        c.execute(
            "CREATE TABLE facts AS SELECT * FROM read_json_auto(?,sample_size=-1)",
            [str(private / "events.jsonl")],
        )
        for name in ("features", "listed"):
            c.execute(
                f"CREATE TABLE {name} AS SELECT * FROM read_csv(?,header=true,all_varchar=true)",
                [str(private / f"{name}.csv")],
            )
        if c.execute("SELECT count(*)<>count(distinct id) FROM facts").fetchone() == (
            True,
        ):
            raise ValueError("Duplicate canonical event in snapshot; audit aborted.")
        c.execute("""CREATE TABLE feature_evidence AS WITH candidates AS (
          SELECT e.id,f.*,max(f.observed::date) OVER(PARTITION BY e.id) latest
          FROM facts e JOIN features f ON e.property_ids[1]=f.property_id::bigint
          AND f.observed::date<=e.sold::date WHERE len(e.property_ids)=1
        ) SELECT id,count(*)=1 AND bool_and(class_code='R' AND area::int>0
          AND (observed_until IS NULL OR observed_until::date>e.sold::date)) dated_ready,
          count(*)=1 AND bool_and(source_modified_at::timestamptz<e.sold::date::timestamptz) public_before_sale
          FROM candidates f JOIN facts e USING(id) WHERE observed::date=latest GROUP BY id""")
        c.execute("""CREATE TABLE events AS SELECT e.*,coalesce(f.dated_ready,false) dated_ready,
          coalesce(f.public_before_sale,false) public_before_sale,
          EXISTS(SELECT 1 FROM features a WHERE len(e.property_ids)=1 AND e.property_ids[1]=a.property_id::bigint
            AND a.observed::date>e.sold::date AND a.class_code='R' AND a.area::int>0) later_proxy,
          EXISTS(SELECT 1 FROM listed l WHERE list_contains(e.property_ids,l.property_id::bigint)) sheriff_listed
          FROM facts e LEFT JOIN feature_evidence f USING(id)""")
        for name in ("facts", "features", "listed", "feature_evidence"):
            c.execute(f"DROP TABLE {name}")
        c.execute(
            "CREATE VIEW scoped AS SELECT *,unnest(CASE WHEN sheriff_listed THEN ['county','documented sheriff-listed'] ELSE ['county'] END) AS scope FROM events"
        )
        tables = {
            "identity": "SELECT before,resolution,count(*) events FROM events GROUP BY ALL ORDER BY ALL",
            "eligible_quality": """SELECT count(*) events,
              count(*) filter(where unresolved_links>0) unresolved_parcel_events,
              count(*) filter(where len(parcel_ids)>1) multi_parcel_events,
              count(*) filter(where missing_consideration) missing_reported_consideration,
              count(*) filter(where amount IS NULL) missing_or_withheld_canonical_consideration,
              count(*) filter(where consideration_conflict) conflicting_consideration,
              count(*) filter(where malformed_dates) malformed_dates,
              count(*) filter(where list_contains(flags,'unusable dates')) unusable_dates,
              count(*) filter(where list_contains(flags,'code or instrument discrepancy')) code_instrument_discrepancies,
              count(*) filter(where list_contains(flags,'undocumented code or instrument')) undocumented_codes_instruments
              FROM events WHERE before='ELIGIBLE'""",
            "overlap": """SELECT before,count(*) events,count(*) filter(where conflicting) conflicting,
              count(*) filter(where uncertain) uncertain,count(*) filter(where conflicting AND uncertain) intersection,
              count(*) filter(where conflicting OR uncertain) distinct_union FROM events GROUP BY ALL ORDER BY ALL""",
            "transitions": """SELECT scope,before,after,count(*) events,
              len(list_distinct(flatten(list(parcel_ids)))) distinct_parcels,
              len(list_distinct(flatten(list(property_ids)))) resolved_properties
              FROM scoped GROUP BY ALL ORDER BY ALL""",
            "cohorts": """SELECT scope,after,count(*) events,
              len(list_distinct(flatten(list(parcel_ids)))) distinct_parcels,
              len(list_distinct(flatten(list(property_ids)))) resolved_properties,
              sum(deed_amount::decimal(18,2)) deed_consideration_once,
              count(parcel_amount) individual_parcel_prices,
              sum(parcel_amount::decimal(18,2)) individual_parcel_consideration
              FROM scoped GROUP BY ALL ORDER BY ALL""",
            "reasons": "SELECT scope,after,reason,count(*) events FROM scoped GROUP BY ALL ORDER BY ALL",
            "flags": "SELECT scope,before,after,flag,count(*) events FROM (SELECT scope,before,after,unnest(flags) AS flag FROM scoped) GROUP BY ALL ORDER BY ALL",
            "features": "SELECT scope,after,dated_ready,public_before_sale,later_proxy,count(*) events,len(list_distinct(flatten(list(parcel_ids)))) distinct_parcels FROM scoped GROUP BY ALL ORDER BY ALL",
            "codes": "SELECT original_pair,before,after,count(*) events FROM (SELECT unnest(pairs) AS original_pair,before,after FROM events) GROUP BY ALL ORDER BY ALL",
            "source_rules": "SELECT source_id,source_hash,old_rule,count(*) events FROM events GROUP BY ALL ORDER BY ALL",
            "resolution_reconstruction": """SELECT resolution,CASE WHEN uncertain THEN 'UNRESOLVED' WHEN conflicting THEN 'CONFLICTING' ELSE 'PROVISIONAL' END reconstructed,count(*) events FROM events GROUP BY ALL ORDER BY ALL""",
        }
        output: dict[str, object] = {}
        for name, query in tables.items():
            logging.getLogger(__name__).info("Aggregating market report: %s", name)
            output[name] = rows(c, query)
            write_json(folder / f"{name}.json", output[name])
        samples = rows(
            c,
            """WITH categories AS (
          SELECT id,source_hash,unnest(CASE WHEN len(flags)=0 THEN ['apparently clean'] ELSE flags END) category FROM events
          WHERE before='ELIGIBLE' OR len(flags)=0
        ), selected AS (SELECT id,category FROM categories QUALIFY row_number() OVER(PARTITION BY category ORDER BY sha256(source_hash||':'||id::varchar||':phase34-sample-v1'))<=5)
        SELECT e.*,s.category FROM events e JOIN selected s USING(id) ORDER BY category,id""",
        )
        write_json(private / "samples.json", samples)
        logging.getLogger(__name__).info("Reconciling market totals")
        output["totals"] = rows(
            c,
            """SELECT count(*) events,count(distinct id) canonical_ids,
          count(*) filter(where before='ELIGIBLE') before_eligible,
          count(*) filter(where after='ELIGIBLE') eligible,count(*) filter(where after='EXCLUDED') excluded,
          count(*) filter(where after='REVIEW') review,count(*) filter(where conflicting) conflicting,
          count(*) filter(where uncertain) uncertain FROM events""",
        )[0]
        logging.getLogger(__name__).info("Closing local market analytics")
        return output


def audit(engine: Engine, root: Path) -> Path:
    """Publish a completed local report only after snapshot and grain reconciliation."""
    started = time.perf_counter()
    folder = (
        root
        / "reports/transactions/market-validation"
        / (datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid4().hex[:8])
    )
    private = folder / "private"
    private.mkdir(parents=True)
    try:
        with engine.connect() as c, c.begin():
            enforce_read_only(c)
            clock = c.execute(
                text(
                    "SELECT pg_current_snapshot()::text,current_timestamp,current_setting('transaction_read_only')"
                )
            ).one()
            expected = c.scalar(
                text(
                    f"SELECT count(*) FROM {application_relation(c, 'property_transactions')}"
                )
            )
            total = export_snapshot(c, private, clock[1])
            if total != expected or total == 0:
                raise ValueError(
                    "Snapshot event count differs from canonical inventory or is empty."
                )
            snapshot = {
                "id": str(clock[0]),
                "at": clock[1].isoformat(),
                "read_only": str(clock[2]),
                "events": total,
            }
            write_json(private / "snapshot.json", snapshot)
    except SQLAlchemyError as exc:
        raise database_error("Read-only market validation failed", exc) from None
    result = summarize(folder)
    return finish(folder, result, snapshot, started)


def finish(
    folder: Path, result: dict[str, object], snapshot: dict[str, object], started: float
) -> Path:
    """Attach provenance and publish the final completion marker last."""
    private = folder / "private"
    evidence_path = Path(__file__).with_name("market_evidence.json")
    official_evidence: object = json.loads(evidence_path.read_bytes())
    write_json(folder / "official_evidence.json", official_evidence)
    result.update(
        {
            "snapshot": snapshot,
            "rule_version": RULE_VERSION,
            "policy": POLICY,
            "official_evidence_sha256": file_hash(evidence_path),
            "rule_implementation_sha256": RULE_IMPLEMENTATION_SHA256,
            "sampling": "Five per eligible exception and apparently clean category, ordered by SHA256(source_hash:event_id:phase34-sample-v1). Not a statistical guarantee.",
            "counter_definitions": "conflicting: multiple source-local signatures per book/page; uncertain: missing/zero reference, date, consideration or instrument. Independent booleans. Stored UNRESOLVED takes precedence. Cross-release reconciliation may add conflicts not reconstructible from one release; see resolution_reconstruction. Classification history is retained; old_rule is the latest classification for the event's current source.",
            "elapsed_seconds": round(time.perf_counter() - started, 3),
            "evidence_sha256": {
                p.name: file_hash(p) for p in sorted(private.iterdir()) if p.is_file()
            },
            "dictionary_status": "Full code crosswalk unavailable; exact official published descriptions used as source evidence. No dictionary_verified database values changed.",
            "official_documentation": [
                "https://data.wprdc.org/dataset/real-estate-sales",
                "https://data.wprdc.org/dataset/real-estate-sales/resource/5bbe6c55-bce6-4edb-9d04-68edeb6bf7b1",
                "https://www.alleghenycounty.us/Services/Property-Assessments-and-Real-Estate/Recording-Documents/Deeds/Filing-a-Corrective-Deed",
            ],
        }
    )
    write_json(folder / "summary.json", result)
    return folder / "summary.json"
