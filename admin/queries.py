"""Schema-qualified and parameterized read models for the administration UI."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum

from pydantic import BaseModel, Field, model_validator
from sqlalchemy import inspect, text
from sqlalchemy.engine import Connection

from sheriff_pipeline.database import integrity_issues
from sheriff_pipeline.postgres import (
    APP_TABLES,
    APP_VIEWS,
    CURRENT_VIEW,
    VERSION_TABLE,
    application_relation,
    configured_schema,
    revision_status,
)

type Record = dict[str, object]


class Entity(StrEnum):
    """The four supported data explorer projections."""

    DOCUMENTS = "source_documents"
    SALES = "sale_records"
    PROPERTIES = "sale_properties"
    FINDINGS = "quarantine_records"


class Scope(StrEnum):
    """Choose published data or all stored snapshots."""

    CURRENT = "Published snapshots"
    HISTORY = "All stored snapshots"


class Filters(BaseModel):
    """Shared limits, filters, and pagination validated before querying."""

    search: str = Field(default="", max_length=250)
    start: date | None = None
    end: date | None = None
    auction: date | None = None
    municipality: str = ""
    document_type: str = ""
    status: str = ""
    zip_code: str = ""
    min_bid: Decimal | None = Field(default=None, ge=0)
    max_bid: Decimal | None = Field(default=None, ge=0)
    scope: Scope = Scope.CURRENT
    document_id: int | None = Field(default=None, gt=0)
    sale_id: int | None = Field(default=None, gt=0)
    pdf_page: int | None = Field(default=None, gt=0)
    missing: str = ""
    finding_state: str = ""
    severity: str = ""
    sort: str = "Newest"
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=25, ge=1, le=100)

    @model_validator(mode="after")
    def validate_ranges(self) -> "Filters":
        """Require ordered dates and bid bounds."""
        if self.start is not None and self.end is not None and self.start > self.end:
            raise ValueError("Start date must be on or before the end date.")
        if (
            self.min_bid is not None
            and self.max_bid is not None
            and self.min_bid > self.max_bid
        ):
            raise ValueError("Minimum bid must be at or below the maximum bid.")
        return self


@dataclass(frozen=True)
class Page:
    """One result window and the number of matching database records."""

    rows: list[Record]
    total: int


SORTS = {
    "Newest": " DESC",
    "Oldest": " ASC",
    "Highest bid": " DESC NULLS LAST",
    "Lowest bid": " ASC NULLS LAST",
}
MISSING_PROPERTY = {
    "Missing parcel": "NOT EXISTS (SELECT 1 FROM jsonb_array_elements_text(p.parcel_ids) t(value) WHERE btrim(t.value) <> '')",
    "Missing address": "nullif(btrim(p.property_address), '') IS NULL",
    "Multiple parcels": "(SELECT count(DISTINCT t.value) FROM jsonb_array_elements_text(p.parcel_ids) t(value) WHERE btrim(t.value) <> '') > 1",
    "Missing municipality": "nullif(btrim(p.municipality), '') IS NULL",
    "Missing ZIP": "nullif(btrim(p.zip_code), '') IS NULL",
}


def _relations(connection: Connection, scope: Scope) -> tuple[str, str, str, str]:
    return (
        application_relation(connection, Entity.DOCUMENTS),
        application_relation(
            connection, CURRENT_VIEW if scope == Scope.CURRENT else Entity.SALES
        ),
        application_relation(connection, Entity.PROPERTIES),
        application_relation(connection, Entity.FINDINGS),
    )


def _conditions(
    entity: Entity, filters: Filters, properties: str
) -> tuple[str, Record]:
    params: Record = {"offset": filters.offset, "limit": filters.limit}
    clauses: list[str] = []
    auction = (
        "s.sale_date" if entity in (Entity.SALES, Entity.PROPERTIES) else "d.sale_date"
    )
    values = (
        (filters.start, "start_date", f"{auction} >= :start_date"),
        (filters.end, "end_date", f"{auction} <= :end_date"),
        (filters.auction, "auction", f"{auction} = :auction"),
        (filters.document_type, "doc_type", "d.document_type = :doc_type"),
        (filters.document_id, "doc_id", "d.id = :doc_id"),
    )
    for value, param, condition in values:
        if value not in (None, ""):
            clauses.append(condition)
            params[param] = value

    search = {
        Entity.DOCUMENTS: "concat_ws(' ', d.original_filename, d.source_url, d.content_hash, d.id)",
        Entity.SALES: "concat_ws(' ', s.sale_number, s.case_number)",
        Entity.PROPERTIES: "concat_ws(' ', p.property_address, p.municipality, p.zip_code, p.parcel_ids::text, s.sale_number, s.case_number)",
        Entity.FINDINGS: "concat_ws(' ', q.reason, q.category, d.original_filename)",
    }
    if filters.search.strip():
        clauses.append(f"{search[entity]} ILIKE :search")
        params["search"] = f"%{filters.search.strip()}%"
    if filters.status and entity != Entity.FINDINGS:
        clauses.append(
            "d.processing_status = :status"
            if entity == Entity.DOCUMENTS
            else "coalesce(s.sale_status, 'UNKNOWN') = :status"
        )
        params["status"] = filters.status
    if entity in (Entity.SALES, Entity.PROPERTIES):
        if filters.municipality:
            clauses.append(
                "p.municipality = :municipality"
                if entity == Entity.PROPERTIES
                else f"EXISTS (SELECT 1 FROM {properties} p WHERE p.sale_record_id=s.id AND p.municipality=:municipality)"
            )
            params["municipality"] = filters.municipality
        for sale_value, name, expression in (
            (filters.min_bid, "min_bid", "s.cost_and_tax_bid >= :min_bid"),
            (filters.max_bid, "max_bid", "s.cost_and_tax_bid <= :max_bid"),
            (filters.sale_id, "sale_id", "s.id = :sale_id"),
            (
                filters.pdf_page,
                "pdf_page",
                ":pdf_page BETWEEN s.source_page_number AND s.source_end_page_number",
            ),
        ):
            if sale_value is not None:
                clauses.append(expression)
                params[name] = sale_value
    if entity == Entity.PROPERTIES:
        if filters.zip_code:
            clauses.append("p.zip_code = :zip")
            params["zip"] = filters.zip_code
        if filters.missing in MISSING_PROPERTY:
            clauses.append(MISSING_PROPERTY[filters.missing])
    if entity == Entity.SALES and filters.missing == "No property rows":
        clauses.append(
            f"NOT EXISTS (SELECT 1 FROM {properties} p WHERE p.sale_record_id=s.id)"
        )
    if entity == Entity.FINDINGS:
        if filters.finding_state in {"Open", "Resolved"}:
            clauses.append(
                "q.resolved_at IS NULL"
                if filters.finding_state == "Open"
                else "q.resolved_at IS NOT NULL"
            )
        if filters.severity in {"Blocking", "Nonblocking"}:
            clauses.append("q.blocking = :blocking")
            params["blocking"] = filters.severity == "Blocking"
    return (" WHERE " + " AND ".join(clauses) if clauses else ""), params


def list_records(connection: Connection, entity: Entity, filters: Filters) -> Page:
    """Return a filtered and stably sorted SQL page with its exact matching count."""
    docs, sales, props, findings = _relations(connection, filters.scope)
    views = {
        Entity.DOCUMENTS: ("d.*", f"{docs} d", "d.downloaded_at", "d.id"),
        Entity.SALES: (
            "s.*, d.original_filename, d.document_type, d.is_current",
            f"{sales} s JOIN {docs} d ON d.id=s.source_document_id",
            "s.sale_date",
            "s.id",
        ),
        Entity.PROPERTIES: (
            "p.*, s.sale_number, s.case_number, s.sale_date, s.sale_status, s.source_page_number, s.source_document_id, d.original_filename",
            f"{props} p JOIN {sales} s ON s.id=p.sale_record_id JOIN {docs} d ON d.id=s.source_document_id",
            "s.sale_date",
            "p.id",
        ),
        Entity.FINDINGS: (
            "q.*, d.original_filename",
            f"{findings} q JOIN {docs} d ON d.id=q.source_document_id",
            "q.created_at",
            "q.id",
        ),
    }
    projection, relation, ordering, identity = views[entity]
    where, params = _conditions(entity, filters, props)
    if entity == Entity.SALES and filters.sort in {"Highest bid", "Lowest bid"}:
        ordering = "s.cost_and_tax_bid"
    suffix = SORTS.get(filters.sort, SORTS["Newest"])
    total = connection.execute(
        text(f"SELECT count(*) FROM {relation}{where}"), params
    ).scalar_one()
    rows = connection.execute(
        text(
            f"SELECT {projection} FROM {relation}{where} ORDER BY {ordering}{suffix}, {identity} LIMIT :limit OFFSET :offset"
        ),
        params,
    ).mappings()
    return Page([dict(row) for row in rows], total)


def related_records(
    connection: Connection, relation: str, record: Record
) -> list[Record]:
    """Follow an exact application key, source URL, or shared raw parcel ID."""
    docs, sales, props, findings = _relations(connection, Scope.HISTORY)
    statements = {
        "document": f"SELECT * FROM {docs} WHERE id=:source_document_id",
        "revisions": f"SELECT id, original_filename, sale_date, downloaded_at, processing_status, is_current, content_hash FROM {docs} WHERE source_url=:source_url ORDER BY downloaded_at DESC LIMIT 100",
        "appearances": f"""SELECT s.id,s.sale_date,s.sale_status,s.source_document_id,s.source_page_number,d.document_type,d.is_current
            FROM {sales} s JOIN {docs} d ON d.id=s.source_document_id
            WHERE s.sale_number=:sale_number AND s.case_number=:case_number ORDER BY s.sale_date,d.downloaded_at LIMIT 100""",
        "parcel_matches": f"""SELECT DISTINCT p.id,p.property_address,p.parcel_ids,s.sale_number,s.case_number,s.sale_date,s.source_document_id,s.source_page_number
            FROM {props} p JOIN {sales} s ON s.id=p.sale_record_id
            WHERE EXISTS (SELECT 1 FROM jsonb_array_elements_text(p.parcel_ids) t(value)
                      WHERE length(btrim(t.value)) > 0 AND t.value=ANY(:parcel_ids))
            ORDER BY s.sale_date DESC,p.id LIMIT 100""",
        "finding_history": f"""SELECT id, category, reason, blocking, source_page_number, created_at, resolved_at, parser_version
            FROM {findings} WHERE source_document_id=:source_document_id
            AND ((CAST(:fingerprint AS text) IS NOT NULL AND fingerprint=:fingerprint)
              OR ((CAST(:fingerprint AS text) IS NULL OR fingerprint IS NULL)
                AND reason=:reason AND source_page_number IS NOT DISTINCT FROM :source_page_number
                AND record_index IS NOT DISTINCT FROM :record_index))
            ORDER BY created_at DESC LIMIT 100""",
    }
    return [
        dict(row)
        for row in connection.execute(text(statements[relation]), record).mappings()
    ]


def choices(connection: Connection) -> dict[str, list[str]]:
    """Return distinct values used by bounded domain filters."""
    docs, sales, props, _ = _relations(connection, Scope.HISTORY)
    selections = {
        "Municipality": f"SELECT DISTINCT municipality FROM {props} WHERE municipality IS NOT NULL ORDER BY 1 LIMIT 500",
        "Auction date": f"SELECT DISTINCT sale_date::text FROM {docs} WHERE sale_date IS NOT NULL ORDER BY 1 DESC LIMIT 500",
        "Document type": f"SELECT DISTINCT document_type FROM {docs} ORDER BY 1",
        "Sale status": f"SELECT DISTINCT coalesce(sale_status, 'UNKNOWN') FROM {sales} ORDER BY 1",
    }
    return {
        label: [str(value) for value in connection.execute(text(sql)).scalars()]
        for label, sql in selections.items()
    }


def overview(connection: Connection, filters: Filters) -> dict[str, list[Record]]:
    """Group a selected sale projection and the corresponding property and document rows."""
    docs, sales, props, _ = _relations(connection, filters.scope)
    where, params = _conditions(Entity.SALES, filters, props)
    selected = f"WITH selected AS (SELECT s.* FROM {sales} s JOIN {docs} d ON d.id=s.source_document_id{where})"
    doc_where, doc_params = _conditions(
        Entity.DOCUMENTS, filters.model_copy(update={"status": ""}), props
    )
    sale_filters = filters.municipality or filters.status or filters.search
    if sale_filters:
        doc_where += (
            " AND " if doc_where else " WHERE "
        ) + "EXISTS (SELECT 1 FROM selected s WHERE s.source_document_id=d.id)"
    params.update(doc_params)
    documents_group = f"SELECT d.processing_status AS category,count(*) AS records FROM {docs} d{doc_where} GROUP BY 1"
    queries = {
        "Auction activity": "SELECT sale_date, count(*) AS records FROM selected GROUP BY 1 ORDER BY 1",
        "Sale outcomes": "SELECT coalesce(sale_status,'UNKNOWN') AS category, count(*) AS records FROM selected GROUP BY 1 ORDER BY 2 DESC",
        "Municipalities": f"SELECT coalesce(p.municipality,'Missing municipality') AS category,count(*) AS records FROM {props} p JOIN selected s ON s.id=p.sale_record_id GROUP BY 1 ORDER BY 2 DESC LIMIT 12",
        "Document outcomes": documents_group,
        "Completeness": f"""SELECT 'Missing address' AS category,count(*) FILTER (WHERE nullif(btrim(p.property_address),'') IS NULL) AS records FROM {props} p JOIN selected s ON s.id=p.sale_record_id
            UNION ALL SELECT 'Missing parcel',count(*) FILTER (WHERE {MISSING_PROPERTY["Missing parcel"]}) FROM {props} p JOIN selected s ON s.id=p.sale_record_id
            UNION ALL SELECT 'Sale without property',count(*) FROM selected s WHERE NOT EXISTS (SELECT 1 FROM {props} p WHERE p.sale_record_id=s.id)""",
    }
    return {
        label: [
            dict(row)
            for row in connection.execute(text(f"{selected} {sql}"), params).mappings()
        ]
        for label, sql in queries.items()
    }


def quality_details(connection: Connection, scope: Scope) -> Record:
    """Count completeness, key integrity, and recorded validation evidence in PostgreSQL."""
    docs, sales, props, findings = _relations(connection, scope)
    return dict(
        connection.execute(
            text(f"""
        WITH scoped AS (SELECT p.* FROM {props} p JOIN {sales} s ON s.id=p.sale_record_id),
        dup AS (SELECT count(*) - 1 AS extras FROM {sales}
                GROUP BY source_document_id,sale_number,case_number HAVING count(*) > 1)
        SELECT
          (SELECT count(*) FROM scoped WHERE nullif(btrim(municipality),'') IS NULL) AS missing_municipality,
          (SELECT count(*) FROM scoped WHERE nullif(btrim(zip_code),'') IS NULL) AS missing_zip,
          (SELECT coalesce(sum(extras),0)::bigint FROM dup) AS duplicates,
          (SELECT count(*) FROM {sales} s LEFT JOIN {docs} d ON d.id=s.source_document_id WHERE d.id IS NULL) AS missing_sources,
          (SELECT count(*) FROM {docs} d WHERE d.is_current AND d.records_extracted <>
             (SELECT count(*) FROM {_current_sales(connection)} r WHERE r.source_document_id=d.id)) AS count_mismatches,
          (SELECT max(downloaded_at) FROM {docs}) AS last_download,
          (SELECT max(updated_at) FROM {docs} WHERE processing_status='PROCESSED') AS last_processing,
          (SELECT max(sale_date) FROM {_current_sales(connection)}) AS latest_auction,
          (SELECT count(*) FROM {_current_sales(connection)} s JOIN {docs} d ON d.id=s.source_document_id
             WHERE d.document_type='LISTINGS' AND s.sale_status='ACTIVE'
               AND s.sale_date >= (CURRENT_TIMESTAMP AT TIME ZONE 'America/New_York')::date) AS upcoming_sales,
          (SELECT count(*) FROM {findings} WHERE resolved_at IS NULL AND reason ILIKE '%unrecognized sale status%') AS invalid_status,
          (SELECT count(*) FROM {findings} WHERE resolved_at IS NULL AND reason ILIKE '%invalid monetary%') AS invalid_money,
          (SELECT count(*) FROM {findings} WHERE resolved_at IS NULL AND (reason ILIKE '%invalid date%' OR reason ILIKE '%auction date%')) AS invalid_dates,
          (SELECT count(*) FROM {findings} WHERE resolved_at IS NULL AND category='SOURCE_OMISSION') AS source_omissions
    """)
        )
        .mappings()
        .one()
    )


def _current_sales(connection: Connection) -> str:
    """Return the qualified published projection for profile calculations."""
    return application_relation(connection, CURRENT_VIEW)


def database_inventory(
    connection: Connection,
) -> tuple[Record, list[Record], list[Record]]:
    """Inspect only the configured schema and return sanitized connection metadata."""
    schema = configured_schema(connection)
    identity = dict(
        connection.execute(
            text("""
        SELECT current_database() AS database,current_setting('server_version') AS version,
            pg_get_userbyid(n.nspowner) AS owner,
            has_schema_privilege(n.oid,'USAGE') AS can_use,
            has_schema_privilege(n.oid,'CREATE') AS can_create
        FROM (SELECT 1) probe LEFT JOIN pg_catalog.pg_namespace n ON n.nspname=:schema
    """),
            {"schema": schema},
        )
        .mappings()
        .one()
    )
    identity["schema"] = schema
    revision = revision_status(connection)
    identity.update(
        {
            "revision": ", ".join(revision.current),
            "latest": ", ".join(revision.latest),
            "pending": ", ".join(revision.pending),
        }
    )
    inspector = inspect(connection)
    tables = set(inspector.get_table_names(schema=schema))
    views = set(inspector.get_view_names(schema=schema))
    objects: list[Record] = []
    structure: list[Record] = []
    for name in (*APP_TABLES, VERSION_TABLE, *APP_VIEWS):
        if name not in tables | views:
            continue
        qualified = application_relation(connection, name)
        size = (
            connection.scalar(
                text("SELECT pg_total_relation_size(to_regclass(:name))"),
                {"name": qualified},
            )
            if name in tables
            else None
        )
        objects.append(
            {
                "relation": name,
                "kind": "Table" if name in tables else "View",
                "rows": connection.scalar(text(f"SELECT count(*) FROM {qualified}")),
                "bytes": size,
                "select": connection.scalar(
                    text("SELECT has_table_privilege(:name,'SELECT')"),
                    {"name": qualified},
                ),
                "write": connection.scalar(
                    text(
                        "SELECT has_table_privilege(:name,'INSERT') OR has_table_privilege(:name,'UPDATE')"
                    ),
                    {"name": qualified},
                ),
            }
        )
        if name in tables:
            for item in inspector.get_indexes(name, schema=schema):
                structure.append(
                    {
                        "relation": name,
                        "kind": "Index",
                        "name": item.get("name"),
                        "detail": str(item.get("column_names")),
                    }
                )
            for key in inspector.get_foreign_keys(name, schema=schema):
                structure.append(
                    {
                        "relation": name,
                        "kind": "Foreign key",
                        "name": key.get("name"),
                        "detail": f"{key.get('constrained_columns')} → {key.get('referred_table')}.{key.get('referred_columns')}",
                    }
                )
    if set(APP_VIEWS) <= views:
        occurrences = application_relation(connection, "sale_property_parcels")
        sources = application_relation(connection, "assessment_source_documents")
        summary = (
            connection.execute(
                text(f"""
            SELECT count(*) FILTER (WHERE property_id IS NOT NULL AND sale_property_id IS NOT NULL) AS approved,
                   count(*) FILTER (WHERE match_status='AMBIGUOUS') AS ambiguous,
                   count(*) FILTER (WHERE match_status='UNMATCHED') AS unmatched,
                   (SELECT original_filename FROM {sources} WHERE is_current) AS publication
            FROM {occurrences}
        """)
            )
            .mappings()
            .one()
        )
        identity.update(summary)
    return identity, objects, structure


def audit_integrity(connection: Connection) -> list[str]:
    """Run the same structural integrity checks as the existing CLI."""
    return integrity_issues(connection)
