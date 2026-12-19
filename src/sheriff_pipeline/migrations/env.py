"""Alembic environment shared by the application and the Alembic CLI."""

from alembic import command, context
from alembic.runtime.environment import NameFilterParentNames, NameFilterType
from alembic.util import CommandError
from sqlalchemy import MetaData
from sqlalchemy.engine import Connection
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.schema import CreateSchema

from sheriff_pipeline.assessments import models
from sheriff_pipeline.postgres import (
    VERSION_TABLE,
    DatabaseError,
    checked_connection,
    configured_schema,
    create_database_engine,
    database_error,
    exclusive_run,
    prepare_upgrade,
)
from sheriff_pipeline.settings import ConfigurationError, load_settings
from sheriff_pipeline.transactions import models as transaction_models


def _upgrade_requested() -> bool:
    if context.config.attributes.get("prepare_upgrade") is True:
        return True
    cli_command: object = getattr(context.config.cmd_opts, "cmd", None)
    return (
        isinstance(cli_command, tuple)
        and bool(cli_command)
        and cli_command[0] is command.upgrade
    )


def _run(connection: Connection) -> None:
    assert (
        transaction_models.PropertyTransaction.metadata
        is models.PropertyAssessment.metadata
    )
    schema = configured_schema(connection)
    default_schema = connection.dialect.default_schema_name
    metadata = MetaData(schema=schema)
    for table in models.PropertyAssessment.metadata.sorted_tables:
        table.to_metadata(metadata, schema=schema)

    def include_name(
        name: str | None, type_: NameFilterType, parent_names: NameFilterParentNames
    ) -> bool:
        if type_ == "schema":
            return (name or default_schema) == schema
        if type_ == "table":
            return (
                parent_names.get("schema_name") or default_schema
            ) == schema and f"{schema}.{name}" in metadata.tables
        return True

    with connection.begin():
        if _upgrade_requested():
            prepare_upgrade(connection)
        context.configure(
            connection=connection,
            target_metadata=metadata,
            version_table=VERSION_TABLE,
            version_table_schema=schema,
            include_schemas=True,
            include_name=include_name,
        )
        with context.begin_transaction():
            context.run_migrations()


def _online() -> None:
    supplied: object = context.config.attributes.get("connection")
    if isinstance(supplied, Connection):
        _run(supplied)
        return
    try:
        settings = load_settings()
        engine = create_database_engine(
            settings.database_url(), settings.database_schema()
        )
        try:
            with checked_connection(engine) as connection, exclusive_run(connection):
                _run(connection)
        finally:
            engine.dispose()
    except (ConfigurationError, DatabaseError) as exc:
        raise CommandError(str(exc)) from None
    except SQLAlchemyError as exc:
        raise CommandError(
            str(database_error("Alembic failed to apply the migration", exc))
        ) from None


if context.is_offline_mode():
    try:
        schema = load_settings().database_schema()
    except ConfigurationError as exc:
        raise CommandError(str(exc)) from None
    context.configure(
        dialect_name="postgresql",
        literal_binds=True,
        version_table=VERSION_TABLE,
        version_table_schema=schema,
    )
    with context.begin_transaction():
        if _upgrade_requested():
            context.execute(CreateSchema(schema, if_not_exists=True))
        context.run_migrations()
else:
    _online()
