"""Integration coverage for the county's public originals."""

import os
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from io import BytesIO
from pathlib import Path

import httpx
import pdfplumber
import pytest
from sqlalchemy import text

from sheriff_pipeline.database import Database
from sheriff_pipeline.domain import (
    Candidate,
    DocumentType,
    Finding,
    FindingCategory,
    ParseResult,
    SaleStatus,
)
from sheriff_pipeline.parsing import parse_pdf
from sheriff_pipeline.pipeline import Config, Pipeline
from sheriff_pipeline.postgres import application_relation
from sheriff_pipeline.storage import content_hash

UPLOADS = "https://sheriffalleghenycounty.com/wp-content/uploads/"


@dataclass(frozen=True)
class Reference:
    """Manually checked sale boundaries and spot checks from one source PDF."""

    local: str
    upload: str
    kind: DocumentType
    auction: date
    count: int
    checkpoints: tuple[tuple[int, str, str], ...]


REFERENCES = (
    Reference(
        "jan27.pdf",
        "2026/12/January-Sale-List.pdf",
        DocumentType.LISTINGS,
        date(2027, 1, 4),
        392,
        (
            (2, "55DEC19", "6 MICHIGAN RD"),
            (44, "1NOV26", "2925 Idaho Avenue"),
            (80, "123JAN27", "107-109 WEST ST - VACANT LAND"),
        ),
    ),
    Reference(
        "jan25.pdf",
        "2025/02/January-2025-Results.pdf",
        DocumentType.RESULTS,
        date(2025, 1, 6),
        311,
        (
            (2, "55OCT16", "1406 MAPLE AVENUE"),
            (40, "54NOV24", "614 BRIGHTBERRY Road"),
            (72, "101JAN25", "20 Fernwood Avenue"),
        ),
    ),
    Reference(
        "feb26.pdf",
        "2026/02/February-2026-Results.pdf",
        DocumentType.RESULTS,
        date(2026, 2, 2),
        393,
        (
            (2, "90JAN17", "256 CHURCH AVENUE"),
            (48, "21DEC25", "3700 VISTAVIEW ST"),
            (88, "115FEB26", "706 Carver Drive"),
        ),
    ),
    Reference(
        "dec26-results.pdf",
        "2026/12/December-2026-Results.pdf",
        DocumentType.RESULTS,
        date(2026, 12, 7),
        411,
        (
            (2, "90JAN17", "256 CHURCH AVENUE"),
            (48, "21SEP26", "3101 ORCHARD ST"),
            (92, "111DEC26", "947 RAMSEY ST"),
        ),
    ),
)


def _reference_bytes(reference: Reference) -> bytes:
    if fixtures := os.getenv("SHERIFF_TEST_PDF_DIR"):
        return (Path(fixtures) / reference.local).read_bytes()
    if os.getenv("SHERIFF_TEST_NETWORK") != "1":
        pytest.skip(
            "Set SHERIFF_TEST_PDF_DIR or SHERIFF_TEST_NETWORK=1 to test official PDFs"
        )
    response = httpx.get(UPLOADS + reference.upload, timeout=45)
    response.raise_for_status()
    return response.content


@pytest.mark.official
@pytest.mark.parametrize("reference", REFERENCES, ids=lambda reference: reference.local)
def test_official_pdf(reference: Reference) -> None:
    """Compare against independent sale IDs and observed beginning/middle/end properties."""
    data = _reference_bytes(reference)
    with pdfplumber.open(BytesIO(data)) as pdf:
        independent_count = 0
        for page in pdf.pages:
            independent_count += sum(
                16 <= item["x0"] <= 69
                and re.fullmatch(r"\d+[A-Z]{3}\d{2}", item["text"]) is not None
                for item in page.extract_words()
            )
            page.close()
    result = parse_pdf(data, reference.kind)
    assert not result.has_errors
    assert all(
        f.reason == "Uncertain or sensitive sheriff notice withheld in part"
        for f in result.findings
    )
    assert sum(bool(r.legal and r.legal.review) for r in result.records) == len(
        result.findings
    )
    assert result.kind == reference.kind
    assert result.sale_date == reference.auction
    assert (
        result.records_detected
        == len(result.records)
        == independent_count
        == reference.count
    )
    by_key = {
        (record.source_page_number, record.sale_number): record
        for record in result.records
    }
    for page_number, sale, address in reference.checkpoints:
        assert by_key[page_number, sale].properties[0].property_address == address
    if reference.local == "jan27.pdf":
        known = by_key[2, "55DEC19"]
        assert known.legal and known.legal.plaintiffs == ["Penn Hills Township"]
        assert known.legal.printed_on == date(2026, 12, 8)
        assert known.legal.flags == ["3129.2"]
        assert known.case_number == "GD-16-010596"
        assert known.sale_status == SaleStatus.POSTPONED
        assert known.sale_status_original == "Postponed to 2/1/2027"
        assert known.postponed_to_date == date(2027, 2, 1)
        assert known.cost_and_tax_bid == Decimal("36703.13")
        assert known.sale_price is None
        assert known.properties[0].model_dump() == {
            "property_address": "6 MICHIGAN RD",
            "city": "PITTSBURGH",
            "state": "PA",
            "zip_code": "15235",
            "municipality": "Penn Hills",
            "parcel_ids": ["230-K-12"],
        }
    if reference.local == "jan25.pdf":
        completed = by_key[2, "26DEC16"]
        assert completed.sale_status == SaleStatus.COMPLETED
        assert completed.sale_price == Decimal("18000.00")
        assert completed.cost_and_tax_bid == Decimal("31912.57")


JANUARY_2026 = Reference(
    "jan26.pdf",
    "2026/01/January-2026-Results.pdf",
    DocumentType.RESULTS,
    date(2026, 1, 5),
    376,
    (),
)


@pytest.mark.official
def test_january_2026_retains_sale_with_verified_blank_cells() -> None:
    """Retain the complete auction and preserve evidence for the blank source cells."""
    result = parse_pdf(_reference_bytes(JANUARY_2026), JANUARY_2026.kind)
    assert not result.has_errors
    assert result.records_detected == len(result.records) == JANUARY_2026.count
    key = ("28JAN26", "MG-24-000192")
    sale = next(
        record
        for record in result.records
        if (record.sale_number, record.case_number) == key
    )
    assert sale.source_page_number == 62
    assert sale.sale_status_original == "PLTF Overbid - $40,000.00"
    assert sale.sale_status == SaleStatus.COMPLETED
    assert sale.sale_price == Decimal("40000.00")
    assert sale.cost_and_tax_bid == Decimal("3052.25")
    assert sale.properties == []
    assert key in result.confirmed_property_omissions
    (finding,) = [
        f for f in result.findings if f.category == FindingCategory.SOURCE_OMISSION
    ]
    assert not finding.blocking
    assert finding.sale_key == key and finding.page == 62
    assert finding.category == FindingCategory.SOURCE_OMISSION
    assert '"pdf_bbox"' in finding.payload and "MG-24-000192" in finding.payload


@pytest.mark.official
@pytest.mark.postgres
def test_reprocess_january_2026_from_preserved_pdf(
    tmp_path: Path,
    postgres_database: Database,
) -> None:
    """Publish the previously failed report and keep one unresolved source warning."""
    data = _reference_bytes(JANUARY_2026)
    path = Path("preview.pdf")
    (tmp_path / path).write_bytes(data)
    db = postgres_database
    candidate = Candidate.model_validate(
        {"url": UPLOADS + JANUARY_2026.upload, "kind": JANUARY_2026.kind}
    )
    doc = db.register(candidate, content_hash(data), len(data), path, datetime.now(UTC))
    failure = ParseResult(
        kind=JANUARY_2026.kind,
        sale_date=JANUARY_2026.auction,
        findings=[
            Finding("Missing property address and parcel ID", "old evidence", 62, 1)
        ],
    )
    db.save_attempt(doc.id, failure, path, "1.0.0")

    with httpx.Client() as client:
        pipeline = Pipeline(Config(tmp_path), client, db)
        seed = db.get(doc.id)
        assert seed is not None
        pipeline.process(seed, force=True)
        (current,) = db.current_documents()
        first_ids = {f.id for f in db.open_findings()}
        (first_warning,) = [
            f
            for f in db.open_findings()
            if f.category == FindingCategory.SOURCE_OMISSION
        ]
        pipeline.process(current, force=True)

    assert {f.id for f in db.open_findings()} == first_ids
    (warning,) = [
        f for f in db.open_findings() if f.category == FindingCategory.SOURCE_OMISSION
    ]
    assert (
        warning.id == first_warning.id
        and warning.category == FindingCategory.SOURCE_OMISSION
    )
    with db.engine.connect() as conn:
        sales = application_relation(conn, "current_sale_records")
        properties = application_relation(conn, "sale_properties")
        quarantine = application_relation(conn, "quarantine_records")
        assert conn.scalar(text(f"SELECT count(*) FROM {sales}")) == JANUARY_2026.count
        assert (
            conn.scalar(
                text(f"""
            SELECT count(*) FROM {sales} s WHERE s.sale_number = '28JAN26'
            AND s.case_number = 'MG-24-000192'
            AND NOT EXISTS (SELECT 1 FROM {properties} p WHERE p.sale_record_id = s.id)
        """)
            )
            == 1
        )
        assert (
            conn.scalar(
                text(f"SELECT count(*) FROM {quarantine} WHERE resolved_at IS NOT NULL")
            )
            == 1
        )
