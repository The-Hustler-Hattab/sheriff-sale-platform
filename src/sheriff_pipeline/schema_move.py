"""Move the Phase 1 PostgreSQL objects together without rewriting their data."""

from time import perf_counter

from pydantic import BaseModel, Field
from sqlalchemy import inspect, text
from sqlalchemy.engine import Connection
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.schema import CreateSchema

from sheriff_pipeline.database import integrity_issues
from sheriff_pipeline.postgres import (
    APP_TABLES,
    APP_VIEWS,
    CURRENT_VIEW,
    SHERIFF_TABLES,
    TRANSACTION_TABLES,
    TRANSACTION_VIEWS,
    VERSION_TABLE,
    DatabaseError,
    configured_schema,
    database_error,
    exclusive_run,
    qualified_relation,
    revision_status,
)
from sheriff_pipeline.settings import postgres_schema

TABLES = (*APP_TABLES, VERSION_TABLE)
KINDS = {**dict.fromkeys(TABLES, "r"), **dict.fromkeys(APP_VIEWS, "v")}
RELATION_TYPES = {
    "r": "table",
    "v": "view",
    "i": "index",
    "I": "partitioned index",
    "S": "owned sequence",
}


class Relation(BaseModel):
    """A named PostgreSQL relation and its stable catalog identity."""

    oid: int
    name: str
    kind: str
    namespace: str
    owned: bool


class MoveReport(BaseModel):
    """Plan, conflicts and verified outcome for a schema move."""

    from_schema: str
    to_schema: str
    dry_run: bool
    creates_schema: bool = False
    outcome: str = "failed"
    revisions: tuple[str, ...] = ()
    objects: dict[str, str] = Field(default_factory=dict)
    source_counts: dict[str, int] = Field(default_factory=dict)
    destination_counts: dict[str, int] = Field(default_factory=dict)
    conflicts: list[str] = Field(default_factory=list)
    diagnostics: list[str] = Field(default_factory=list)
    execution_duration_seconds: float = 0.0

    @property
    def ok(self) -> bool:
        """Whether the read-only plan or the transactional move succeeded."""
        return self.outcome in {"planned", "moved", "no_source_objects"}


def _revision_relations(revisions: tuple[str, ...]) -> set[str]:
    if revisions in {(), ("0001_postgresql",), ("0002_quality_findings",)}:
        return {*SHERIFF_TABLES, VERSION_TABLE, CURRENT_VIEW}
    required = set(KINDS)
    if revisions and revisions[0] < "0011_blob_sync":
        required.difference_update(("sheriff_http_validators", "sheriff_sync_reports"))
    if revisions and revisions[0] < "0010_sheriff_sync":
        required.discard("sheriff_sync_publications")
    if revisions and revisions[0] <= "0008_market_statistics":
        required.difference_update(("rolling_market_runs", "rolling_market_metrics"))
    if revisions in {
        ("0003_assessment_architecture",),
        ("0004_enrichment",),
        ("0005_transactions",),
        ("0006_transaction_ingestion",),
        ("0007_sale_notice",),
    }:
        required.difference_update(
            ("market_statistic_runs", "market_quarterly_statistics")
        )
    if revisions in {("0003_assessment_architecture",), ("0004_enrichment",)}:
        required.difference_update((*TRANSACTION_TABLES, *TRANSACTION_VIEWS))
    if revisions == ("0003_assessment_architecture",):
        required.remove("historical_enriched_sale_properties")
    return required


def _inventory(connection: Connection, schema: str) -> list[Relation]:
    rows = connection.execute(
        text("""
        WITH managed AS (
            SELECT c.oid FROM pg_catalog.pg_class c
            JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
            WHERE n.nspname = :schema AND c.relname = ANY(:names)
        ), related AS (
            SELECT oid FROM managed
            UNION
            SELECT i.indexrelid FROM pg_catalog.pg_index i WHERE i.indrelid IN (SELECT oid FROM managed)
            UNION
            SELECT d.objid FROM pg_catalog.pg_depend d
            JOIN pg_catalog.pg_class s ON s.oid = d.objid AND s.relkind = 'S'
            WHERE d.refobjid IN (SELECT oid FROM managed)
              AND d.classid = 'pg_catalog.pg_class'::regclass AND d.refclassid = 'pg_catalog.pg_class'::regclass
              AND d.refobjsubid > 0 AND d.deptype IN ('a', 'i')
        )
        SELECT c.oid, c.relname AS name, c.relkind AS kind, n.nspname AS namespace,
               pg_has_role(c.relowner, 'USAGE') AS owned
        FROM related r JOIN pg_catalog.pg_class c ON c.oid = r.oid
        JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
        ORDER BY c.relname
    """),
        {
            "schema": schema,
            "names": list(
                _revision_relations(revision_status(connection, schema).current)
            ),
        },
    ).mappings()
    return [Relation.model_validate(row) for row in rows]


def _counts(
    connection: Connection, schema: str, main: dict[str, Relation]
) -> dict[str, int]:
    return {
        name: connection.execute(
            text(
                f"SELECT count(*) FROM {qualified_relation(connection.dialect, schema, name)}"
            )
        ).scalar_one()
        for name in main
    }


def _constraints(
    connection: Connection, ids: list[int], schema: str
) -> list[tuple[object, ...]]:
    rows = connection.execute(
        text("""
        SELECT c.oid, c.conname, c.contype, c.conrelid, c.confrelid, c.convalidated
        FROM pg_catalog.pg_constraint c
        JOIN pg_catalog.pg_namespace n ON n.oid = c.connamespace
        WHERE c.conrelid = ANY(:ids) AND n.nspname = :schema ORDER BY c.oid
    """),
        {"ids": ids, "schema": schema},
    )
    return [tuple(row) for row in rows]


def _verify_view_dependencies(
    connection: Connection, main: dict[str, Relation]
) -> None:
    refs = set(
        connection.execute(
            text("""
        SELECT DISTINCT d.refobjid FROM pg_catalog.pg_depend d
        JOIN pg_catalog.pg_rewrite r ON r.oid = d.objid
        WHERE r.ev_class = :view AND d.classid = 'pg_catalog.pg_rewrite'::regclass
          AND d.refclassid = 'pg_catalog.pg_class'::regclass AND d.refobjid <> :view
    """),
            {"view": main[CURRENT_VIEW].oid},
        ).scalars()
    )
    if refs != {main["source_documents"].oid, main["sale_records"].oid}:
        raise DatabaseError(
            "The current_sale_records view does not reference the application tables in the source schema."
        )


def _conflicts(
    connection: Connection, target: str, objects: list[Relation]
) -> list[str]:
    existing = connection.execute(
        text("""
        SELECT c.relname, c.relkind::text FROM pg_catalog.pg_class c
        JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname = :schema AND c.relname = ANY(:names)
        UNION
        SELECT t.typname, 'type'::text FROM pg_catalog.pg_type t
        JOIN pg_catalog.pg_namespace n ON n.oid = t.typnamespace
        WHERE n.nspname = :schema AND t.typname = ANY(:type_names) AND t.typrelid = 0
        ORDER BY 1, 2
    """),
        {
            "schema": target,
            "names": [obj.name for obj in objects],
            "type_names": [obj.name for obj in objects if obj.kind in {"r", "p", "v"}],
        },
    )
    return [
        f"Destination schema {target!r} already contains {RELATION_TYPES.get(kind, kind)} {name!r}."
        for name, kind in existing
    ]


def _plan(
    connection: Connection, report: MoveReport, objects: list[Relation]
) -> dict[str, Relation]:
    source, target = report.from_schema, report.to_schema
    main = {obj.name: obj for obj in objects if obj.name in KINDS}
    revisions = revision_status(connection, source).current
    required = _revision_relations(revisions)
    missing = sorted(required - main.keys())
    wrong = sorted(name for name, obj in main.items() if obj.kind != KINDS[name])
    if missing or wrong:
        raise DatabaseError(
            f"Source schema {source!r} is incomplete or has unexpected object types. Missing: {missing}. Unexpected: {wrong}."
        )
    report.objects = {
        obj.name: RELATION_TYPES.get(obj.kind, obj.kind) for obj in objects
    }
    report.conflicts.extend(_conflicts(connection, target, objects))
    if "parcel_match_history" in main:
        function_name = "assessment_parcel_audit"
        target_function = qualified_relation(connection.dialect, target, function_name)
        if connection.scalar(
            text("SELECT to_regprocedure(:signature)"),
            {"signature": target_function + "()"},
        ):
            report.conflicts.append(
                f"Destination schema {target!r} already contains {function_name}()."
            )
        source_function = qualified_relation(connection.dialect, source, function_name)
        if not connection.scalar(
            text(
                "SELECT EXISTS (SELECT 1 FROM pg_trigger WHERE tgrelid=:oid AND tgname='immutable_decisions' AND tgfoid=to_regprocedure(:signature))"
            ),
            {
                "oid": main["parcel_match_history"].oid,
                "signature": source_function + "()",
            },
        ):
            raise DatabaseError(
                "The assessment audit function does not belong to the expected source trigger."
            )
        report.objects[function_name] = "trigger function"
    if report.conflicts:
        return main
    report.revisions = revision_status(connection, source).current
    if not report.revisions:
        raise DatabaseError(
            "The source must have existing sheriff Alembic migration history."
        )
    _verify_view_dependencies(connection, main)
    report.creates_schema = not inspect(connection).has_schema(target)
    qualified_permission = (
        text("SELECT has_database_privilege(current_database(), 'CREATE')")
        if report.creates_schema
        else text(
            "SELECT has_schema_privilege(:schema, 'USAGE') AND has_schema_privilege(:schema, 'CREATE')"
        )
    )
    if not connection.scalar(qualified_permission, {"schema": target}):
        raise DatabaseError(
            f"The role lacks permission to create objects in destination schema {target!r}."
        )
    not_owned = sorted(name for name, obj in main.items() if not obj.owned)
    if not_owned:
        raise DatabaseError(
            f"The current role does not own these source objects: {not_owned}."
        )
    return main


def _move(
    connection: Connection,
    report: MoveReport,
    objects: list[Relation],
    main: dict[str, Relation],
) -> None:
    source, target = report.from_schema, report.to_schema
    if report.creates_schema:
        connection.execute(CreateSchema(target))
    schema_sql = connection.dialect.identifier_preparer.quote_identifier(target)
    table_oids = [main[name].oid for name in TABLES if name in main]
    constraints = _constraints(connection, table_oids, source)
    for name in main:
        original = qualified_relation(connection.dialect, source, name)
        kind_sql = "VIEW" if name in APP_VIEWS else "TABLE"
        connection.execute(text(f"ALTER {kind_sql} {original} SET SCHEMA {schema_sql}"))
    if "parcel_match_history" in main:
        function = qualified_relation(
            connection.dialect, source, "assessment_parcel_audit"
        )
        connection.execute(text(f"ALTER FUNCTION {function}() SET SCHEMA {schema_sql}"))
    actual = {obj.oid: obj for obj in _inventory(connection, target)}
    if set(actual) != {obj.oid for obj in objects} or any(
        obj.namespace != target for obj in actual.values()
    ):
        raise DatabaseError(
            "Catalog verification failed for the moved relations, indexes or identity sequences."
        )
    if (
        _inventory(connection, source)
        or _constraints(connection, table_oids, target) != constraints
    ):
        raise DatabaseError(
            "Catalog verification failed for the original schema or moved constraints."
        )
    if revision_status(connection).current != report.revisions:
        raise DatabaseError("Alembic history changed during the schema move.")
    report.destination_counts = _counts(connection, target, main)
    if report.destination_counts != report.source_counts:
        raise DatabaseError("Row counts changed during the schema move.")
    issues = integrity_issues(connection)
    if issues:
        report.diagnostics.extend(issues)
        raise DatabaseError(
            "Application integrity verification failed after the schema move."
        )


def migrate_schema(
    connection: Connection, source_schema: str, *, dry_run: bool
) -> MoveReport:
    """Check or move the application objects in a single PostgreSQL transaction."""
    start = perf_counter()
    source, target = postgres_schema(source_schema), configured_schema(connection)
    report = MoveReport(from_schema=source, to_schema=target, dry_run=dry_run)
    try:
        if source == target:
            raise DatabaseError(
                "The source and configured destination schemas must be different."
            )
        with exclusive_run(connection, source, target), connection.begin():
            if dry_run:
                connection.execute(
                    text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
                )
            objects = _inventory(connection, source)
            if not objects:
                report.outcome = "no_source_objects"
                report.diagnostics.append(
                    "No recognized application objects exist in the source schema."
                )
                return report
            main = _plan(connection, report, objects)
            if report.conflicts:
                report.outcome = "conflict"
                return report
            if not dry_run:
                names = ", ".join(
                    qualified_relation(connection.dialect, source, name)
                    for name in TABLES
                    if name in main
                )
                connection.execute(text(f"LOCK TABLE {names} IN ACCESS EXCLUSIVE MODE"))
                if _inventory(connection, source) != objects:
                    raise DatabaseError(
                        "The source catalog changed while waiting for locks. Retry the move."
                    )
            report.source_counts = _counts(connection, source, main)
            if not dry_run:
                _move(connection, report, objects, main)
        report.outcome = "planned" if dry_run else "moved"
    except (DatabaseError, SQLAlchemyError) as exc:
        report.diagnostics.append(
            str(
                database_error("PostgreSQL schema move failed and was rolled back", exc)
            )
            if isinstance(exc, SQLAlchemyError)
            else str(exc)
        )
    finally:
        report.execution_duration_seconds = round(perf_counter() - start, 3)
    return report
