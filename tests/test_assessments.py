"""Network-free assessment tests and a disposable PostgreSQL read-only check."""

import gzip
import json
from collections.abc import Iterator, Sequence
from datetime import UTC, date, datetime
from pathlib import Path

import httpx
import pytest
from sqlalchemy import Connection, Engine, event, text

from sheriff_pipeline.assessments.analysis import (
    build,
    open_warehouse,
    profile,
    quality,
    rows,
)
from sheriff_pipeline.assessments.matching import (
    export_sheriff,
    load_sheriff,
    match,
    parcel_key,
    patterns,
)
from sheriff_pipeline.assessments.source import (
    AssessmentError,
    Kind,
    discover,
    download,
    newest,
)
from sheriff_pipeline.cli import main
from sheriff_pipeline.database import Database
from sheriff_pipeline.domain import (
    Candidate,
    DocumentMetadata,
    DocumentType,
    ParseResult,
    Property,
    SaleRecord,
    SaleStatus,
)
from sheriff_pipeline.postgres import configured_schema
from sheriff_pipeline.settings import Settings

SOURCE_BYTES = (
    b"PARID,ALT_ID,CLASS,USECODE,USEDESC,PROPERTYHOUSENUM,PROPERTYADDRESS,MUNIDESC,PROPERTYZIP,BEDROOMS,FULLBATHS,FINISHEDLIVINGAREA,SALEDATE\n"
    b"0230K00012000000,,R,10,SINGLE FAMILY,14,MAIN ST,TOWN,00111,3,2,1310,02-28-2007\n"
    b"0465R00086000000,LEGACY1,R,20,TWO FAMILY,5,HILL RD,TOWN,00111,,1,900,not-a-date\n"
    b"0465R00086000A00,,R,20,TWO FAMILY,7,HILL RD,TOWN,00111,4,2,1800,01-01-2022\n"
    b"0173G00275000000,,C,400,VACANT COMMERCIAL LAND,0,OTHER ST,CITY,00110,,0,,\n"
)
BULK_URL = (
    "https://data.wprdc.org/dataset/example/resource/current/download/assessments.csv"
)


@pytest.fixture
def source_file(tmp_path: Path) -> Path:
    """Write a small CSV based on the verified WPRDC schema and shapes."""
    file = tmp_path / "assessment.csv"
    file.write_bytes(SOURCE_BYTES)
    return file


def _catalog() -> dict[str, object]:
    return {
        "success": True,
        "result": {
            "id": "package",
            "title": "County assessments",
            "organization": {"title": "Allegheny County"},
            "license_id": "cc-zero",
            "resources": [
                {
                    "id": "current",
                    "name": "Property Assessments (for downloads)",
                    "url": BULK_URL,
                    "format": "CSV",
                    "size": len(SOURCE_BYTES),
                },
                {
                    "id": "api",
                    "name": "Property Assessments (API version)",
                    "url": "https://tools.wprdc.org/downstream/example",
                    "datastore_active": True,
                },
                {
                    "id": "history",
                    "name": "Selected 2019 Property Assessments Files",
                    "url": BULK_URL,
                    "format": "ZIP",
                },
                {
                    "id": "dictionary",
                    "name": "Assessment Data Dictionary",
                    "url": BULK_URL,
                    "format": "CSV",
                },
            ],
            "extras": [
                {
                    "key": "etl_by_resource",
                    "value": json.dumps({"api": {"lines_loaded": 4}}),
                }
            ],
        },
    }


class Interrupted(httpx.SyncByteStream):
    """A source that disconnects after transmitting some data."""

    def __iter__(self) -> Iterator[bytes]:
        yield SOURCE_BYTES[:100]
        raise httpx.ReadError("Fixture connection interrupted")


def test_catalog_selection_and_atomic_retry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Read official metadata shape, retry interruption, then honor conditional HTTP."""
    attempts = 0

    def mock(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        if request.url.path.endswith("/package_show"):
            return httpx.Response(200, json=_catalog())
        attempts += 1
        if attempts == 1:
            return httpx.Response(
                200, headers={"Content-Type": "text/csv"}, stream=Interrupted()
            )
        if request.headers.get("If-None-Match") == '"sample"':
            return httpx.Response(304)
        return httpx.Response(
            200,
            headers={"Content-Type": "text/csv", "ETag": '"sample"'},
            stream=httpx.ByteStream(SOURCE_BYTES),
        )

    monkeypatch.setattr(
        "sheriff_pipeline.assessments.source.time.sleep", lambda _: None
    )
    with httpx.Client(transport=httpx.MockTransport(mock)) as client:
        catalog = discover(client)
        assert catalog.resource().kind == Kind.BULK
        assert catalog.resource("api").record_count == 4
        assert catalog.resource(year=2019).kind == Kind.HISTORY
        assert catalog.resource("dictionary").kind == Kind.DICTIONARY
        with pytest.raises(AssessmentError, match="absent or ambiguous"):
            catalog.resource(year=2025)
        file, version = download(
            client, tmp_path, catalog, catalog.resource(), retries=1
        )
        reused = download(client, tmp_path, catalog, catalog.resource(), retries=0)
        identical = download(
            client, tmp_path, catalog, catalog.resource(), retries=0, force=True
        )
        assert attempts == 4
        assert file.read_bytes() == SOURCE_BYTES
        assert reused == identical == newest(tmp_path) == (file, version)
        assert not list(file.parent.parent.glob(".download-*"))


def test_bad_download_leaves_no_version(tmp_path: Path) -> None:
    """Reject successful-looking HTML or incomplete downloads without a pointer."""

    def mock(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/package_show"):
            return httpx.Response(200, json=_catalog())
        return httpx.Response(
            200,
            headers={"Content-Type": "text/csv"},
            stream=httpx.ByteStream(b"<html>error</html>"),
        )

    with httpx.Client(transport=httpx.MockTransport(mock)) as client:
        catalog = discover(client)
        with pytest.raises(AssessmentError, match="download could not complete"):
            download(client, tmp_path, catalog, catalog.resource(), retries=0)
    assert newest(tmp_path) is None


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        (b"PARID,parid\n001,A\n", "duplicate"),
        (b"ADDRESS,CLASS\nstreet,R\n", "Required CSV fields"),
        (b"PARID,ADDRESS\n001,\x85invalid\n", "not UTF-8"),
    ],
)
def test_csv_header_validation(tmp_path: Path, content: bytes, expected: str) -> None:
    """Reject unsupported encodings, required field loss and duplicate headers."""
    file = tmp_path / "invalid.csv"
    file.write_bytes(content)
    with pytest.raises(AssessmentError, match=expected):
        build(file, tmp_path / "derived", 256, 1)


def test_profile_drift_values_dates_and_statistics(
    source_file: Path, tmp_path: Path
) -> None:
    """Preserve raw zeroes and blanks, classify types, and calculate exact statistics."""
    result = build(source_file, tmp_path / "derived", 256, 1)
    assert result.rejected_rows == 0
    assert result.layout.columns[:2] == ["PARID", "ALT_ID"]
    with open_warehouse(result.path, 256, 1) as connection:
        profiles = {
            str(column["column"]): column
            for column in profile(
                connection,
                ["PROPERTYZIP", "BEDROOMS", "FINISHEDLIVINGAREA", "SALEDATE"],
                {},
                None,
            )
        }
        assert profiles["PROPERTYZIP"]["inferred_type"] == "text"
        assert profiles["PROPERTYZIP"]["examples"] == ["00111"] * 3
        assert profiles["BEDROOMS"]["null"] == 2
        assert profiles["BEDROOMS"]["median"] == 3.5
        assert profiles["SALEDATE"]["invalid"] == 1
        quality_result = quality(connection, result.layout.columns, 2026)
        assert quality_result["duplicate_original_rows"] == 0
        assert rows(connection, "SELECT PARID FROM assessment WHERE _source_row=1") == [
            {"PARID": "0230K00012000000"}
        ]


def test_parcels_preserve_variants_and_partial_multiparcel(
    source_file: Path, tmp_path: Path
) -> None:
    """Exercise independent exact and alternate evidence, ambiguity and missing properties."""
    assert parcel_key("0001-C-00037-000A-00").key == "0001C00037000A00"
    assert parcel_key("230-K-12").key == "0230K00012"
    assert parcel_key("230-K-12 extra").key is None
    result = build(source_file, tmp_path / "derived", 256, 1)
    source = tmp_path / "sheriff.jsonl"
    items = [
        {
            "id": 1,
            "sale_number": "1",
            "address": "14 MAIN ST",
            "municipality": "TOWN",
            "zip": "00111",
            "parcel_ids": ["230-K-12", "465-R-86", "nonstandard"],
            "published": True,
            "upcoming": True,
        },
        {
            "id": 2,
            "sale_number": "2",
            "address": "",
            "municipality": "",
            "zip": "",
            "parcel_ids": ["0173G00275000000", "LEGACY1"],
            "published": True,
            "upcoming": False,
        },
        {
            "id": 3,
            "sale_number": "3",
            "address": "",
            "municipality": "",
            "zip": "",
            "parcel_ids": [],
            "published": False,
            "upcoming": False,
        },
    ]
    source.write_text("\n".join(json.dumps(item) for item in items), encoding="utf-8")
    with open_warehouse(result.path, 256, 1) as connection:
        load_sheriff(connection, source, len(items))
        shape = patterns(connection, result.layout.columns, sheriff=True)
        decisions = match(connection, result.layout.columns, tmp_path)
        assert shape["sheriff_scopes"] == [
            {
                "scope": "historical",
                "properties": 3,
                "distinct_raw_ids": 5,
                "parcel_occurrences": 5,
                "missing_parcels": 1,
                "empty_arrays": 1,
                "multiparcel": 2,
                "duplicate_within_property": 0,
                "missing_address": 2,
                "missing_municipality": 2,
                "missing_zip": 2,
            },
            {
                "scope": "published",
                "properties": 2,
                "distinct_raw_ids": 5,
                "parcel_occurrences": 5,
                "missing_parcels": 0,
                "empty_arrays": 0,
                "multiparcel": 2,
                "duplicate_within_property": 0,
                "missing_address": 1,
                "missing_municipality": 1,
                "missing_zip": 1,
            },
            {
                "scope": "upcoming_active",
                "properties": 1,
                "distinct_raw_ids": 3,
                "parcel_occurrences": 3,
                "missing_parcels": 0,
                "empty_arrays": 0,
                "multiparcel": 1,
                "duplicate_within_property": 0,
                "missing_address": 0,
                "missing_municipality": 0,
                "missing_zip": 0,
            },
        ]
        outcomes = decisions["property_outcomes"]
        assert isinstance(outcomes, list)
        assert {
            "scope": "historical",
            "result": "partially_matched",
            "properties": 1,
            "multiparcel": 1,
        } in outcomes
        assert decisions["normalization_collisions"] == {"colliding_sheriff_keys": 1}
    detail = (tmp_path / "parcel_match_details.csv").read_text(encoding="utf-8")
    assert "0173G00275000000" in detail and "unsupported" in detail
    assert "0465R00086000A00" in (tmp_path / "ambiguous_matches.csv").read_text(
        encoding="utf-8"
    )


def test_cli_reports_when_database_is_unconfigured(
    source_file: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Local profiling succeeds, and a disabled database yields explicit county-only results."""
    monkeypatch.setenv("POSTGRES_URL", "")
    root = ["--data-dir", str(tmp_path), "assessments"]
    assert (
        main([*root, "profile", "--file", str(source_file), "--sample-size", "2"]) == 0
    )
    assert main([*root, "analyze-parcels", "--file", str(source_file)]) == 1
    assert main([*root, "report", "--file", str(source_file)]) == 0
    reports = tmp_path / "reports" / "assessments"
    profile_path = next(reports.glob("*/dataset_profile.json"))
    payload = json.loads(profile_path.read_bytes())
    assert payload["records"] == 4 and payload["sample_size"] == 2
    assert payload["columns"][0]["records"] == 2
    parcel_path = next(reports.glob("*/parcel_patterns.json"))
    assert json.loads(parcel_path.read_bytes())["sheriff_available"] is False
    assert next(reports.glob("*/consolidated.json")).is_file()
    changed = tmp_path / "changed.csv.gz"
    changed.write_bytes(gzip.compress(b"PARID,EXTRA_FIELD\n001,example\n"))
    assert main([*root, "inspect", "--file", str(changed)]) == 0
    last = sorted(reports.glob("*/dataset_inspection.json"))[-1]
    inspection = json.loads(last.read_bytes())
    assert inspection["compression"] == "gzip"
    assert inspection["schema_change"]["added_columns"] == ["EXTRA_FIELD"]
    assert "ALT_ID" in inspection["schema_change"]["removed_columns"]


@pytest.mark.postgres
def test_postgres_stream_is_read_only(
    postgres_engine: Engine,
    postgres_database: Database,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Assert read-only status on the actual SQLAlchemy connection used by the export."""
    auction = date(2026, 12, 12)
    doc = postgres_database.register(
        Candidate.model_validate(
            {"url": "https://example.com/list.pdf", "kind": "listings"}
        ),
        "d" * 64,
        10,
        Path("seed.pdf"),
        datetime.now(UTC),
        DocumentMetadata(DocumentType.LISTINGS, auction, 1),
    )
    sale = SaleRecord(
        sale_number="1DEC26",
        case_number="MG-26-01",
        sale_date=auction,
        source_page_number=1,
        source_end_page_number=1,
        sale_status=SaleStatus.ACTIVE,
        properties=[Property(parcel_ids=["230-K-12", "465-R-86"])],
    )
    postgres_database.save_attempt(
        doc.id,
        ParseResult(
            kind=DocumentType.LISTINGS, sale_date=auction, page_count=1, records=[sale]
        ),
        Path("seed.pdf"),
        "test",
    )
    visited: list[str] = []

    def observe(
        connection: Connection,
        clause: object,
        multiparams: Sequence[object],
        params: object,
        execution_options: object,
    ) -> None:
        if "SELECT row_to_json" in str(clause):
            setting = text(
                "SELECT current_setting('transaction_read_only')"
            ).execution_options(stream_results=False)
            visited.append(str(connection.execute(setting).scalar_one()))

    event.listen(postgres_engine, "before_execute", observe)
    monkeypatch.setattr(
        "sheriff_pipeline.assessments.matching.create_database_engine",
        lambda _url, _schema: postgres_engine,
    )
    settings = Settings.model_validate(
        {
            "POSTGRES_URL": postgres_engine.url.render_as_string(hide_password=False),
            "POSTGRES_SCHEMA": configured_schema(postgres_engine),
        }
    )
    try:
        file = tmp_path / "sheriff.jsonl"
        assert export_sheriff(settings, file, auction) == 1
        assert visited == ["on"]
    finally:
        event.remove(postgres_engine, "before_execute", observe)
    row = json.loads(file.read_bytes())
    assert (
        row["published"]
        and row["upcoming"]
        and row["parcel_ids"] == ["230-K-12", "465-R-86"]
    )


def test_assessment_pages_with_missing_local_results(tmp_path: Path) -> None:
    """Every new page renders without assessment files or PostgreSQL."""
    pytest.importorskip("streamlit")
    from streamlit.testing.v1 import AppTest

    for name, title in (
        ("sources", "Assessment sources"),
        ("explorer", "Assessment data explorer"),
        ("dictionary", "Assessment data dictionary"),
        ("quality", "Assessment data quality"),
        ("matching", "Parcel matching analysis"),
        ("report", "Assessment profiling report"),
    ):
        app = AppTest.from_string(
            "from pathlib import Path\n"
            "from admin.ui import Context\n"
            "from admin.pages import assessments\n"
            "from sheriff_pipeline.settings import Settings\n"
            f"assessments.{name}(Context(Settings.model_validate({{'SHERIFF_DATA_DIR': {str(tmp_path)!r}, 'POSTGRES_URL': None}}), True))"
        ).run()
        assert not app.exception
        assert app.title[0].value == title
        assert app.warning or app.info
