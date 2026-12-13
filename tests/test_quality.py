"""Regression coverage for publication protection, quarantine history and profiling."""

import json
from datetime import UTC, date, datetime
from pathlib import Path

import pytest
from sqlalchemy import select, text
from sqlalchemy.engine import Connection
from sqlalchemy.orm import Session

from sheriff_pipeline.assessments.models import ParcelMatchHistory, SalePropertyParcel
from sheriff_pipeline.cli import main
from sheriff_pipeline.database import Database, PropertyRow, SourceDocument
from sheriff_pipeline.domain import (
    Candidate,
    DocumentMetadata,
    DocumentType,
    Finding,
    FindingCategory,
    ParseResult,
    Property,
    SaleRecord,
)
from sheriff_pipeline.postgres import application_relation, configured_schema
from sheriff_pipeline.profile import ProfileReport

AUCTION = date(2026, 1, 5)
PATH = Path("original.pdf")
KEY = ("55JAN26", "MG-24-000057")


def _register(database: Database, digest: str, day: int) -> SourceDocument:
    candidate = Candidate.model_validate(
        {"url": "https://example.com/results.pdf", "kind": DocumentType.RESULTS}
    )
    return database.register(
        candidate,
        digest * 64,
        120,
        PATH,
        datetime(2026, 1, day, tzinfo=UTC),
        DocumentMetadata(DocumentType.RESULTS, AUCTION, 1),
    )


def _sale(properties: list[Property], number: str = KEY[0]) -> SaleRecord:
    return SaleRecord(
        sale_number=number,
        case_number=KEY[1],
        sale_date=AUCTION,
        source_page_number=1,
        source_end_page_number=1,
        properties=properties,
    )


def _attempt(records: list[SaleRecord], *findings: Finding) -> ParseResult:
    return ParseResult(
        kind=DocumentType.RESULTS,
        sale_date=AUCTION,
        page_count=1,
        records=records,
        findings=list(findings),
    )


def _ids(connection: Connection, name: str) -> list[int]:
    return [
        row[0]
        for row in connection.execute(
            text(f"SELECT id FROM {application_relation(connection, name)} ORDER BY id")
        )
    ]


@pytest.mark.postgres
def test_failed_attempts_keep_open_history_and_preserve_snapshot(
    postgres_database: Database,
) -> None:
    """Deduplicate recurring problems and resolve absence only after a complete parse."""
    db = postgres_database
    doc = _register(db, "a", 6)
    sale = _sale([Property(property_address="6 MICHIGAN RD", parcel_ids=["230-K-12"])])
    assert db.save_attempt(doc.id, _attempt([sale]), PATH, "1").inserted == 1
    with db.engine.connect() as connection:
        sale_ids = _ids(connection, "sale_records")
        property_ids = _ids(connection, "sale_properties")

    issue = Finding(
        "Unable to map property cells",
        "original evidence",
        1,
        1,
        category=FindingCategory.PARSER_FAILURE,
        sale_key=KEY,
    )
    for _ in range(3):
        db.save_attempt(doc.id, _attempt([], issue), PATH, "2", force=True)
    (original,) = db.open_findings()
    db.save_attempt(
        doc.id,
        _attempt(
            [], Finding("Unreadable PDF", category=FindingCategory.DOCUMENT_FAILURE)
        ),
        PATH,
        "2",
        force=True,
    )
    assert len(db.open_findings()) == 2
    assert any(
        row.id == original.id and row.payload == "original evidence"
        for row in db.open_findings()
    )
    with db.engine.connect() as connection:
        assert _ids(connection, "current_sale_records") == sale_ids
        assert _ids(connection, "sale_properties") == property_ids

    for _ in range(2):
        db.save_attempt(doc.id, _attempt([sale]), PATH, "2", force=True)
    assert not db.open_findings()
    with db.engine.connect() as connection:
        assert _ids(connection, "sale_records") == sale_ids
        assert _ids(connection, "sale_properties") == property_ids
        quarantine = application_relation(connection, "quarantine_records")
        assert (
            connection.scalar(
                text(f"SELECT count(*) FROM {quarantine} WHERE resolved_at IS NOT NULL")
            )
            == 2
        )


@pytest.mark.postgres
def test_snapshot_guard_requires_both_changed_bytes_and_source_evidence(
    postgres_database: Database,
) -> None:
    """Reject field loss in a reparse and require source proof on a new version."""
    db = postgres_database
    old = _register(db, "b", 6)
    db.save_attempt(
        old.id,
        _attempt(
            [_sale([Property(property_address="1 MAIN ST", parcel_ids=["1-A-2"])])]
        ),
        PATH,
        "1",
    )
    revision = _register(db, "c", 7)

    for target, proven in ((old, True), (revision, False)):
        parsed = _attempt([_sale([])])
        if proven:
            parsed.confirmed_property_omissions.add(KEY)
        db.save_attempt(target.id, parsed, PATH, "2", force=True)
        assert parsed.has_errors
        assert [d.id for d in db.current_documents()] == [old.id]

    verified = _attempt([_sale([])])
    verified.confirmed_property_omissions.add(KEY)
    db.save_attempt(revision.id, verified, PATH, "2")
    assert not verified.has_errors
    assert [d.id for d in db.current_documents()] == [revision.id]


@pytest.mark.postgres
def test_profile_cli_counts_current_and_historical_snapshots(
    postgres_database: Database,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Write the read-only profile and count raw identifiers within each scope."""
    db = postgres_database
    first = _register(db, "d", 6)
    second = _register(db, "e", 7)
    known = _sale(
        [
            Property(parcel_ids=["001-A", "002-B"]),
            Property(property_address="1 MAIN ST"),
        ]
    )
    db.save_attempt(first.id, _attempt([known]), PATH, "1")
    warning = Finding(
        "Confirmed blank", blocking=False, category=FindingCategory.SOURCE_OMISSION
    )
    db.save_attempt(
        second.id, _attempt([known, _sale([], "56JAN26")], warning), PATH, "2"
    )
    db.save_attempt(
        second.id,
        _attempt(
            [], Finding("Page missing", category=FindingCategory.DOCUMENT_FAILURE)
        ),
        PATH,
        "2",
        force=True,
    )

    monkeypatch.setenv(
        "POSTGRES_URL", db.engine.url.render_as_string(hide_password=False)
    )
    monkeypatch.setenv("POSTGRES_SCHEMA", configured_schema(db.engine))
    assert main(["--data-dir", str(tmp_path), "profile"]) == 0
    (path,) = (tmp_path / "reports").glob("profile-*.json")
    report = ProfileReport.model_validate(json.loads(path.read_text(encoding="utf-8")))
    assert report.documents.model_dump() == {
        "total_source_documents": 2,
        "successful_documents": 1,
        "failed_documents": 1,
        "downloaded_documents": 0,
    }
    assert report.historical.sale_records == 3 and report.current.sale_records == 2
    assert report.noncurrent_sale_records == 1
    assert report.current.distinct_sale_case_combinations == 2
    assert (
        report.historical.property_records == 4 and report.current.property_records == 2
    )
    assert report.current.sales_without_property_records == 1
    assert report.current.distinct_raw_parcel_identifiers == 2
    assert report.current.properties_missing_parcel_identifiers == 1
    assert report.current.properties_missing_addresses == 1
    assert report.current.properties_with_multiple_parcel_identifiers == 1
    assert report.current.sale_status_distribution == {"UNKNOWN": 2}
    assert (
        report.current.records_by_auction_date_and_document_type[0].auction_date
        == AUCTION
    )
    assert (
        report.findings.open_blocking_findings
        == report.findings.open_nonblocking_findings
        == 1
    )


@pytest.mark.postgres
def test_corrected_sheriff_property_retains_parcel_audit(
    postgres_database: Database,
) -> None:
    """Run the normal publisher twice around a sheriff property replacement."""
    db = postgres_database
    doc = _register(db, "d", 8)
    prop = Property(property_address="6 MICHIGAN RD", parcel_ids=["230-K-12"])
    db.save_attempt(doc.id, _attempt([_sale([prop])]), PATH, "1")
    with Session(db.engine) as session, session.begin():
        row = session.scalars(select(PropertyRow)).one()
        occurrence = SalePropertyParcel(
            sale_property_id=row.id,
            original_sale_property_id=row.id,
            sheriff_source_document_id=doc.id,
            raw_parcel_id="230-K-12",
            source_ordinal=0,
        )
        session.add(occurrence)
        session.flush()
        occurrence_id = occurrence.id
    prop.city = "PITTSBURGH"
    parsed = _attempt([_sale([prop])])
    db.save_attempt(doc.id, parsed, PATH, "2", force=True)
    assert not parsed.has_errors
    with Session(db.engine) as session:
        saved = session.get_one(SalePropertyParcel, occurrence_id)
        assert saved.sale_property_id is None
        assert session.scalars(select(PropertyRow)).one().city == "PITTSBURGH"
        event = session.scalars(select(ParcelMatchHistory)).one()
        assert event.sale_property_parcel_id == saved.id
        assert isinstance(event.evidence["sheriff_origin"], dict)
