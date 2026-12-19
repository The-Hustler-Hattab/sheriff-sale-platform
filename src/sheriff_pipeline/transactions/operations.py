"""Read-only transaction inventory, integrity checks and durable local reports."""

import json
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.engine import Connection, Engine

from sheriff_pipeline.postgres import (
    TRANSACTION_TABLES,
    application_relation,
    checked_connection,
    require_schema,
)
from sheriff_pipeline.transactions.ingestion import storage


def save_report(root: Path, name: str, report: dict[str, object]) -> Path:
    """Save a uniquely named JSON report without replacing prior evidence."""
    folder = root / "reports/transactions/ingestion"
    folder.mkdir(parents=True, exist_ok=True)
    now = datetime.now(UTC)
    report["generated_at"] = now.isoformat()
    path = folder / f"{now.strftime('%Y%m%dT%H%M%SZ')}-{uuid4().hex[:8]}-{name}.json"
    path.write_text(json.dumps(report, default=str, indent=2), encoding="utf-8")
    return path


def integrity(c: Connection) -> dict[str, int]:
    """Distinguish structural corruption from expected provisional/unmatched records."""
    t, r, p, s, k = (
        application_relation(c, x)
        for x in (
            "property_transactions",
            "transaction_source_rows",
            "transaction_parcels",
            "transaction_sources",
            "transaction_classifications",
        )
    )
    queries = {
        "invalid_published_source": f"SELECT count(*) FROM {s} WHERE status='PROCESSED' AND (published_at IS NULL OR processed_rows<1)",
        "source_count_mismatch": f"SELECT count(*) FROM {s} s WHERE s.status='PROCESSED' AND s.processed_rows<>(SELECT count(*) FROM {r} r WHERE r.source_id=s.id)",
        "unpublished_event": f"SELECT count(*) FROM {t} t LEFT JOIN {s} s ON s.id=t.current_source_id WHERE s.id IS NULL OR s.status<>'PROCESSED' OR s.published_at IS NULL",
        "missing_event": f"SELECT count(*) FROM {r} r LEFT JOIN {t} t ON t.id=r.transaction_id WHERE t.id IS NULL",
        "missing_parcel_relationship": f"SELECT count(*) FROM {r} r WHERE NOT EXISTS(SELECT 1 FROM {p} p WHERE p.transaction_id=r.transaction_id AND p.original_parid=r.original_parid)",
        "classification_lineage_mismatch": f"SELECT count(*) FROM {k} k LEFT JOIN {r} r ON r.id=k.source_row_id WHERE r.id IS NULL OR r.transaction_id<>k.transaction_id",
        "missing_current_classification": f"SELECT count(*) FROM {t} t WHERE NOT EXISTS(SELECT 1 FROM {k} k JOIN {r} r ON r.id=k.source_row_id WHERE k.transaction_id=t.id AND r.source_id=t.current_source_id)",
        "unsupported_allocation": f"SELECT count(*) FROM {p} WHERE allocated_consideration IS NOT NULL AND nullif(trim(allocation_evidence),'') IS NULL",
        "inconsistent_current_event": f"SELECT count(DISTINCT t.id) FROM {t} t JOIN {r} r ON r.transaction_id=t.id AND r.source_id=t.current_source_id WHERE t.sale_date IS DISTINCT FROM r.sale_date OR t.recording_date IS DISTINCT FROM r.recording_date OR t.instrument IS DISTINCT FROM r.instrument OR (t.consideration IS NOT NULL AND t.consideration IS DISTINCT FROM r.reported_consideration)",
        "allocation_exceeds_deed": f"SELECT count(*) FROM (SELECT p.transaction_id FROM {p} p JOIN {t} t ON t.id=p.transaction_id WHERE t.consideration IS NOT NULL GROUP BY p.transaction_id,t.consideration HAVING sum(p.allocated_consideration)>t.consideration) a",
        "wrong_exact_parcel": f"SELECT count(*) FROM {p} p JOIN {application_relation(c, 'properties')} a ON a.id=p.property_id WHERE p.method='exact county PARID' AND (p.original_parid<>a.county_parid OR p.resolved_parid<>a.county_parid)",
        "duplicate_observations": f"SELECT count(*) FROM (SELECT source_id,ordinal FROM {r} GROUP BY 1,2 HAVING count(*)>1) d",
        "duplicate_relationships": f"SELECT count(*) FROM (SELECT transaction_id,original_parid FROM {p} GROUP BY 1,2 HAVING count(*)>1) d",
        "multiparcel_view_mismatch": f"SELECT abs((SELECT count(*) FROM (SELECT transaction_id FROM {p} GROUP BY 1 HAVING count(*)>1) a)-(SELECT count(*) FROM {application_relation(c, 'multiparcel_transactions')}))",
    }
    return {name: int(c.scalar(text(query)) or 0) for name, query in queries.items()}


def status(engine: Engine, *, validate: bool = False) -> dict[str, object]:
    """Read one consistent inventory without repairing or migrating anything."""
    with checked_connection(engine) as c:
        c.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"))
        require_schema(c)
        report: dict[str, object] = {
            name: c.scalar(
                text(f"SELECT count(*) FROM {application_relation(c, name)}")
            )
            for name in TRANSACTION_TABLES
        }
        sources = application_relation(c, "transaction_sources")
        report["source_versions"] = [
            dict(row)
            for row in c.execute(
                text(
                    f"SELECT id,resource_id,content_hash,status,priority,coverage_start,coverage_end,processed_rows,failed_rows,downloaded_at,published_at,processing_started_at,processing_finished_at,error FROM {sources} ORDER BY priority DESC,coalesce(modified_at,downloaded_at) DESC,id DESC"
                )
            ).mappings()
        ]
        report["current_source_id"] = c.scalar(
            text(
                f"SELECT id FROM {sources} WHERE status='PROCESSED' ORDER BY priority DESC,coalesce(modified_at,downloaded_at) DESC,id DESC LIMIT 1"
            )
        )
        for label, state in (
            ("last_successful_ingestion", "PROCESSED"),
            ("last_failed_ingestion", "FAILED"),
        ):
            record = (
                c.execute(
                    text(
                        f"SELECT id,processing_finished_at,error FROM {sources} WHERE status=:state ORDER BY processing_finished_at DESC NULLS LAST,id DESC LIMIT 1"
                    ),
                    {"state": state},
                )
                .mappings()
                .first()
            )
            report[label] = dict(record) if record is not None else None
        p = application_relation(c, "transaction_parcels")
        report.update(
            dict(
                c.execute(
                    text(
                        f"SELECT count(DISTINCT property_id) linked_county_parcels,count(*) FILTER(WHERE property_id IS NULL) unresolved_relationships,count(DISTINCT original_parid) FILTER(WHERE property_id IS NULL) unresolved_identifiers FROM {p}"
                    )
                )
                .mappings()
                .one()
            )
        )
        report["multiparcel_events"] = c.scalar(
            text(
                f"SELECT count(*) FROM {application_relation(c, 'multiparcel_transactions')}"
            )
        )
        report["current_event_classifications"] = dict(
            c.execute(
                text(
                    f"SELECT eligibility,count(*) FROM {application_relation(c, 'current_property_transactions')} GROUP BY eligibility"
                )
            )
            .tuples()
            .all()
        )
        report["event_consideration_once"] = c.scalar(
            text(
                f"SELECT sum(consideration) FROM {application_relation(c, 'property_transactions')}"
            )
        )
        report["provisional_or_unresolved_events"] = c.scalar(
            text(
                f"SELECT count(*) FROM {application_relation(c, 'property_transactions')} WHERE resolution<>'CONFIRMED'"
            )
        )
        report.update(storage(c))
        if validate:
            report["integrity_failures"] = integrity(c)
        return report
