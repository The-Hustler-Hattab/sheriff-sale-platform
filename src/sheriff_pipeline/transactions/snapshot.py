"""Bounded local evidence export from one read-only PostgreSQL snapshot."""

import csv
import json
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.engine import Connection

from sheriff_pipeline.postgres import (
    application_relation,
    checked_connection,
    create_database_engine,
)
from sheriff_pipeline.settings import Settings


def enforce_read_only(conn: Connection) -> None:
    """Constrain this transaction before executing any comparison query."""
    conn.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
    conn.execute(text("SET LOCAL statement_timeout='120s'"))
    conn.execute(text("SET LOCAL TIME ZONE 'America/New_York'"))


def snapshot(settings: Settings, folder: Path) -> dict[str, str]:
    """Freeze canonical identities, explicit assessment memberships and approved links."""
    engine = create_database_engine(settings.database_url(), settings.database_schema())
    try:
        with checked_connection(engine) as conn, conn.begin():
            enforce_read_only(conn)
            clock = conn.execute(
                text(
                    "SELECT pg_current_snapshot()::text, current_timestamp, current_setting('transaction_read_only')"
                )
            ).one()
            metadata = {
                "id": str(clock[0]),
                "at": clock[1].isoformat(),
                "read_only": str(clock[2]),
                "schema": settings.database_schema(),
            }
            props, obs, versions, sources, links, docs = (
                application_relation(conn, n)
                for n in (
                    "properties",
                    "assessment_observations",
                    "property_assessments",
                    "assessment_source_documents",
                    "historical_enriched_sale_properties",
                    "source_documents",
                )
            )
            queries = {
                "cohort_totals": f"""WITH properties AS (SELECT h.sale_property_id, bool_or(d.is_current) published,
                    bool_or(d.is_current AND h.document_type='LISTINGS' AND h.sale_status='ACTIVE' AND h.sale_date>=current_date) upcoming,
                    bool_or(h.document_type='LISTINGS') listed FROM {links} h JOIN {docs} d ON d.id=h.source_document_id
                    GROUP BY h.sale_property_id) SELECT count(*) all_stored,count(*) filter(where published) published,
                    count(*) filter(where upcoming) upcoming,count(*) filter(where listed) listing_rows FROM properties""",
                "identities": f"SELECT county_parid parid,is_active active FROM {props}",
                "observations": f"""SELECT p.county_parid parid,s.id source_id,s.assessment_as_of_date observed,s.source_modified_at,s.published_at,s.downloaded_at,
                     a.observed_until until_date,a.class_code,a.finished_living_area_sqft area,s.is_current
                     FROM {obs} o JOIN {sources} s ON s.id=o.assessment_source_document_id
                     JOIN {versions} a ON a.property_id=o.property_id AND a.observed_from<=s.assessment_as_of_date AND (a.observed_until IS NULL OR a.observed_until>s.assessment_as_of_date)
                     JOIN {props} p ON p.id=o.property_id
                     WHERE s.processing_status='PROCESSED'""",
                "listings": f"""SELECT h.county_parid parid,h.sale_property_id,h.document_type,h.sale_date,d.published_at::date publication,
                     d.is_current published, coalesce(d.is_current AND h.document_type='LISTINGS' AND h.sale_status='ACTIVE' AND h.sale_date>=current_date,false) upcoming,
                     h.current_class_code FROM {links} h JOIN {docs} d ON d.id=h.source_document_id
                     JOIN {props} p ON p.id=h.property_id AND p.is_active WHERE h.county_parid IS NOT NULL""",
            }
            for name, query in queries.items():
                with (
                    conn.execute(
                        text(query).execution_options(yield_per=4000)
                    ) as result,
                    (folder / f"{name}.csv").open(
                        "w", newline="", encoding="utf-8"
                    ) as output,
                ):
                    writer = csv.writer(output)
                    writer.writerow(result.keys())
                    writer.writerows(result)
            (folder / "snapshot.json").write_text(
                json.dumps(metadata, indent=2), encoding="utf-8"
            )
            return metadata
    finally:
        engine.dispose()
