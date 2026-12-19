"""Credential-safe PostgreSQL management commands for the batch pipeline."""

import json
from dataclasses import asdict
from pathlib import Path

from sqlalchemy import inspect, text
from sqlalchemy.engine import Connection
from sqlalchemy.exc import SQLAlchemyError

from sheriff_pipeline.database import integrity_issues
from sheriff_pipeline.postgres import (
    APP_TABLES,
    APP_VIEWS,
    ASSESSMENT_TABLES,
    TRANSACTION_TABLES,
    VERSION_TABLE,
    DatabaseError,
    application_relation,
    checked_connection,
    configured_schema,
    create_database_engine,
    database_error,
    legacy_schemas,
    require_schema,
    revision_status,
    upgrade_schema,
)
from sheriff_pipeline.reports import publish_report
from sheriff_pipeline.schema_move import migrate_schema
from sheriff_pipeline.settings import ConfigurationError, Settings
from sheriff_pipeline.sqlite_import import MigrationReport, migrate_sqlite

REQUIRED_PRIVILEGES = {
    "source_documents": ("SELECT", "INSERT", "UPDATE"),
    "sale_records": ("SELECT", "INSERT", "UPDATE", "DELETE"),
    "sale_properties": ("SELECT", "INSERT", "DELETE"),
    "quarantine_records": ("SELECT", "INSERT", "UPDATE"),
}


def _print(payload: dict[str, object]) -> None:
    print(json.dumps(payload, indent=2))


def _database_check(connection: Connection) -> bool:
    schema = configured_schema(connection)
    identity = (
        connection.execute(
            text("""
        SELECT current_database() AS database, current_user AS username,
               current_setting('server_version') AS postgres_version,
               s.oid IS NOT NULL AS schema_exists, pg_get_userbyid(s.nspowner) AS schema_owner,
               has_schema_privilege(s.oid, 'USAGE') AS schema_usage,
               has_schema_privilege(s.oid, 'CREATE') AS schema_create,
               has_database_privilege(current_database(), 'CREATE') AS database_create
        FROM (SELECT 1) probe LEFT JOIN pg_catalog.pg_namespace s ON s.nspname = :schema
    """),
            {"schema": schema},
        )
        .mappings()
        .one()
    )
    inspector = inspect(connection)
    tables = sorted(inspector.get_table_names(schema=schema))
    views = sorted(inspector.get_view_names(schema=schema))
    missing: list[str] = []
    import_missing: list[str] = []
    for name, privileges in REQUIRED_PRIVILEGES.items():
        if name not in tables or not identity["schema_usage"]:
            continue
        for privilege in privileges:
            if not connection.scalar(
                text("""
                SELECT has_table_privilege(
                    :name, :privilege
                )
            """),
                {
                    "name": application_relation(connection, name),
                    "privilege": privilege,
                },
            ):
                missing.append(f"{name} {privilege}")
        access = connection.execute(
            text("""
            WITH identity_sequence AS (
                SELECT pg_get_serial_sequence(
                    :name, 'id'
                )::regclass AS oid
            )
            SELECT has_sequence_privilege(s.oid, 'USAGE'), pg_has_role(t.relowner, 'USAGE')
            FROM identity_sequence s
            JOIN pg_class t ON t.oid = to_regclass(
                :name
            )
        """),
            {"name": application_relation(connection, name)},
        ).one()
        if not access[0]:
            missing.append(f"{name} identity sequence USAGE")
        if not access[1]:
            import_missing.append(f"{name} ownership for transactional identity reset")
    if identity["schema_usage"]:
        for name in (*ASSESSMENT_TABLES, *TRANSACTION_TABLES, *APP_VIEWS):
            if name in tables or name in views:
                if not connection.scalar(
                    text("SELECT has_table_privilege(:name, 'SELECT')"),
                    {"name": application_relation(connection, name)},
                ):
                    missing.append(f"{name} SELECT")
    complete = set(APP_TABLES) <= set(tables) and set(APP_VIEWS) <= set(views)
    current_revision: tuple[str, ...] | None = ()
    if not identity["schema_exists"]:
        if not identity["database_create"]:
            missing.append("database CREATE to initialize the configured schema")
    else:
        if not complete and not identity["schema_create"]:
            missing.append("schema CREATE for initial Alembic upgrade")
        if not identity["schema_usage"]:
            missing.append("schema USAGE")
        if VERSION_TABLE in tables:
            can_read_version = identity["schema_usage"] and connection.scalar(
                text("SELECT has_table_privilege(:name, 'SELECT')"),
                {"name": application_relation(connection, VERSION_TABLE)},
            )
            if can_read_version:
                current_revision = revision_status(connection).current
            else:
                current_revision = None
                missing.append(f"{VERSION_TABLE} SELECT")
    _print(
        {
            **dict(identity),
            "connected": True,
            "configured_schema": schema,
            "current_revision": current_revision,
            "legacy_schema_candidates": legacy_schemas(connection),
            "tables": tables,
            "views": views,
            "missing_required_permissions": missing,
            "missing_import_permissions": import_missing,
            "application_objects_present": complete,
        }
    )
    return not missing


def _status(connection: Connection) -> None:
    revision = revision_status(connection)
    schema = configured_schema(connection)
    tables = inspect(connection).get_table_names(schema=schema)
    views = inspect(connection).get_view_names(schema=schema)
    names = [name for name in APP_TABLES if name in tables]
    names.extend(name for name in APP_VIEWS if name in views)
    counts = {
        name: connection.scalar(
            text(f"SELECT count(*) FROM {application_relation(connection, name)}")
        )
        for name in names
    }
    _print(
        {
            "configured_schema": schema,
            "current_revision": revision.current,
            "latest_revision": revision.latest,
            "pending_migrations": revision.pending,
            "application_tables": [name for name in APP_TABLES if name in tables],
            "record_counts": counts,
        }
    )


def _assessment_issues(connection: Connection) -> list[str]:
    """Check membership coverage and the latest decision without changing data."""
    sources = application_relation(connection, "assessment_source_documents")
    members = application_relation(connection, "assessment_observations")
    versions = application_relation(connection, "property_assessments")
    occurrences = application_relation(connection, "sale_property_parcels")
    history = application_relation(connection, "parcel_match_history")
    errors: list[str] = []
    if connection.scalar(
        text(f"""
        SELECT EXISTS (SELECT 1 FROM {members} m JOIN {sources} s
          ON s.id=m.assessment_source_document_id WHERE NOT EXISTS (
            SELECT 1 FROM {versions} v WHERE v.property_id=m.property_id
              AND v.observed_from <= s.assessment_as_of_date
              AND (v.observed_until IS NULL OR s.assessment_as_of_date < v.observed_until)))
    """)
    ):
        errors.append(
            "Assessment source membership has no version covering its observation date"
        )
    if connection.scalar(
        text(f"""
        SELECT EXISTS (SELECT 1 FROM {occurrences} o LEFT JOIN LATERAL (
            SELECT h.* FROM {history} h WHERE h.sale_property_parcel_id=o.id ORDER BY h.id DESC LIMIT 1
        ) last_event ON true WHERE last_event.id IS NULL OR
        (o.match_status, o.match_method, o.property_id) IS DISTINCT FROM
        (last_event.new_match_status, last_event.new_match_method, last_event.new_property_id))
    """)
    ):
        errors.append("A sheriff parcel decision differs from its latest audit event")
    return errors


def run_database_command(
    settings: Settings,
    command: str,
    data_dir: Path,
    *,
    source: Path | None = None,
    from_schema: str | None = None,
    dry_run: bool = False,
) -> int:
    """Execute PostgreSQL administration using the same configuration as ingestion."""
    schema = settings.database_schema()
    source_path = (source or data_dir / "sheriff-sales.sqlite3").resolve()
    if command == "migrate-sqlite" and not source_path.is_file():
        report = migrate_sqlite(source_path, None, dry_run=dry_run)
        publish_report(data_dir, report, prefix="migration-")
        return int(not report.ok)
    engine = None
    try:
        engine = create_database_engine(settings.database_url(), schema)
        with checked_connection(engine) as connection:
            if command == "check":
                return int(not _database_check(connection))
            if command == "status":
                _status(connection)
            elif command == "upgrade":
                upgrade_schema(connection)
                _print(asdict(revision_status(connection)))
            elif command == "validate":
                require_schema(connection)
                issues = integrity_issues(connection) + _assessment_issues(connection)
                _print(
                    {"validation": "failed" if issues else "passed", "issues": issues}
                )
                return int(bool(issues))
            elif command == "migrate-schema":
                if from_schema is None:
                    raise DatabaseError("Specify the source with --from-schema.")
                move = migrate_schema(connection, from_schema, dry_run=dry_run)
                print(move.model_dump_json(indent=2))
                return int(not move.ok)
            elif command == "migrate-sqlite":
                report = migrate_sqlite(source_path, connection, dry_run=dry_run)
                publish_report(data_dir, report, prefix="migration-")
                return int(not report.ok)
    except (ConfigurationError, DatabaseError, SQLAlchemyError) as exc:
        message = (
            str(database_error("PostgreSQL command failed", exc))
            if isinstance(exc, SQLAlchemyError)
            else str(exc)
        )
        if command != "migrate-sqlite":
            raise DatabaseError(message) from None
        report = MigrationReport(
            source=str(source_path),
            dry_run=dry_run,
            validation="failed",
            diagnostics=[message],
        )
        publish_report(data_dir, report, prefix="migration-")
        return 1
    finally:
        if engine is not None:
            engine.dispose()
    return 0
