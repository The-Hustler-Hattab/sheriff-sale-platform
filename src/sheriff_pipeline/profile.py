"""Read-only quality statistics over stored and published auction snapshots."""

from datetime import UTC, date, datetime
from pathlib import Path

from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.engine import Connection
from sqlalchemy.exc import SQLAlchemyError

from sheriff_pipeline.postgres import (
    DatabaseError,
    application_relation,
    checked_connection,
    configured_schema,
    create_database_engine,
    database_error,
    require_schema,
)
from sheriff_pipeline.reports import publish_report
from sheriff_pipeline.settings import Settings


class DocumentCounts(BaseModel):
    """Document totals by latest attempt status."""

    total_source_documents: int
    successful_documents: int
    failed_documents: int
    downloaded_documents: int


class FindingCounts(BaseModel):
    """Current unresolved and historical finding totals."""

    open_blocking_findings: int
    open_nonblocking_findings: int
    resolved_findings: int


class AuctionCount(BaseModel):
    """Sales in one auction date and document type."""

    auction_date: date
    document_type: str
    sale_records: int


class SnapshotCounts(BaseModel):
    """Metrics for one consistent projection of the sales data."""

    sale_records: int
    distinct_sale_case_combinations: int
    sales_without_property_records: int
    property_records: int
    distinct_raw_parcel_identifiers: int
    properties_missing_parcel_identifiers: int
    properties_missing_addresses: int
    properties_without_identifiers: int
    properties_with_multiple_parcel_identifiers: int
    sale_status_distribution: dict[str, int]
    records_by_auction_date_and_document_type: list[AuctionCount]


class ProfileReport(BaseModel):
    """Database quality report captured in a single read-only transaction."""

    generated_at: datetime
    schema_name: str
    documents: DocumentCounts
    historical: SnapshotCounts
    current: SnapshotCounts
    noncurrent_sale_records: int
    findings: FindingCounts


def _snapshot(connection: Connection, sales: str) -> SnapshotCounts:
    sources = application_relation(connection, "source_documents")
    properties = application_relation(connection, "sale_properties")
    sale_counts = (
        connection.execute(
            text(f"""
        SELECT count(*) AS sale_records,
               count(DISTINCT (r.sale_number, r.case_number)) AS distinct_sale_case_combinations,
               count(*) FILTER (WHERE NOT EXISTS (
                   SELECT 1 FROM {properties} p WHERE p.sale_record_id = r.id
               )) AS sales_without_property_records
        FROM {sales} r
    """)
        )
        .mappings()
        .one()
    )
    property_counts = (
        connection.execute(
            text(f"""
        WITH scoped AS (
            SELECT p.* FROM {properties} p JOIN {sales} r ON r.id = p.sale_record_id
        ), parcels AS (
            SELECT DISTINCT s.id, pid.raw FROM scoped s
            CROSS JOIN LATERAL jsonb_array_elements_text(s.parcel_ids) AS pid(raw)
            WHERE btrim(pid.raw) <> ''
        ), per_property AS (
            SELECT id, count(*) AS identifier_count FROM parcels GROUP BY id
        )
        SELECT count(*) AS property_records,
               (SELECT count(DISTINCT raw) FROM parcels) AS distinct_raw_parcel_identifiers,
               count(*) FILTER (WHERE ids.id IS NULL) AS properties_missing_parcel_identifiers,
               count(*) FILTER (WHERE nullif(btrim(p.property_address), '') IS NULL) AS properties_missing_addresses,
               count(*) FILTER (WHERE ids.id IS NULL AND nullif(btrim(p.property_address), '') IS NULL)
                   AS properties_without_identifiers,
               count(*) FILTER (WHERE ids.identifier_count > 1) AS properties_with_multiple_parcel_identifiers
        FROM scoped p LEFT JOIN per_property ids ON ids.id = p.id
    """)
        )
        .mappings()
        .one()
    )
    statuses = connection.execute(
        text(f"""
        SELECT coalesce(sale_status, 'UNKNOWN'), count(*) FROM {sales}
        GROUP BY 1 ORDER BY 1
    """)
    )
    auctions = connection.execute(
        text(f"""
        SELECT r.sale_date AS auction_date, d.document_type, count(*) AS sale_records
        FROM {sales} r JOIN {sources} d ON d.id = r.source_document_id
        GROUP BY r.sale_date, d.document_type ORDER BY r.sale_date, d.document_type
    """)
    ).mappings()
    return SnapshotCounts.model_validate(
        {
            **sale_counts,
            **property_counts,
            "sale_status_distribution": dict(
                (status, total) for status, total in statuses
            ),
            "records_by_auction_date_and_document_type": [
                AuctionCount.model_validate(row) for row in auctions
            ],
        }
    )


def collect_profile(connection: Connection) -> ProfileReport:
    """Profile the configured schema without taking an ingestion lock or modifying it."""
    documents = application_relation(connection, "source_documents")
    quarantine = application_relation(connection, "quarantine_records")
    with connection.begin():
        connection.execute(
            text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        )
        require_schema(connection)
        documents_row = (
            connection.execute(
                text(f"""
            SELECT count(*) AS total_source_documents,
                   count(*) FILTER (WHERE processing_status = 'PROCESSED') AS successful_documents,
                   count(*) FILTER (WHERE processing_status = 'FAILED') AS failed_documents,
                   count(*) FILTER (WHERE processing_status = 'DOWNLOADED') AS downloaded_documents
            FROM {documents}
        """)
            )
            .mappings()
            .one()
        )
        findings = (
            connection.execute(
                text(f"""
            SELECT count(*) FILTER (WHERE resolved_at IS NULL AND blocking) AS open_blocking_findings,
                   count(*) FILTER (WHERE resolved_at IS NULL AND NOT blocking) AS open_nonblocking_findings,
                   count(*) FILTER (WHERE resolved_at IS NOT NULL) AS resolved_findings
            FROM {quarantine}
        """)
            )
            .mappings()
            .one()
        )
        all_sales = _snapshot(
            connection, application_relation(connection, "sale_records")
        )
        current = _snapshot(
            connection, application_relation(connection, "current_sale_records")
        )
        return ProfileReport(
            generated_at=datetime.now(UTC),
            schema_name=configured_schema(connection),
            documents=DocumentCounts.model_validate(documents_row),
            historical=all_sales,
            current=current,
            noncurrent_sale_records=all_sales.sale_records - current.sale_records,
            findings=FindingCounts.model_validate(findings),
        )


def publish_profile(settings: Settings, data_dir: Path) -> None:
    """Write the configured database's profile to its reports directory."""
    engine = create_database_engine(settings.database_url(), settings.database_schema())
    try:
        with checked_connection(engine) as connection:
            report = collect_profile(connection)
        publish_report(data_dir, report, prefix="profile-")
    except SQLAlchemyError as exc:
        raise DatabaseError(
            str(database_error("PostgreSQL profiling failed", exc))
        ) from None
    finally:
        engine.dispose()
