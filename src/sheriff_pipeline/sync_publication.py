"""Validate and atomically publish the projections consumed by the public API."""

from datetime import date, datetime

from sqlalchemy import text
from sqlalchemy.engine import Connection

from sheriff_pipeline.postgres import (
    application_relation,
    configured_schema,
    qualified_relation,
)

PUBLIC = "sheriff_sale_public"
MATERIALIZED = {
    "supplemental_postponements",
    "occurrences",
    "deeds",
    "sale_notices",
    "rolling_market_current",
    "dashboard_market_current",
}
ORDINARY = {
    "listings",
    "resolved_listings",
    "legal_listings",
    "rolling_market_listings",
    "calendar",
    "listing_market_areas",
}


class SyncError(RuntimeError):
    """An operator-facing message containing only trusted identifiers."""


def projection_order(c: Connection, public: str) -> list[str]:
    """Follow rewrite dependencies through ordinary views to their materializations."""
    rows = c.execute(
        text("""
        WITH RECURSIVE relations AS (
          SELECT oid, relname, relkind, relowner FROM pg_class WHERE relnamespace=to_regnamespace(:public)
        ), edges AS (
          SELECT DISTINCT r.ev_class child,d.refobjid parent FROM pg_rewrite r
          JOIN pg_depend d ON d.classid='pg_rewrite'::regclass AND d.objid=r.oid
          JOIN relations p ON p.oid=d.refobjid WHERE d.refclassid='pg_class'::regclass
          AND r.ev_class<>d.refobjid AND r.rulename='_RETURN'
        ), paths(node,depth) AS (
          SELECT oid,0 FROM relations WHERE relname=ANY(:roots)
          UNION SELECT e.parent,depth+1 FROM paths p JOIN edges e ON e.child=p.node
        )
        SELECT relname,relkind,max(depth) FROM paths JOIN relations ON oid=node
        GROUP BY relname,relkind ORDER BY max(depth) DESC,relname
    """),
        {
            "public": public,
            "roots": [
                "rolling_market_listings",
                "calendar",
                "listing_market_areas",
                "deeds",
            ],
        },
    ).all()
    kinds = {name: kind for name, kind, _ in rows}
    for name in ORDINARY | MATERIALIZED:
        if kinds.get(name) != ("m" if name in MATERIALIZED else "v"):
            raise SyncError(f"Missing or incompatible public projection {name}")
    order = [name for name, kind, _ in rows if kind == "m"]
    if set(order) != MATERIALIZED:
        raise SyncError(
            "Publication dependency changed. Review the materialized view plan."
        )
    return order


def preflight(c: Connection, public: str) -> list[str]:
    """Check effective privileges before contacting the county."""
    if c.scalar(
        text("""SELECT rolsuper OR rolreplication OR rolbypassrls OR rolcreatedb OR rolcreaterole OR
        coalesce(pg_has_role(current_user,to_regrole('sheriff_public_reader'),'MEMBER'),false)
        FROM pg_roles WHERE rolname=current_user""")
    ):
        raise SyncError(
            "Provide a dedicated non-superuser worker outside sheriff_public_reader"
        )
    schema = configured_schema(c)
    if not c.scalar(
        text("SELECT has_database_privilege(current_user,current_database(),'TEMP')")
    ):
        raise SyncError(
            "Worker needs TEMP on its database to compare prepublication outcomes"
        )
    for name in (schema, public):
        if not c.scalar(
            text("SELECT has_schema_privilege(current_user,:schema,'USAGE')"),
            {"schema": name},
        ):
            raise SyncError(f"Worker needs USAGE on schema {name}")
    order = projection_order(c, public)
    for name, rights in {
        "source_documents": "SELECT INSERT UPDATE",
        "sale_records": "SELECT INSERT UPDATE DELETE",
        "sale_properties": "SELECT INSERT UPDATE DELETE",
        "quarantine_records": "SELECT INSERT UPDATE",
        "sale_property_parcels": "SELECT INSERT UPDATE",
        "parcel_match_history": "SELECT INSERT",
        "assessment_source_documents": "SELECT",
        "current_property_assessments": "SELECT",
        "sheriff_http_validators": "SELECT INSERT UPDATE",
        "sheriff_sync_reports": "SELECT INSERT UPDATE",
        "sheriff_sync_publications": "SELECT INSERT",
    }.items():
        for right in rights.split():
            if not c.scalar(
                text("SELECT has_table_privilege(current_user,:relation,:right)"),
                {
                    "relation": qualified_relation(c.dialect, schema, name),
                    "right": right,
                },
            ):
                raise SyncError(f"Worker needs {right} on {schema}.{name}")
    for name in [
        "source_documents",
        "sale_records",
        "sale_properties",
        "quarantine_records",
        "sale_property_parcels",
        "parcel_match_history",
    ]:
        if c.scalar(
            text("""SELECT NOT has_sequence_privilege(current_user,
            pg_get_serial_sequence(:relation,'id'),'USAGE')"""),
            {"relation": qualified_relation(c.dialect, schema, name)},
        ):
            raise SyncError(
                f"Worker needs USAGE on the identity sequence for {schema}.{name}"
            )
    modern = int(c.scalar(text("SHOW server_version_num")) or 0) >= 170000
    for name in order:
        relation = qualified_relation(c.dialect, public, name)
        predicate = (
            "has_table_privilege(current_user,oid,'MAINTAIN')"
            if modern
            else "pg_has_role(current_user,relowner,'USAGE')"
        )
        if not c.scalar(
            text(f"SELECT {predicate} FROM pg_class WHERE oid=to_regclass(:relation)"),
            {"relation": relation},
        ):
            raise SyncError(f"Worker needs refresh privilege on {public}.{name}")
    for name in ORDINARY | MATERIALIZED:
        relation = qualified_relation(c.dialect, public, name)
        c.execute(text(f"SELECT * FROM {relation} LIMIT 0"))
    return order


def checkpoint(c: Connection) -> tuple[datetime | None, set[int]]:
    """Load the last committed source set for interruption recovery."""
    ledger = application_relation(c, "sheriff_sync_publications")
    row = c.execute(
        text(
            f"SELECT completed_at,source_ids FROM {ledger} ORDER BY completed_at DESC LIMIT 1"
        )
    ).first()
    return (row[0], set(row[1])) if row else (None, set())


def auction_today(c: Connection, public: str, today: date) -> bool:
    """Check the published auction calendar using the Eastern civil date."""
    calendar = qualified_relation(c.dialect, public, "calendar")
    legal = qualified_relation(c.dialect, public, "legal_listings")
    return bool(
        c.scalar(
            text(
                f"""SELECT EXISTS(SELECT FROM {calendar} WHERE auction_date=:today) OR EXISTS(SELECT FROM {legal} WHERE status='POSTPONED' AND continued_to=:today)"""
            ),
            {"today": today},
        )
    )


def publish(
    c: Connection,
    public: str,
    views: list[str],
) -> None:
    """Validate identity and coverage before committing refreshes and their checkpoint."""
    for name in views:
        c.exec_driver_sql(
            "REFRESH MATERIALIZED VIEW " + qualified_relation(c.dialect, public, name)
        )
    listings = qualified_relation(c.dialect, public, "rolling_market_listings")
    occurrences = qualified_relation(c.dialect, public, "occurrences")
    if "occurrences" in views:
        sources, records, properties = (
            application_relation(c, name)
            for name in ("source_documents", "sale_records", "sale_properties")
        )
        if c.scalar(
            text(f"""SELECT EXISTS(
            SELECT r.sale_date,r.case_number,r.sale_number FROM {records} r JOIN {sources} d ON d.id=r.source_document_id
            JOIN {properties} p ON p.sale_record_id=r.id WHERE d.is_current AND d.document_type IN ('LISTINGS','RESULTS')
            AND r.sale_date IS NOT NULL
            EXCEPT SELECT auction_date,case_number,sale_number FROM {occurrences})""")
        ):
            raise SyncError(
                "A validated listing or result with property evidence is missing from publication"
            )
    if c.scalar(
        text(f"""SELECT EXISTS(SELECT listing_id FROM {listings} GROUP BY 1 HAVING count(*)<>1)
        OR EXISTS(SELECT listing_id FROM {occurrences} EXCEPT SELECT listing_id FROM {listings})
        OR EXISTS(SELECT listing_id FROM {listings} EXCEPT SELECT listing_id FROM {occurrences})""")
    ):
        raise SyncError("Public listing identities or export coverage disagree")
