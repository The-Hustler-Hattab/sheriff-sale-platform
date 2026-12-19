"""Atomic, bounded COPY ingestion with immutable source evidence and safe dry runs."""

import csv
import io
import logging
import tempfile
from itertools import batched
from pathlib import Path
from time import perf_counter

import psutil
from sqlalchemy import text
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import SQLAlchemyError

from sheriff_pipeline.assessments.csv_layout import csv_payload, file_hash
from sheriff_pipeline.assessments.ingestion import CopyCursor
from sheriff_pipeline.postgres import (
    application_relation,
    checked_connection,
    database_error,
    exclusive_run,
    require_schema,
)
from sheriff_pipeline.transactions.bulk import (
    classify_stage,
    drop_preview,
    preview_tables,
    publish_classes,
    publish_events,
    publish_parcels,
    reconcile,
    sql,
    stage_table,
)
from sheriff_pipeline.transactions.measurement import measured
from sheriff_pipeline.transactions.transform import (
    SourceInput,
    observations,
    select_input,
)

LOG = logging.getLogger(__name__)


def storage(c: Connection) -> dict[str, int]:
    """Measure transaction relations separately from database-wide size."""
    names = [
        application_relation(c, name)
        for name in (
            "transaction_sources",
            "transaction_source_rows",
            "property_transactions",
            "transaction_parcels",
            "transaction_classifications",
        )
    ]
    result = c.execute(
        text(
            "SELECT coalesce(sum(pg_total_relation_size(n)),0),coalesce(sum(pg_indexes_size(n)),0) FROM unnest(CAST(:names AS text[])) n"
        ),
        {"names": names},
    ).one()
    return {
        "relation_bytes": int(result[0]),
        "index_bytes": int(result[1]),
        "database_bytes": int(
            c.scalar(text("SELECT pg_database_size(current_database())")) or 0
        ),
    }


def stage(
    c: Connection, source: SourceInput, batch_size: int, report: dict[str, object]
) -> int:
    """Parse and COPY finite batches, reporting separate client and transfer timings."""
    stage_table(c)
    cursor: object = c.connection.cursor()
    if not isinstance(cursor, CopyCursor):
        raise ValueError("PostgreSQL driver does not support COPY.")
    count = 0
    parsing = 0.0
    copying = 0.0
    process = psutil.Process()
    peak = process.memory_info().rss
    try:
        with (
            tempfile.TemporaryDirectory() as directory,
            csv_payload(source.path, Path(directory)) as (path, compression),
        ):
            report["local_temporary_bytes"] = (
                path.stat().st_size if compression != "none" else 0
            )
            batches = iter(batched(observations(path, compression), batch_size))
            while True:
                start = perf_counter()
                batch = next(batches, ())
                if not batch:
                    break
                buffer = io.StringIO(newline="")
                writer = csv.writer(
                    buffer, quoting=csv.QUOTE_NOTNULL, lineterminator="\n"
                )
                writer.writerows(batch)
                buffer.seek(0)
                parsing += perf_counter() - start
                start = perf_counter()
                try:
                    cursor.copy_expert(
                        "COPY pg_temp.tx_stage FROM STDIN WITH (FORMAT CSV)", buffer
                    )
                except Exception:
                    raise ValueError(
                        f"COPY rejected transaction batch beginning at row {count + 1}; business changes rolled back."
                    ) from None
                copying += perf_counter() - start
                count += len(batch)
                report["source_rows_read"] = count
                peak = max(peak, process.memory_info().rss)
                LOG.info("Transaction staging: %s source rows", count)
    finally:
        cursor.close()
    report.update(
        source_parsing_seconds=parsing,
        copy_seconds=copying,
        peak_sampled_application_rss_bytes=peak,
    )
    if count == 0 or (source.expected is not None and count != source.expected):
        raise ValueError(
            f"Complete-source reconciliation failed: parsed {count}, expected {source.expected}."
        )
    if file_hash(source.path) != source.digest:
        raise ValueError("Source bytes changed while staging.")
    return count


def estimates(c: Connection, source_id: int | None) -> dict[str, object]:
    """Compare the complete plan with existing identities and relationships."""
    result: dict[str, object] = dict(
        c.execute(
            text(
                "SELECT count(*) events,count(*) FILTER(WHERE target IS NULL) new_events,count(*) FILTER(WHERE target IS NOT NULL) reused_events,count(*) FILTER(WHERE conflicting) conflicting_events,count(*) FILTER(WHERE uncertain) uncertain_events FROM tx_groups"
            )
        )
        .mappings()
        .one()
    )
    result["duplicate_business_observations"] = c.scalar(
        text("SELECT count(*)-count(DISTINCT fingerprint) FROM tx_stage")
    )
    relation = application_relation(c, "transaction_parcels")
    result["new_relationships"] = c.scalar(
        text(
            f"SELECT count(*) FROM (SELECT DISTINCT g.target,s.original_parid,g.event_signature FROM tx_stage s JOIN tx_groups g USING(event_signature) WHERE NOT EXISTS(SELECT 1 FROM {relation} p WHERE p.transaction_id=g.target AND p.original_parid=s.original_parid)) x"
        )
    )
    result["observation_classifications"] = dict(
        c.execute(
            text("SELECT eligibility,count(*) FROM tx_decisions GROUP BY eligibility")
        )
        .tuples()
        .all()
    )
    result["event_classifications"] = dict(
        c.execute(
            text("SELECT eligibility,count(*) FROM tx_class GROUP BY eligibility")
        )
        .tuples()
        .all()
    )
    result["new_observations"] = (
        0 if source_id is not None else c.scalar(text("SELECT count(*) FROM tx_stage"))
    )
    result["findings_rows"] = c.scalar(
        text("SELECT count(*) FROM tx_stage WHERE findings<>'[]'::jsonb")
    )
    result["reused_observations"] = (
        c.scalar(text("SELECT count(*) FROM tx_stage")) if source_id is not None else 0
    )
    result["corroborated_corrections"] = c.scalar(
        text(
            "SELECT count(*) FROM tx_groups g JOIN tx_corrections c USING(event_signature) WHERE g.target=c.id"
        )
    )
    result["staged_multiparcel_events"] = c.scalar(
        text(
            "SELECT count(*) FROM (SELECT event_signature FROM tx_stage GROUP BY event_signature HAVING count(DISTINCT original_parid)>1) x"
        )
    )
    properties = application_relation(c, "properties")
    result.update(
        dict(
            c.execute(
                text(f"""SELECT count(*) FILTER(WHERE p.id IS NOT NULL) linked_source_rows,
      count(DISTINCT p.id) linked_county_properties,count(*) FILTER(WHERE p.id IS NOT NULL AND NOT p.is_active) inactive_source_rows,
      count(*) FILTER(WHERE p.id IS NULL) unresolved_source_rows,
      count(DISTINCT s.original_parid) FILTER(WHERE p.id IS NULL) unresolved_source_identifiers
      FROM tx_stage s LEFT JOIN {properties} p ON p.county_parid=s.original_parid""")
            )
            .mappings()
            .one()
        )
    )
    current = application_relation(c, "current_property_transactions")
    result["proposed_classification_changes"] = c.scalar(
        text(f"""SELECT count(*) FROM tx_groups g JOIN tx_class d USING(event_signature)
      JOIN {current} t ON t.id=g.target WHERE t.eligibility IS DISTINCT FROM d.eligibility
      OR t.reason IS DISTINCT FROM coalesce(d.flags[1],'county valid single-parcel deed')""")
    )
    result["validation_failures"] = []
    result["coverage"] = dict(
        c.execute(
            text("SELECT min(sale_date) earliest,max(sale_date) latest FROM tx_stage")
        )
        .mappings()
        .one()
    )
    return result


def ingest(
    engine: Engine,
    root: Path,
    path: Path,
    *,
    dry_run: bool = False,
    expected: int | None = None,
    batch_size: int = 5000,
) -> dict[str, object]:
    """Publish one complete source atomically; never migrate or modify configured settings."""
    if not 1 <= batch_size <= 50000:
        raise ValueError("Batch size must be between 1 and 50000.")
    started = perf_counter()
    source = select_input(path, root, expected, dry_run=dry_run)
    report: dict[str, object] = {
        "source_hash": source.digest,
        "source_path": str(source.path),
        "source_observed_at": source.observed,
        "rule_version": "transaction-preview-v1",
        "dry_run": dry_run,
        "source_bytes": source.path.stat().st_size,
    }
    with measured(report), checked_connection(engine) as c, exclusive_run(c):
        require_schema(c)
        sources = application_relation(c, "transaction_sources")
        existing = c.execute(
            text(
                f"SELECT id,status FROM {sources} WHERE resource_id=:resource AND content_hash=:hash"
            ),
            {"resource": source.resource, "hash": source.digest},
        ).first()
        processed = existing is not None and existing[1] == "PROCESSED"
        if processed and not dry_run:
            assert existing is not None
            report.update(
                idempotent=True,
                source_id=existing[0],
                total_seconds=perf_counter() - started,
            )
            return report
        source_id: int | None = int(existing[0]) if existing else None
        if not dry_run:
            source_id = int(
                c.execute(
                    text(f"""INSERT INTO {sources}
               (dataset_id,resource_id,source_url,original_filename,storage_path,content_hash,file_size,downloaded_at,modified_at,priority,status,processed_rows,failed_rows,processing_started_at)
               VALUES ('real-estate-sales',:resource,:url,:name,:path,:hash,:size,:observed,:modified,:priority,'PROCESSING',0,0,now())
               ON CONFLICT(resource_id,content_hash) DO UPDATE SET status='PROCESSING',error=NULL,processing_started_at=now(),processing_finished_at=NULL
               RETURNING id"""),
                    {
                        "resource": source.resource,
                        "url": source.url,
                        "name": source.path.name,
                        "path": str(source.path),
                        "hash": source.digest,
                        "size": source.path.stat().st_size,
                        "observed": source.observed,
                        "modified": source.modified,
                        "priority": source.priority,
                    },
                ).scalar_one()
            )
        c.commit()
        if dry_run:
            preview_tables(c)
            c.execute(text("SET TRANSACTION READ ONLY"))
        before = storage(c)
        try:
            count = stage(c, source, batch_size, report)
            tick = perf_counter()
            LOG.info("Reconciling complete transaction identities")
            reconcile(c)
            report["identity_reconciliation_seconds"] = perf_counter() - tick
            tick = perf_counter()
            LOG.info("Classifying transaction observations and events")
            classify_stage(c)
            report["classification_planning_seconds"] = perf_counter() - tick
            report.update(estimates(c, source_id if processed else None))
            report.update(source_rows=count, source_id=source_id)
            report["postgres_temporary_relation_bytes"] = c.scalar(
                text(
                    "SELECT sum(pg_total_relation_size(oid)) FROM pg_class WHERE relnamespace=pg_my_temp_schema() AND relkind='r'"
                )
            )
            if dry_run:
                c.rollback()
                drop_preview(c)
            else:
                assert source_id is not None
                tick = perf_counter()
                LOG.info("Persisting canonical events and immutable observations")
                publish_events(c, source_id)
                report["event_observation_seconds"] = perf_counter() - tick
                tick = perf_counter()
                LOG.info("Matching exact county PARIDs")
                publish_parcels(c)
                report["parcel_matching_seconds"] = perf_counter() - tick
                tick = perf_counter()
                LOG.info("Persisting provisional classification history")
                publish_classes(c, source_id)
                report["classification_persistence_seconds"] = perf_counter() - tick
                tick = perf_counter()
                rows = application_relation(c, "transaction_source_rows")
                actual = c.scalar(
                    text(
                        f"SELECT count(*) FROM {rows} WHERE source_id=:id AND transaction_id IS NOT NULL"
                    ),
                    {"id": source_id},
                )
                if actual != count:
                    raise ValueError("Observation publication reconciliation failed.")
                parcels = application_relation(c, "transaction_parcels")
                classes = application_relation(c, "transaction_classifications")
                missing = c.scalar(
                    text(f"""SELECT count(*) FROM {rows} r WHERE r.source_id=:id AND
                    (NOT EXISTS(SELECT 1 FROM {parcels} p WHERE p.transaction_id=r.transaction_id AND p.original_parid=r.original_parid)
                    OR NOT EXISTS(SELECT 1 FROM {classes} k JOIN {rows} kr ON kr.id=k.source_row_id WHERE k.transaction_id=r.transaction_id AND kr.source_id=:id))"""),
                    {"id": source_id},
                )
                if missing:
                    raise ValueError(
                        "Parcel or classification publication reconciliation failed."
                    )
                LOG.info("Publishing %s reconciled transaction observations", count)
                sql(
                    c,
                    """UPDATE @transaction_sources@ SET status='PROCESSED',processed_rows=:count,failed_rows=0,
                    coverage_start=(SELECT min(sale_date) FROM tx_stage),coverage_end=(SELECT max(sale_date) FROM tx_stage),
                    published_at=clock_timestamp(),processing_finished_at=clock_timestamp(),error=NULL WHERE id=:id""",
                    count=count,
                    id=source_id,
                )
                c.commit()
                report["publication_seconds"] = perf_counter() - tick
            after = storage(c)
            report.update(after)
            report["relation_growth_bytes"] = (
                after["relation_bytes"] - before["relation_bytes"]
            )
            report["database_growth_bytes"] = (
                after["database_bytes"] - before["database_bytes"]
            )
        except Exception as exc:
            c.rollback()
            if not dry_run and source_id is not None:
                staged_count = report.get("source_rows_read", 0)
                c.execute(
                    text(
                        f"UPDATE {sources} SET status='FAILED',error=:error,failed_rows=:failed,processing_finished_at=clock_timestamp() WHERE id=:id"
                    ),
                    {
                        "error": f"{type(exc).__name__}: transaction rolled back; inspect local stage diagnostics",
                        "id": source_id,
                        "failed": staged_count if isinstance(staged_count, int) else 0,
                    },
                )
                c.commit()
            if isinstance(exc, SQLAlchemyError):
                raise database_error("Transaction ingestion failed", exc) from None
            raise
        finally:
            if dry_run and c.info.get("transaction_preview"):
                drop_preview(c)
    report["total_seconds"] = perf_counter() - started
    report["records_per_second"] = count / (perf_counter() - started)
    return report
