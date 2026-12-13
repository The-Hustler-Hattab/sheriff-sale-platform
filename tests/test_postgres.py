"""PostgreSQL schema, migration, and concurrency regression tests."""

import sqlite3
from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest
from alembic import command as alembic_command
from pydantic import SecretStr
from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.schema import CreateSchema

from sheriff_pipeline.cli import main
from sheriff_pipeline.database import Database
from sheriff_pipeline.domain import Candidate, DocumentType, ProcessingStatus
from sheriff_pipeline.postgres import (
    APP_TABLES,
    CURRENT_VIEW,
    VERSION_TABLE,
    DatabaseError,
    alembic_config,
    application_relation,
    checked_connection,
    configured_schema,
    create_database_engine,
    exclusive_run,
    require_schema,
    revision_status,
    upgrade_schema,
)
from sheriff_pipeline.schema_move import migrate_schema
from sheriff_pipeline.settings import ConfigurationError, Settings, postgres_url
from sheriff_pipeline.sqlite_import import migrate_sqlite

MARKED = pytest.mark.postgres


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


@MARKED
def test_schema_initialization_and_compatibility(postgres_engine: Engine) -> None:
    """Upgrade in place and leave other schema objects available."""
    with checked_connection(postgres_engine) as connection:
        assert revision_status(connection).pending == (
            "0001_postgresql",
            "0002_quality_findings",
        )
        with pytest.raises(DatabaseError, match="db upgrade"):
            require_schema(connection)
        connection.execute(CreateSchema(configured_schema(connection)))
        connection.execute(
            text(
                f"CREATE TABLE {application_relation(connection, 'archived_notes')} (id integer PRIMARY KEY)"
            )
        )
        connection.execute(
            text(
                f"INSERT INTO {application_relation(connection, 'archived_notes')} VALUES (20)"
            )
        )
        connection.commit()
        upgrade_schema(connection)
        upgrade_schema(connection)
        require_schema(connection)
        assert (
            connection.scalar(
                text(
                    f"SELECT id FROM {application_relation(connection, 'archived_notes')}"
                )
            )
            == 20
        )
        assert revision_status(connection).pending == ()
        inspector = inspect(connection)
        assert "current_sale_records" in inspector.get_view_names(
            schema=configured_schema(connection)
        )
        assert {"one_current_source", "one_current_auction_report"} <= {
            item["name"]
            for item in inspector.get_indexes(
                "source_documents", schema=configured_schema(connection)
            )
        }
        assert {
            item["name"]
            for item in inspector.get_check_constraints(
                "sale_records", schema=configured_schema(connection)
            )
        } >= {"ck_sale_pages", "ck_sale_amounts"}
        connection.commit()
        config = alembic_config()
        config.attributes["connection"] = connection
        # The unrelated notes table should not appear as an autogenerate removal.
        alembic_command.check(config)
        with pytest.raises(IntegrityError):
            connection.execute(
                text(
                    f"INSERT INTO {application_relation(connection, 'sale_properties')} (sale_record_id, parcel_ids) VALUES (99999, '[]')"
                )
            )
        connection.rollback()


@MARKED
def test_dry_run_import_retry_and_identity(
    original_sqlite: Path, postgres_database: Database
) -> None:
    """Validate counts, full values, historical membership and uniqueness on a retry."""
    original_bytes = original_sqlite.read_bytes()
    engine = postgres_database.engine
    with checked_connection(engine) as connection:
        dry = migrate_sqlite(original_sqlite, connection, dry_run=True)
        assert dry.ok, dry.diagnostics
        assert dry.matched_current_sales == 0
        assert [table.would_insert for table in dry.tables] == [2, 2, 2, 1]
        assert all(
            table.destination_count == table.inserted == 0 for table in dry.tables
        )
        first = migrate_sqlite(original_sqlite, connection, dry_run=False)
        assert first.ok, first.diagnostics
        assert first.matched_current_sales == first.source_current_sales == 1
        assert [table.inserted for table in first.tables] == [2, 2, 2, 1]
        retry = migrate_sqlite(original_sqlite, connection, dry_run=False)
        assert retry.ok, retry.diagnostics
        assert [table.skipped for table in retry.tables] == [2, 2, 2, 1]
        assert not any(table.inserted for table in retry.tables)
        current = connection.execute(
            text(
                f"SELECT id, sale_status FROM {application_relation(connection, 'current_sale_records')}"
            )
        ).one()
        assert tuple(current) == (200, "COMPLETED")
        assert connection.execute(
            text(
                f"SELECT id FROM {application_relation(connection, 'sale_records')} ORDER BY id"
            )
        ).scalars().all() == [100, 200]
        data = connection.execute(
            text(f"""
            SELECT r.cost_and_tax_bid, r.sale_price, p.parcel_ids, d.created_at
            FROM {application_relation(connection, "current_sale_records")} r JOIN {application_relation(connection, "sale_properties")} p ON p.sale_record_id = r.id
            JOIN {application_relation(connection, "source_documents")} d ON d.id = r.source_document_id
        """)
        ).one()
        assert tuple(data) == (
            Decimal("123456789012.34"),
            Decimal("9500.10"),
            ["001-X-2", "230-K-12"],
            datetime(2027, 1, 2, 7, 15, 16, 123456, tzinfo=UTC),
        )
        assert (
            connection.scalar(
                text(
                    f"SELECT payload FROM {application_relation(connection, 'quarantine_records')} WHERE id = 51"
                )
            )
            == '{"field":"note"}'
        )
    assert original_sqlite.read_bytes() == original_bytes
    assert postgres_database.integrity_issues() == []
    candidate = Candidate.model_validate({"url": "https://example.com/fresh.pdf"})
    newer = postgres_database.register(
        candidate, "c" * 64, 16, Path("raw/new.pdf"), datetime.now(UTC)
    )
    assert newer.id > 22


@MARKED
def test_conflict_by_logical_key_prevents_import(
    original_sqlite: Path,
    postgres_database: Database,
) -> None:
    """Reject differently numbered copies without overwriting unrelated rows."""
    candidate = Candidate.model_validate({"url": "https://example.com/list.pdf"})
    prior = postgres_database.register(
        candidate, "a" * 64, 1, Path("target.pdf"), datetime.now(UTC)
    )
    with checked_connection(postgres_database.engine) as connection:
        for dry_run in (True, False):
            conflict = migrate_sqlite(original_sqlite, connection, dry_run=dry_run)
            assert not conflict.ok
            assert conflict.tables[0].conflicts == 1
            assert all(table.inserted == 0 for table in conflict.tables)
        existing = connection.execute(
            text(
                f"SELECT id, storage_path FROM {application_relation(connection, 'source_documents')}"
            )
        ).one()
        assert tuple(existing) == (prior.id, "target.pdf")
        assert (
            connection.scalar(
                text(
                    f"SELECT count(*) FROM {application_relation(connection, 'sale_records')}"
                )
            )
            == 0
        )


@MARKED
def test_database_rejection_rolls_back_copied_tables(
    original_sqlite: Path,
    postgres_database: Database,
) -> None:
    """Rollback already copied sources if a later PostgreSQL insert fails."""
    with checked_connection(postgres_database.engine) as connection:
        connection.execute(
            text(
                f"ALTER TABLE {application_relation(connection, 'sale_records')} ADD CHECK (number_of_tracts <> 3)"
            )
        )
        connection.commit()
        report = migrate_sqlite(original_sqlite, connection, dry_run=False)
        assert not report.ok
        assert report.tables[0].validation == "rolled_back"
        assert report.tables[1].failed == 2
        assert (
            connection.scalar(
                text(
                    f"SELECT count(*) FROM {application_relation(connection, 'source_documents')}"
                )
            )
            == 0
        )
        assert (
            connection.scalar(
                text(
                    "SELECT pg_sequence_last_value(pg_get_serial_sequence(:table, 'id')::regclass)"
                ),
                {"table": application_relation(connection, "source_documents")},
            )
            is None
        )


@MARKED
def test_advisory_lock_blocks_concurrent_cli_ingestion(
    tmp_path: Path, postgres_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Hold a committed session lock and reject an overlapping command."""
    url = postgres_engine.url.render_as_string(hide_password=False)
    monkeypatch.setenv("POSTGRES_URL", url)
    monkeypatch.setenv("POSTGRES_SCHEMA", configured_schema(postgres_engine))
    with checked_connection(postgres_engine) as connection, exclusive_run(connection):
        connection.commit()
        assert main(["--data-dir", str(tmp_path), "ingest"]) == 1
        report = next((tmp_path / "reports").glob("*.json"))
        assert "Another ingestion or migration run is active" in report.read_text()
    with checked_connection(postgres_engine) as connection, exclusive_run(connection):
        assert connection.scalar(text("SELECT 1")) == 1


@MARKED
def test_postgresql_upsert_preserves_first_version(
    postgres_database: Database,
) -> None:
    """Retry a source hash without duplicating it or losing its first observation."""
    candidate = Candidate.model_validate(
        {"url": "https://example.com/list.pdf", "kind": DocumentType.LISTINGS}
    )
    first = datetime(2026, 12, 8, 12, tzinfo=UTC)
    second = datetime(2026, 12, 9, 12, tzinfo=UTC)
    db = postgres_database
    original = db.register(candidate, "a" * 64, 1, Path("original.pdf"), first)
    candidate.published_at = second
    observed = db.register(candidate, "a" * 64, 1, Path("duplicate.pdf"), second)
    assert observed.id == original.id
    assert observed.last_seen_at == observed.published_at == second
    assert observed.downloaded_at == first
    assert observed.storage_path == "original.pdf"
    assert observed.processing_status == ProcessingStatus.DOWNLOADED
    with checked_connection(db.engine) as connection:
        assert (
            connection.scalar(
                text(
                    f"SELECT count(*) FROM {application_relation(connection, 'source_documents')}"
                )
            )
            == 1
        )


def test_configuration_and_connection_errors_hide_password(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Prefer environment values and avoid printing connection secrets."""
    dotenv = tmp_path / ".env"
    file_url = "postgresql+psycopg2://reader:dotenv-secret@127.0.0.1:1/test_db"
    env_url = "postgresql+psycopg2://reader:env-secret@127.0.0.1:1/test_db"
    dotenv.write_text(f"POSTGRES_URL={file_url}\n")
    monkeypatch.delenv("POSTGRES_URL", raising=False)
    assert Settings(_env_file=dotenv).database_url().password == "dotenv-secret"
    monkeypatch.setenv("POSTGRES_URL", env_url)
    assert Settings(_env_file=dotenv).database_url().password == "env-secret"
    with pytest.raises(ConfigurationError, match="POSTGRES_URL") as invalid:
        postgres_url(
            "postgresql+psycopg2://reader:malformed-secret@127.0.0.1:not-a-port/test_db"
        )
    assert "malformed-secret" not in str(invalid.value)
    engine = create_database_engine(postgres_url(env_url), "sheriff-sale-platform")
    try:
        with (
            pytest.raises(DatabaseError, match="Could not connect") as failed,
            checked_connection(engine),
        ):
            pytest.fail(
                "The intentionally closed localhost port accepted a connection."
            )
        assert "env-secret" not in str(failed.value)
    finally:
        engine.dispose()
    missing = Settings.model_construct(postgres_url=None)
    with pytest.raises(ConfigurationError, match="POSTGRES_URL is required"):
        missing.database_url()
    assert "masked-secret" not in repr(
        Settings.model_construct(postgres_url=SecretStr("masked-secret"))
    )


@MARKED
def test_hyphenated_schema_creation_and_isolation(
    schema_engines: Callable[[], Engine],
) -> None:
    """Keep both tracked installations isolated from public and from each other."""
    first, second = schema_engines(), schema_engines()
    with checked_connection(first) as left, checked_connection(second) as right:
        public_before = set(inspect(left).get_table_names(schema="public"))
        for connection in (left, right):
            schema = configured_schema(connection)
            assert "-" in schema and not inspect(connection).has_schema(schema)
            connection.commit()
            upgrade_schema(connection)
            require_schema(connection)
            assert set(inspect(connection).get_table_names(schema=schema)) == {
                *APP_TABLES,
                VERSION_TABLE,
            }
            assert inspect(connection).get_view_names(schema=schema) == [CURRENT_VIEW]
            for table in APP_TABLES:
                for key in inspect(connection).get_foreign_keys(table, schema=schema):
                    assert key["referred_schema"] == schema
            connection.commit()
        item = Candidate.model_validate({"url": "https://example.com/isolated.pdf"})
        Database(first).register(
            item, "a" * 64, 42, Path("local.pdf"), datetime.now(UTC)
        )
        assert (
            left.scalar(
                text(
                    f"SELECT count(*) FROM {application_relation(left, 'source_documents')}"
                )
            )
            == 1
        )
        assert (
            right.scalar(
                text(
                    f"SELECT count(*) FROM {application_relation(right, 'source_documents')}"
                )
            )
            == 0
        )
        assert set(inspect(left).get_table_names(schema="public")) == public_before


@MARKED
def test_move_preserves_data_view_and_sequence(
    schema_engines: Callable[[], Engine],
    original_sqlite: Path,
) -> None:
    """Relocate an initialized, populated namespace and preserve external dependents."""
    legacy, target = schema_engines(), schema_engines()
    source_schema, target_schema = configured_schema(legacy), configured_schema(target)
    with checked_connection(legacy) as source:
        upgrade_schema(source)
        imported = migrate_sqlite(original_sqlite, source, dry_run=False)
        assert imported.ok, imported.diagnostics
        external_view = application_relation(source, "external_sales")
        source_records = application_relation(source, "sale_records")
        source.execute(
            text(f"CREATE VIEW {external_view} AS SELECT id FROM {source_records}")
        )
        source.commit()

        with checked_connection(target) as destination:
            with pytest.raises(DatabaseError, match="Application data already exists"):
                upgrade_schema(destination)
            assert not inspect(destination).has_schema(target_schema)
            destination.commit()
            plan = migrate_schema(destination, source_schema, dry_run=True)
            assert plan.ok, plan.diagnostics
            assert plan.creates_schema and plan.source_counts[CURRENT_VIEW] == 1
            assert "source_documents_id_seq" in plan.objects
            assert not inspect(destination).has_schema(target_schema)
            destination.commit()
            first = migrate_schema(destination, source_schema, dry_run=False)
            assert first.ok, first.diagnostics
            assert (
                first.outcome == "moved"
                and first.source_counts == first.destination_counts
            )
            require_schema(destination)
            assert revision_status(destination).current == ("0002_quality_findings",)
            assert (
                destination.scalar(
                    text(
                        f"SELECT id FROM {application_relation(destination, CURRENT_VIEW)}"
                    )
                )
                == 200
            )
            assert (
                destination.scalar(text(f"SELECT count(*) FROM {external_view}")) == 2
            )
            destination.commit()
            retry = migrate_schema(destination, source_schema, dry_run=False)
            assert retry.ok and retry.outcome == "no_source_objects"
            upgrade_schema(destination)
        assert inspect(source).get_table_names(schema=source_schema) == []
        assert inspect(source).get_view_names(schema=source_schema) == [
            "external_sales"
        ]

    item = Candidate.model_validate({"url": "https://example.com/new-after-move.pdf"})
    assert (
        Database(target)
        .register(item, "d" * 64, 20, Path("new.pdf"), datetime.now(UTC))
        .id
        == 23
    )
    assert Database(target).integrity_issues() == []


@MARKED
def test_move_conflict_reports_both_schemas_without_changes(
    schema_engines: Callable[[], Engine],
    original_sqlite: Path,
) -> None:
    """Report relation and owned-sequence collisions before relocating anything."""
    legacy, target = schema_engines(), schema_engines()
    with (
        checked_connection(legacy) as source,
        checked_connection(target) as destination,
    ):
        upgrade_schema(source)
        upgrade_schema(destination)
        assert migrate_sqlite(original_sqlite, source, dry_run=False).ok
        for dry_run in (True, False):
            result = migrate_schema(
                destination, configured_schema(legacy), dry_run=dry_run
            )
            assert result.outcome == "conflict"
            assert any(
                "current_sale_records" in conflict for conflict in result.conflicts
            )
            assert any(
                "source_documents_id_seq" in conflict for conflict in result.conflicts
            )
        assert (
            source.scalar(
                text(
                    f"SELECT count(*) FROM {application_relation(source, 'sale_records')}"
                )
            )
            == 2
        )
        assert (
            destination.scalar(
                text(
                    f"SELECT count(*) FROM {application_relation(destination, 'sale_records')}"
                )
            )
            == 0
        )


def test_schema_setting_is_required_and_environment_takes_precedence(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Resolve the dedicated schema without a fallback to public."""
    dotenv = tmp_path / ".env"
    dotenv.write_text("POSTGRES_SCHEMA=sheriff-sale-platform\n")
    monkeypatch.delenv("POSTGRES_SCHEMA", raising=False)
    assert Settings(_env_file=dotenv).database_schema() == "sheriff-sale-platform"
    monkeypatch.setenv("POSTGRES_SCHEMA", "different-schema")
    assert Settings(_env_file=dotenv).database_schema() == "different-schema"
    monkeypatch.setenv("POSTGRES_SCHEMA", " ")
    with pytest.raises(ConfigurationError, match="POSTGRES_SCHEMA is required"):
        Settings(_env_file=dotenv).database_schema()


@MARKED
def test_failed_move_verification_restores_legacy_schema(
    schema_engines: Callable[[], Engine],
    original_sqlite: Path,
) -> None:
    """Rollback schema creation and the object moves on a failed post-move check."""
    legacy, target = schema_engines(), schema_engines()
    with (
        checked_connection(legacy) as source,
        checked_connection(target) as destination,
    ):
        upgrade_schema(source)
        assert migrate_sqlite(original_sqlite, source, dry_run=False).ok
        source.execute(
            text(
                f"UPDATE {application_relation(source, 'source_documents')} SET records_extracted = 2 WHERE is_current"
            )
        )
        source.commit()
        result = migrate_schema(destination, configured_schema(legacy), dry_run=False)
        assert not result.ok
        assert any(
            "integrity verification failed" in issue for issue in result.diagnostics
        )
        assert not inspect(destination).has_schema(configured_schema(target))
        assert (
            source.scalar(
                text(f"SELECT id FROM {application_relation(source, CURRENT_VIEW)}")
            )
            == 200
        )
