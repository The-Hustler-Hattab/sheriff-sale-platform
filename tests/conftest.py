"""Disposable PostgreSQL schemas for tests that exercise real database behavior."""

import os
from collections.abc import Callable, Iterator
from uuid import uuid4

import pytest
from sqlalchemy.engine import URL, Engine
from sqlalchemy.schema import DropSchema

from sheriff_pipeline.database import Database
from sheriff_pipeline.postgres import (
    checked_connection,
    configured_schema,
    create_database_engine,
    upgrade_schema,
)
from sheriff_pipeline.settings import ConfigurationError, load_settings, postgres_url


def _target(url: URL) -> tuple[str | None, int, str | None]:
    return url.host.casefold() if url.host else None, url.port or 5432, url.database


@pytest.fixture
def schema_engines() -> Iterator[Callable[[], Engine]]:
    """Bind randomized, hyphenated namespaces through TEST_POSTGRES_URL only."""
    configured = os.getenv("TEST_POSTGRES_URL")
    if not configured:
        pytest.skip("Set TEST_POSTGRES_URL to a disposable PostgreSQL database.")
    isolated = postgres_url(configured)
    try:
        production = load_settings().database_url()
    except ConfigurationError:
        production = None
    if production is not None and _target(production) == _target(isolated):
        pytest.fail(
            "TEST_POSTGRES_URL must point to a separate database from POSTGRES_URL."
        )

    engines: list[Engine] = []

    def new() -> Engine:
        engine = create_database_engine(isolated, f"sheriff-test-{uuid4().hex}")
        engines.append(engine)
        return engine

    try:
        yield new
    finally:
        if engines:
            with engines[0].begin() as connection:
                for engine in engines:
                    connection.execute(
                        DropSchema(
                            configured_schema(engine), cascade=True, if_exists=True
                        )
                    )
        for engine in engines:
            engine.dispose()


@pytest.fixture
def postgres_engine(schema_engines: Callable[[], Engine]) -> Engine:
    """Return an engine with a new application schema name."""
    return schema_engines()


@pytest.fixture
def postgres_database(postgres_engine: Engine) -> Database:
    """Return a repository after installing the packaged migration."""
    with checked_connection(postgres_engine) as connection:
        upgrade_schema(connection)
    return Database(postgres_engine)
