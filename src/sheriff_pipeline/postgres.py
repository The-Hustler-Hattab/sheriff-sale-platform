"""PostgreSQL connection, schema isolation and Alembic lifecycle controls."""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass

from alembic import command
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from alembic.util import CommandError
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import URL, Connection, Dialect, Engine
from sqlalchemy.exc import DBAPIError, SQLAlchemyError
from sqlalchemy.schema import CreateSchema

from sheriff_pipeline.settings import postgres_schema

SHERIFF_TABLES = (
    "source_documents",
    "sale_records",
    "sale_properties",
    "quarantine_records",
)
CURRENT_VIEW = "current_sale_records"
ASSESSMENT_TABLES = (
    "assessment_source_documents",
    "properties",
    "property_assessments",
    "assessment_observations",
    "sale_property_parcels",
    "parcel_match_history",
)
TRANSACTION_TABLES = (
    "transaction_sources",
    "property_transactions",
    "transaction_source_rows",
    "transaction_parcels",
    "transaction_classifications",
)
TRANSACTION_VIEWS = (
    "current_property_transactions",
    "market_transaction_candidates",
    "property_transaction_history",
    "transaction_review_queue",
    "multiparcel_transactions",
)
APP_TABLES = (
    *SHERIFF_TABLES,
    *ASSESSMENT_TABLES,
    *TRANSACTION_TABLES,
    "market_statistic_runs",
    "market_quarterly_statistics",
    "rolling_market_runs",
    "rolling_market_metrics",
    "sheriff_sync_publications",
    "sheriff_http_validators",
    "sheriff_sync_reports",
)
ASSESSMENT_VIEWS = (
    "historical_enriched_sale_properties",
    "current_property_assessments",
    "current_enriched_sale_properties",
    "upcoming_enriched_sale_properties",
    "parcel_matches_requiring_review",
)
APP_VIEWS = (CURRENT_VIEW, *ASSESSMENT_VIEWS, *TRANSACTION_VIEWS)
VERSION_TABLE = "sheriff_alembic_version"
ADVISORY_NAMESPACE = 615_699_329


class DatabaseError(RuntimeError):
    """A database failure safe to report without a DSN or query arguments."""


class RunBusy(DatabaseError):
    """Another worker holds the shared schema lock."""


def database_error(stage: str, exc: SQLAlchemyError) -> DatabaseError:
    """Give a sanitized stage and SQLSTATE without formatting driver messages."""
    sqlstate: object = (
        getattr(exc.orig, "pgcode", None) if isinstance(exc, DBAPIError) else None
    )
    detail = (
        f" (SQLSTATE {sqlstate})"
        if isinstance(sqlstate, str) and len(sqlstate) == 5 and sqlstate.isalnum()
        else ""
    )
    return DatabaseError(f"{stage}{detail}.")


def create_database_engine(url: URL, schema: str) -> Engine:
    """Bind the explicit ORM schema to every connection in the pool."""
    if url.drivername != "postgresql+psycopg2":
        raise DatabaseError("The application requires PostgreSQL with psycopg2.")
    return create_engine(
        url,
        pool_size=2,
        max_overflow=0,
        pool_timeout=10,
        pool_pre_ping=True,
        hide_parameters=True,
        execution_options={"schema_translate_map": {None: postgres_schema(schema)}},
        connect_args={
            "connect_timeout": 5,
            "application_name": "sheriff-sale-pipeline",
        },
    )


def configured_schema(bind: Engine | Connection) -> str:
    """Read the explicit schema assigned to this PostgreSQL bind."""
    mapping = bind.get_execution_options().get("schema_translate_map")
    name: object = mapping.get(None) if mapping else None
    if not isinstance(name, str) or not name:
        raise DatabaseError(
            "The PostgreSQL connection requires an explicit POSTGRES_SCHEMA."
        )
    return name


def qualified_relation(dialect: Dialect, schema: str, name: str) -> str:
    """Render a fully qualified SQL identifier for use in a textual statement."""
    preparer = dialect.identifier_preparer
    return f"{preparer.quote_identifier(schema)}.{preparer.quote_identifier(name)}"


def application_relation(connection: Connection, name: str) -> str:
    """Qualify a relation in the engine's configured namespace."""
    return qualified_relation(connection.dialect, configured_schema(connection), name)


@contextmanager
def checked_connection(engine: Engine) -> Iterator[Connection]:
    """Verify PostgreSQL connectivity even when the configured schema is new."""
    configured_schema(engine)
    try:
        connection = engine.connect()
    except SQLAlchemyError as exc:
        raise database_error(
            "Could not connect to PostgreSQL using POSTGRES_URL. Check network, database, authentication, and TLS settings",
            exc,
        ) from None
    with connection:
        try:
            connection.execute(text("SELECT 1"))
            connection.commit()
        except SQLAlchemyError as exc:
            raise database_error(
                "PostgreSQL connection validation failed", exc
            ) from None
        yield connection


@contextmanager
def exclusive_run(connection: Connection, *schemas: str) -> Iterator[None]:
    """Hold session advisory locks for the participating schemas across commits."""
    names = sorted(set(schemas or (configured_schema(connection),)))
    lock_sql = text("SELECT pg_try_advisory_lock(:namespace, hashtext(:schema))")
    unlock_sql = text("SELECT pg_advisory_unlock(:namespace, hashtext(:schema))")
    acquired: list[str] = []
    try:
        for name in names:
            if not connection.scalar(
                lock_sql, {"namespace": ADVISORY_NAMESPACE, "schema": name}
            ):
                raise RunBusy(
                    f"Another ingestion or migration run is active in PostgreSQL schema {name!r}."
                )
            acquired.append(name)
        connection.commit()
        yield
    finally:
        try:
            connection.rollback()
            for name in reversed(acquired):
                connection.execute(
                    unlock_sql, {"namespace": ADVISORY_NAMESPACE, "schema": name}
                )
            connection.commit()
        except SQLAlchemyError:
            connection.invalidate()


def alembic_config() -> Config:
    """Resolve the packaged migration scripts without embedding a database URL."""
    config = Config()
    config.set_main_option("script_location", "sheriff_pipeline:migrations")
    return config


@dataclass(frozen=True)
class RevisionStatus:
    """Database revision, repository head and pending upgrades."""

    current: tuple[str, ...]
    latest: tuple[str, ...]
    pending: tuple[str, ...]


def revision_status(
    connection: Connection, schema: str | None = None
) -> RevisionStatus:
    """Read revisions in the explicitly selected schema."""
    name = schema if schema is not None else configured_schema(connection)
    script = ScriptDirectory.from_config(alembic_config())
    current = MigrationContext.configure(
        connection, opts={"version_table": VERSION_TABLE, "version_table_schema": name}
    ).get_current_heads()
    latest = tuple(script.get_heads())
    try:
        pending = (
            tuple(
                item.revision
                for item in reversed(list(script.iterate_revisions(latest, current)))
            )
            if current != latest
            else ()
        )
    except CommandError:
        raise DatabaseError(
            "The database schema has an Alembic revision unknown to this application."
        ) from None
    return RevisionStatus(current, latest, pending)


def require_schema(connection: Connection) -> None:
    """Require the packaged revision and relations in the configured namespace."""
    schema = configured_schema(connection)
    status = revision_status(connection)
    if status.current != status.latest:
        raise DatabaseError(
            "PostgreSQL schema is out of date. Run sheriff-pipeline db upgrade before ingestion."
        )
    inspector = inspect(connection)
    if not set(APP_TABLES) <= set(inspector.get_table_names(schema=schema)) or not set(
        APP_VIEWS
    ) <= set(inspector.get_view_names(schema=schema)):
        raise DatabaseError(
            f"PostgreSQL schema {schema!r} is missing required application tables or views."
        )


def legacy_schemas(connection: Connection) -> dict[str, list[str]]:
    """Find known application relation names in other schemas through the catalog."""
    rows = connection.execute(
        text("""
        SELECT n.nspname, c.relname FROM pg_catalog.pg_class c
        JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname <> :schema AND n.nspname NOT LIKE 'pg\\_%'
          AND n.nspname <> 'information_schema' AND c.relname = ANY(:names)
          AND c.relkind IN ('r', 'p', 'v', 'm', 'f')
        ORDER BY n.nspname, c.relname
    """),
        {
            "schema": configured_schema(connection),
            "names": [*APP_TABLES, *APP_VIEWS, VERSION_TABLE],
        },
    )
    candidates: dict[str, list[str]] = {}
    for name, relation in rows:
        candidates.setdefault(name, []).append(relation)
    # The dedicated Alembic table or the core source/sale pair identify this app.
    return {
        name: objects
        for name, objects in candidates.items()
        if VERSION_TABLE in objects
        or {"source_documents", "sale_records"} <= set(objects)
    }


def prepare_upgrade(connection: Connection) -> None:
    """Create the configured namespace and guard against duplicating legacy data."""
    schema = configured_schema(connection)
    inspector = inspect(connection)
    current = revision_status(connection)
    if not current.current:
        for name, objects in legacy_schemas(connection).items():
            for relation in APP_TABLES:
                if relation not in objects:
                    continue
                qualified = qualified_relation(connection.dialect, name, relation)
                try:
                    with connection.begin_nested():
                        has_rows = connection.scalar(
                            text(f"SELECT EXISTS (SELECT 1 FROM {qualified})")
                        )
                except SQLAlchemyError:
                    raise DatabaseError(
                        f"Could not check existing application objects in schema {name!r}. Review db check and db migrate-schema."
                    ) from None
                if has_rows:
                    raise DatabaseError(
                        f"Application data already exists in PostgreSQL schema {name!r}. Run db migrate-schema --from-schema before upgrading the new schema."
                    )
    if not inspector.has_schema(schema):
        connection.execute(CreateSchema(schema, if_not_exists=True))


def upgrade_schema(connection: Connection) -> None:
    """Apply packaged Alembic migrations while holding the application lock."""
    with exclusive_run(connection):
        config = alembic_config()
        config.attributes["connection"] = connection
        config.attributes["prepare_upgrade"] = True
        try:
            command.upgrade(config, "head")
        except SQLAlchemyError as exc:
            raise database_error(
                "Alembic upgrade failed. Check schema ownership, permissions, and existing object names",
                exc,
            ) from None
        except CommandError:
            raise DatabaseError(
                "Alembic could not upgrade the configured schema. Check its revision with db status."
            ) from None
