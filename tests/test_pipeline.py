"""Exercise discovery, quarantine, local retries and snapshot publication."""

from pathlib import Path

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.engine import Engine

from sheriff_pipeline.database import Database
from sheriff_pipeline.discovery import SALE_PAGE, BrowserMode, discover
from sheriff_pipeline.domain import DocumentType, FindingCategory, SaleStatus
from sheriff_pipeline.parsing import parse_pdf
from sheriff_pipeline.pipeline import Config, Pipeline
from sheriff_pipeline.postgres import application_relation

PDF_URL = "https://sheriffalleghenycounty.com/files/report.pdf"
SALE_HTML = """
<h3>Results &amp; Sale Information</h3>
<h4>Sale Listings</h4>
<a href="/files/report.pdf">PDF</a>
<h4>Sale Results</h4>
<a href="/files/results.pdf">Results</a>
<h4>Bid Lists</h4>
<a href="/files/bids.pdf">PDF</a>
<h4>Postponements</h4>
<a href="/files/continuations.pdf">PDF</a>
<a href="https://example.org/files/report.pdf">Mirror</a>
<h3>Contact Information</h3>
<a href="/files/form.pdf">Form</a>
"""

type PositionedText = tuple[int, int, str]


def _pdf(pages: list[list[PositionedText]]) -> bytes:
    objects: list[bytes] = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        (
            "<< /Type /Pages /Kids ["
            + " ".join(f"{4 + i * 2} 0 R" for i in range(len(pages)))
            + f"] /Count {len(pages)} >>"
        ).encode(),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    for i, entries in enumerate(pages):
        contents = "\n".join(
            f"BT /F1 8 Tf 1 0 0 1 {x} {612 - y} Tm ({line.replace('(', r'\(').replace(')', r'\)')}) Tj ET"
            for x, y, line in entries
        ).encode()
        objects.append(
            (
                f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 792 612] /Resources "
                f"<< /Font << /F1 3 0 R >> >> /Contents {5 + i * 2} 0 R >>"
            ).encode()
        )
        objects.append(
            f"<< /Length {len(contents)} >>\nstream\n".encode()
            + contents
            + b"\nendstream"
        )
    data = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for index, obj in enumerate(objects, 1):
        offsets.append(len(data))
        data.extend(f"{index} 0 obj\n".encode() + obj + b"\nendobj\n")
    xref = len(data)
    data.extend(f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode())
    for offset in offsets[1:]:
        data.extend(f"{offset:010d} 00000 n \n".encode())
    data.extend(
        f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    )
    return bytes(data)


def _county_rows(
    status: str = "Active", *, sale: str = "55DEC19", bid: str = "$36,703.13"
) -> list[PositionedText]:
    return [
        (17, 40, "Date of Sale: Monday, January 4, 2027"),
        (33, 70, "Sale"),
        (78, 70, "Case Number"),
        (160, 70, "Sale Type"),
        (340, 70, "Status"),
        (470, 70, "Tracts"),
        (550, 70, "Cost & Tax Bid"),
        (25, 81, sale),
        (80, 81, "GD-16-010596"),
        (149, 81, "Real Estate Sale"),
        (340, 81, status),
        (496, 81, "1"),
        (560, 81, bid),
        (17, 100, "Plaintiff(s):"),
        (455, 100, "Property"),
        (590, 100, "Municipality"),
        (671, 100, "Parcel/Tax ID:"),
        (455, 113, "6 MICHIGAN RD"),
        (590, 113, "Penn Hills"),
        (671, 113, "230-K-12"),
        (455, 125, "PITTSBURGH, PA 15235"),
        (17, 145, "Comments: COUNTY RECORD"),
    ]


def test_discovery_section_and_public_media() -> None:
    """Use link context and merge media timestamps without assuming API availability."""

    def respond(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/sheriffs-sales/":
            return httpx.Response(200, text=SALE_HTML)
        if request.url.params["page"] == "1":
            return httpx.Response(
                200,
                headers={"X-WP-TotalPages": "2"},
                json=[
                    {
                        "source_url": PDF_URL,
                        "title": {"rendered": "January Sale List"},
                        "slug": "january-sale-list",
                        "date_gmt": "2026-12-08T20:03:26",
                    },
                    {
                        "source_url": PDF_URL.replace("report", "form"),
                        "title": {"rendered": "Motion to Continue Sale"},
                        "slug": "motion-to-continue-sale",
                    },
                ],
            )
        return httpx.Response(
            200,
            headers={"X-WP-TotalPages": "2"},
            json=[
                {
                    "source_url": PDF_URL.replace("report", "old-results"),
                    "title": {"rendered": "January 2025 Results"},
                    "slug": "january-2025-results",
                },
            ],
        )

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        found = discover(client, browser=BrowserMode.NEVER, historical=True)
    assert not found.diagnostics
    assert sorted(item.kind for item in found.candidates.values()) == [
        DocumentType.BID_LISTS,
        DocumentType.LISTINGS,
        DocumentType.POSTPONEMENTS,
        DocumentType.RESULTS,
        DocumentType.RESULTS,
    ]
    assert found.candidates[PDF_URL].published_at is not None


def test_media_disabled() -> None:
    """A disabled archive does not prevent discovery from the sale page."""

    def respond(request: httpx.Request) -> httpx.Response:
        if str(request.url) == SALE_PAGE:
            return httpx.Response(200, text=SALE_HTML)
        return httpx.Response(403)

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        found = discover(client, browser=BrowserMode.NEVER, historical=True)
    assert len(found.candidates) == 4
    assert "WordPress media archive unavailable" in found.diagnostics[0]


@pytest.mark.postgres
def test_failed_revision_preserves_published_record(
    tmp_path: Path, postgres_engine: Engine, postgres_database: Database
) -> None:
    """Keep both bytes, quarantine bad data and reprocess without an HTTP request."""
    good = _pdf([_county_rows()])
    revision = _pdf([_county_rows("Unexpected")])
    valid_revision = _pdf([_county_rows("Canceled")])
    payloads = iter((good, good, revision, valid_revision))
    requests: list[str] = []

    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(str(request.url))
        if str(request.url) == SALE_PAGE:
            return httpx.Response(
                200,
                text="<h3>Results &amp; Sale Information</h3><h4>Sale Listings</h4>"
                '<a href="/files/report.pdf">PDF</a>',
            )
        return httpx.Response(
            200, content=next(payloads), headers={"content-type": "application/pdf"}
        )

    config = Config(tmp_path, browser=BrowserMode.NEVER)
    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        pipeline = Pipeline(config, client, postgres_database)
        pipeline.refresh()
        pipeline.process_pending()
        assert pipeline.report.records_inserted == 1
        pipeline.refresh()
        assert pipeline.report.documents_skipped == 1
        assert len(pipeline.db.current_documents()) == 1
        pipeline.refresh()
        pipeline.process_pending()
        with postgres_engine.connect() as db:
            assert db.execute(
                text(
                    f"select sale_status from {application_relation(db, 'current_sale_records')}"
                )
            ).scalars().all() == ["ACTIVE"]
            assert (
                db.scalar(
                    text(
                        f"select count(*) from {application_relation(db, 'source_documents')}"
                    )
                )
                == 2
            )
        assert "Unrecognized sale status" in pipeline.db.open_findings()[0].reason
        originals = list(
            (tmp_path / "raw" / "sheriff-sales" / "2027" / "01" / "listings").glob(
                "*.pdf"
            )
        )
        assert {f.read_bytes() for f in originals} == {good, revision}
        pipeline.refresh()
        pipeline.process_pending()
        assert pipeline.report.records_updated == 1
        with postgres_engine.connect() as db:
            assert db.execute(
                text(
                    f"select sale_status from {application_relation(db, 'current_sale_records')}"
                )
            ).scalars().all() == ["CANCELED"]
        current = pipeline.db.current_documents()[0]
        before = len(requests)
        pipeline.process(current, force=True)
        assert len(requests) == before
        assert pipeline.db.integrity_issues() == []


def test_county_suite_cross_page_comments_and_property() -> None:
    """Retain continuation text, distinct addresses and multiple parcel IDs."""
    rows = _county_rows()
    rows[-1:-1] = [
        (455, 130, "8 MICHIGAN RD"),
        (671, 130, "230-K-13, 230-K-14"),
        (455, 139, "PITTSBURGH, PA 15235"),
    ]
    continuation = [
        (17, 40, "Date of Sale: Monday, January 4, 2027"),
        (68, 65, "ADDITIONAL COMMENT"),
        (17, 90, "Summary Count: Active Postponed Cancelled Bankruptcy Total"),
        (17, 105, "1 0 0 0 1"),
    ]
    result = parse_pdf(_pdf([rows, continuation]))
    assert not result.findings
    assert result.records_detected == 1
    sale = result.records[0]
    assert sale.source_page_number == 1 and sale.source_end_page_number == 2
    assert sale.comments == "COUNTY RECORD\nADDITIONAL COMMENT"
    assert [prop.property_address for prop in sale.properties] == [
        "6 MICHIGAN RD",
        "8 MICHIGAN RD",
    ]
    assert sale.properties[1].parcel_ids == ["230-K-13", "230-K-14"]


def test_tabular_postponements() -> None:
    """Use the explicit table headings and preserve the auction date and status."""
    result = parse_pdf(
        _pdf(
            [
                [
                    (12, 22, "POSTPONEMENTS"),
                    (12, 48, "Sale Date: January 4, 2027"),
                    (12, 80, "Sale No."),
                    (90, 80, "Case Number"),
                    (195, 80, "Property Address"),
                    (380, 80, "Status"),
                    (500, 80, "Postponed To"),
                    (12, 92, "55DEC19"),
                    (90, 92, "GD-16-010596"),
                    (195, 92, "6 MICHIGAN RD"),
                    (380, 92, "Postponed to 2/1/2027"),
                    (500, 92, "2/1/2027"),
                    (195, 104, "PITTSBURGH, PA 15235"),
                ]
            ]
        )
    )
    assert not result.findings
    assert result.kind == DocumentType.POSTPONEMENTS
    assert result.records[0].sale_status == SaleStatus.POSTPONED
    assert result.records[0].properties[0].parcel_ids == []


def test_parser_rejects_incomplete_document() -> None:
    """Missing identifiers, invalid money, and mismatched counts stay visible."""
    missing_sale = parse_pdf(_pdf([_county_rows(sale="")]))
    assert any("Missing sale number" in item.reason for item in missing_sale.findings)
    invalid_money = parse_pdf(_pdf([_county_rows(bid="$36,x03.13")]))
    assert any(
        "Invalid monetary value" in item.reason for item in invalid_money.findings
    )
    summary = [
        (17, 160, "Summary Count: Active Postponed Cancelled Bankruptcy Total"),
        (17, 180, "5 0 0 0 5"),
    ]
    low_count = parse_pdf(_pdf([_county_rows() + summary]))
    assert any("Printed summary count" in item.reason for item in low_count.findings)


@pytest.mark.postgres
def test_renamed_revision_supersedes_old_url(
    tmp_path: Path, postgres_database: Database
) -> None:
    """Publish one full report per auction even when both attachment URLs still resolve."""
    original = _pdf([_county_rows()])
    updated = _pdf([_county_rows("Canceled")])
    new_url = PDF_URL.replace("report", "amended")

    def respond(request: httpx.Request) -> httpx.Response:
        if str(request.url) == SALE_PAGE:
            return httpx.Response(
                200,
                text=(
                    "<h3>Results &amp; Sale Information</h3><h4>Sale Listings</h4>"
                    '<a href="/files/amended.pdf">Updated</a><a href="/files/report.pdf">Original</a>'
                ),
            )
        if request.url.path == "/wp-json/wp/v2/media":
            return httpx.Response(
                200,
                json=[
                    {
                        "source_url": new_url,
                        "title": {"rendered": "Sale List Revised"},
                        "slug": "amended",
                        "date_gmt": "2027-01-01T09:00:00",
                    },
                    {
                        "source_url": PDF_URL,
                        "title": {"rendered": "Sale List"},
                        "slug": "original",
                        "date_gmt": "2026-12-30T09:00:00",
                    },
                ],
            )
        return httpx.Response(
            200, content=updated if str(request.url) == new_url else original
        )

    config = Config(
        tmp_path,
        browser=BrowserMode.NEVER,
        include_archive=True,
    )
    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        pipeline = Pipeline(config, client, postgres_database)
        pipeline.refresh()
        pipeline.process_pending()
        pipeline.refresh()
        assert pipeline.report.documents_skipped == 2
        assert [doc.source_url for doc in pipeline.db.current_documents()] == [new_url]


def test_empty_property_extraction_without_native_cells_is_blocking() -> None:
    """A recognized header does not prove the missing property data was blank."""
    rows = [
        row
        for row in _county_rows("PLTF Overbid - $40,000.00")
        if row[1] not in {113, 125}
    ]
    result = parse_pdf(_pdf([rows]))
    assert result.has_errors
    assert not result.confirmed_property_omissions
    assert result.records == []
    assert any(f.category == FindingCategory.PARSER_FAILURE for f in result.findings)
