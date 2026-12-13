"""Local-only admin integration and UI tests."""

import time
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from sheriff_pipeline.database import Database
from sheriff_pipeline.domain import (
    Candidate,
    DocumentMetadata,
    DocumentType,
    ParseResult,
    Property,
    SaleRecord,
)
from sheriff_pipeline.postgres import checked_connection


@pytest.fixture(autouse=True)
def admin_dependencies() -> None:
    """Leave the ingestion-only test environment usable without dashboard packages."""
    pytest.importorskip("streamlit")


def test_admin_path_filters_arguments_and_redaction(tmp_path: Path) -> None:
    """Constrain file access and CLI arguments and mask configured secrets."""
    from pydantic import ValidationError

    from admin.jobs import (
        JobError,
        JobManager,
        JobRequest,
        Operation,
        contained_file,
        redact,
    )
    from admin.queries import Filters
    from sheriff_pipeline.settings import Settings

    settings = Settings.model_validate(
        {
            "POSTGRES_URL": "postgresql+psycopg2://tester:special%40pass@localhost/db",
            "POSTGRES_SCHEMA": "admin_test",
            "SHERIFF_DATA_DIR": tmp_path,
        }
    )
    assert (
        redact("special@pass postgresql://tester:special%40pass@localhost/db", settings)
        == "[redacted] [database URL redacted]"
    )
    assert "special%40pass" not in redact("worker special%40pass", settings)
    manager = JobManager(tmp_path)
    request = JobRequest(
        operation=Operation.REPROCESS, data_dir=tmp_path, document_id=42
    )
    with pytest.raises(JobError, match="Confirm"):
        manager.start(request, settings)
    assert request.arguments()[-3:] == ["reprocess", "--document-id", "42"]
    with pytest.raises(ValidationError):
        JobRequest(operation=Operation.BACKFILL, data_dir=tmp_path, year=3000)
    with pytest.raises(ValidationError):
        Filters(start=date(2027, 1, 3), end=date(2027, 1, 2))
    with pytest.raises(JobError, match="inside"):
        contained_file(tmp_path, Path("../elsewhere.pdf"))
    with pytest.raises(JobError, match="unavailable"):
        contained_file(tmp_path, Path("missing.pdf"))


@pytest.mark.postgres
def test_admin_query_lineage_and_completeness(postgres_database: Database) -> None:
    """Query an empty database, then trace a real persisted snapshot and its counts."""
    from admin.queries import (
        Entity,
        Filters,
        Scope,
        list_records,
        overview,
        quality_details,
        related_records,
    )
    from sheriff_pipeline.profile import collect_profile

    database = postgres_database
    with checked_connection(database.engine) as connection:
        empty = list_records(connection, Entity.SALES, Filters())
        assert empty.total == 0 and empty.rows == []
    auction = date(2026, 1, 5)
    candidate = Candidate.model_validate(
        {"url": "https://example.com/report.pdf", "kind": "results"}
    )
    doc = database.register(
        candidate,
        "a" * 64,
        20,
        Path("seed.pdf"),
        datetime.now(UTC),
        DocumentMetadata(DocumentType.RESULTS, auction, 4),
    )
    sample = SaleRecord(
        sale_number="28JAN26",
        case_number="MG-24-000192",
        sale_date=auction,
        source_page_number=3,
        source_end_page_number=4,
        properties=[
            Property(municipality="O'Brien Township", parcel_ids=["001-A", "002-A"])
        ],
    )
    results = ParseResult(
        kind=DocumentType.RESULTS, sale_date=auction, page_count=4, records=[sample]
    )
    database.save_attempt(doc.id, results, Path("seed.pdf"), "test")
    with checked_connection(database.engine) as connection:
        profile = collect_profile(connection)
        assert profile.current.properties_missing_addresses == 1
        assert profile.current.properties_with_multiple_parcel_identifiers == 1
        result = list_records(
            connection,
            Entity.SALES,
            Filters(municipality="O'Brien Township", pdf_page=4),
        )
        assert result.total == 1
        (record,) = result.rows
        (source,) = related_records(connection, "document", record)
        assert source["id"] == doc.id and record["source_page_number"] == 3
        assert list_records(connection, Entity.SALES, Filters(offset=25)).total == 1
        assert (
            list_records(
                connection, Entity.PROPERTIES, Filters(missing="Multiple parcels")
            ).total
            == 1
        )
        assert overview(connection, Filters())["Auction activity"][0]["records"] == 1
        assert quality_details(connection, Scope.CURRENT)["missing_zip"] == 1


def test_job_persistence_and_duplicate_start(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Run the parser in a local worker, and recover its actual PID and final JSON."""
    from admin.jobs import (
        JobError,
        JobManager,
        JobRequest,
        JobStatus,
        Operation,
        log_tail,
    )
    from sheriff_pipeline.settings import Settings

    monkeypatch.setenv("SHERIFF_DATA_DIR", str(tmp_path))
    settings = Settings.model_validate({"SHERIFF_DATA_DIR": tmp_path})
    (tmp_path / "bad.pdf").write_bytes(b"invalid PDF bytes")
    request = JobRequest(
        operation=Operation.PARSE, data_dir=tmp_path, pdf_path=Path("bad.pdf")
    )
    manager = JobManager(tmp_path)
    started = manager.start(request, settings)
    with pytest.raises(JobError, match="already running"):
        manager.start(request, settings)
    deadline = time.monotonic() + 20
    recovered = JobManager(tmp_path)
    while time.monotonic() < deadline:
        (saved,) = recovered.recent()
        if saved.status != JobStatus.RUNNING:
            break
        time.sleep(0.1)
    assert saved.id == started.id and saved.status == JobStatus.FAILED
    assert "Missing PDF signature" in log_tail(recovered.directory(saved.id))
    assert (recovered.directory(saved.id) / "result.json").is_file()


def test_navigation_lesson_toggle_and_connection_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Render an unavailable connection safely and retain the Learning Mode preference."""
    from streamlit.testing.v1 import AppTest

    monkeypatch.setenv(
        "POSTGRES_URL",
        "postgresql+psycopg2://reviewer:never-show-this@127.0.0.1:1/admin_test",
    )
    monkeypatch.setenv("POSTGRES_SCHEMA", "admin_test")
    app = AppTest.from_file(Path("admin/app.py").resolve(), default_timeout=20).run()
    assert not app.exception
    assert any(item.value == "Operations overview" for item in app.title)
    assert any("Could not connect" in item.value for item in app.error)
    assert all("never-show-this" not in item.value for item in app.error)
    toggle = next(item for item in app.toggle if item.label == "Learning Mode")
    assert toggle.value
    toggle.set_value(False).run()
    assert not next(item for item in app.toggle if item.label == "Learning Mode").value
