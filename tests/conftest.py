"""Disposable PostgreSQL schemas for tests that exercise real database behavior."""

import os
import sqlite3
from collections.abc import Callable, Iterator
from pathlib import Path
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


@pytest.fixture
def original_sqlite(tmp_path: Path) -> Path:
    """Seed a Phase 1 file with a current snapshot, revision and quarantine."""
    path = tmp_path / "legacy.sqlite3"
    with sqlite3.connect(path) as connection:
        connection.executescript("""
            PRAGMA foreign_keys = ON;
            CREATE TABLE source_documents (
              id INTEGER PRIMARY KEY, source_url TEXT, original_filename TEXT, document_type TEXT,
              sale_date DATE, published_at DATETIME, downloaded_at DATETIME, content_hash TEXT,
              file_size_bytes INTEGER, page_count INTEGER, storage_path TEXT, processing_status TEXT,
              parser_version TEXT, records_extracted INTEGER, error_message TEXT, created_at DATETIME,
              updated_at DATETIME, last_seen_at DATETIME, is_current BOOLEAN
            );
            CREATE TABLE sale_records (
              id INTEGER PRIMARY KEY, source_document_id INTEGER REFERENCES source_documents,
              source_page_number INTEGER, source_end_page_number INTEGER, sale_number TEXT,
              case_number TEXT, sale_date DATE, sale_type TEXT, sale_type_original TEXT, sale_status TEXT,
              sale_status_original TEXT, postponed_to_date DATE, cost_and_tax_bid NUMERIC, number_of_tracts INTEGER,
              sale_price NUMERIC, comments TEXT
            );
            CREATE TABLE sale_properties (
              id INTEGER PRIMARY KEY, sale_record_id INTEGER REFERENCES sale_records ON DELETE CASCADE,
              property_address TEXT, city TEXT, state TEXT, zip_code TEXT, municipality TEXT, parcel_ids JSON
            );
            CREATE TABLE quarantine_records (
              id INTEGER PRIMARY KEY, source_document_id INTEGER REFERENCES source_documents,
              source_page_number INTEGER, record_index INTEGER, reason TEXT, payload TEXT,
              parser_version TEXT, blocking BOOLEAN, created_at DATETIME, resolved_at DATETIME
            );
            CREATE VIEW current_sale_records AS
              SELECT r.* FROM sale_records r JOIN source_documents d ON d.id = r.source_document_id
              WHERE d.is_current = 1;
        """)
        stamp = "2027-01-02 07:15:16.123456"
        for doc_id, current, sha in ((17, 0, "a" * 64), (22, 1, "b" * 64)):
            connection.execute(
                "INSERT INTO source_documents VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    doc_id,
                    "https://example.com/list.pdf",
                    "list.pdf",
                    "LISTINGS",
                    "2027-01-04",
                    stamp,
                    stamp,
                    sha,
                    500,
                    3,
                    f"raw/{sha}.pdf",
                    "PROCESSED",
                    "1.0.0",
                    1,
                    None,
                    stamp,
                    stamp,
                    stamp,
                    current,
                ),
            )
        for row_id, document, status in ((100, 17, "ACTIVE"), (200, 22, "COMPLETED")):
            connection.execute(
                "INSERT INTO sale_records VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    row_id,
                    document,
                    2,
                    3,
                    "55DEC19",
                    "GD-16-010596",
                    "2027-01-04",
                    "TAX_LIEN",
                    "Tax lien",
                    status,
                    status.title(),
                    None,
                    "123456789012.34",
                    3,
                    "9500.10",
                    "Original text",
                ),
            )
            connection.execute(
                "INSERT INTO sale_properties VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    row_id + 1,
                    row_id,
                    "6 MICHIGAN RD",
                    "PITTSBURGH",
                    "PA",
                    "15235",
                    "Penn Hills",
                    '["001-X-2", "230-K-12"]',
                ),
            )
        connection.execute(
            "INSERT INTO quarantine_records VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                51,
                17,
                2,
                1,
                "Prior finding",
                '{"field":"note"}',
                "1.0.0",
                1,
                stamp,
                stamp,
            ),
        )
    return path
