"""Real PostgreSQL regression coverage for transaction publication and financial grains."""

import csv
import gzip
import json
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.engine import Engine

from sheriff_pipeline.postgres import (
    application_relation,
    checked_connection,
    exclusive_run,
    upgrade_schema,
)
from sheriff_pipeline.transactions.ingestion import ingest
from sheriff_pipeline.transactions.operations import status
from sheriff_pipeline.transactions.transform import parsed_date, parsed_price


def write_source(path: Path, rows: list[dict[str, str]]) -> Path:
    """Create explicit complete source fixtures with the verified county fields."""
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    return path


def sale(parid: str = "0001A00001000000", **changes: str) -> dict[str, str]:
    """Return one independent market observation."""
    return {
        "PARID": parid,
        "SALEDATE": "2020-01-01",
        "RECORDDATE": "2020-01-02",
        "PRICE": "180000",
        "DEEDBOOK": "001",
        "DEEDPAGE": "002",
        "INSTRTYP": "DE",
        "INSTRTYPDESC": "DEED",
        "SALECODE": "0",
        "SALEDESC": "VALID SALE",
        **changes,
    }


def initialize(engine: Engine) -> None:
    """Install only the disposable test schema."""
    with checked_connection(engine) as c:
        upgrade_schema(c)


def test_bundle_updates_and_dry_run(postgres_engine: Engine, tmp_path: Path) -> None:
    """Count a three-parcel $180,000 deed once, with no invented allocations."""
    initialize(postgres_engine)
    rows = [sale(f"0001A0000{i}000000") for i in range(1, 4)]
    source = write_source(tmp_path / "bundle.csv", rows)
    preview = ingest(postgres_engine, tmp_path, source, dry_run=True)
    assert preview["new_events"] == 1
    assert status(postgres_engine)["transaction_sources"] == 0
    report = ingest(postgres_engine, tmp_path, source, expected=3)
    assert report["events"] == 1
    inventory = status(postgres_engine, validate=True)
    assert inventory["property_transactions"] == 1
    assert inventory["transaction_parcels"] == 3
    assert inventory["event_consideration_once"] == Decimal("180000.00")
    failures = inventory["integrity_failures"]
    assert isinstance(failures, dict)
    assert not any(failures.values())
    with postgres_engine.connect() as c:
        assert (
            c.scalar(
                text(
                    f"SELECT count(*) FROM {application_relation(c, 'transaction_parcels')} WHERE allocated_consideration IS NOT NULL"
                )
            )
            == 0
        )
    assert ingest(postgres_engine, tmp_path, source, expected=3)["idempotent"] is True
    assert (
        ingest(postgres_engine, tmp_path, source, dry_run=True)["new_observations"] == 0
    )
    changed = write_source(
        tmp_path / "correction.csv",
        [{**r, "PRICE": "190000.25", "RECORDDATE": "2020-01-03"} for r in rows],
    )
    assert ingest(postgres_engine, tmp_path, changed, expected=3)["new_events"] == 0
    inventory = status(postgres_engine, validate=True)
    assert inventory["event_consideration_once"] == Decimal("190000.25")
    assert inventory["transaction_source_rows"] == 6
    assert inventory["transaction_classifications"] == 2


def test_uncertainty_duplicates_repeat_and_failure(
    postgres_engine: Engine, tmp_path: Path
) -> None:
    """Preserve invalid values, repeat sales, duplicate evidence and prior publication."""
    initialize(postgres_engine)
    rows = [
        sale(),
        sale(),
        sale(SALEDATE="2021-01-01", RECORDDATE="2021-01-02"),
        sale(DEEDBOOK="", PRICE="bad", SALEDATE="bad"),
    ]
    source = write_source(tmp_path / "uncertain.csv", rows)
    report = ingest(postgres_engine, tmp_path, source, expected=4)
    assert report["events"] == 3
    assert report["duplicate_business_observations"] == 1
    assert report["findings_rows"] == 1
    bad = write_source(tmp_path / "partial.csv", [sale(DEEDBOOK="new")])
    with pytest.raises(ValueError, match="Complete-source"):
        ingest(postgres_engine, tmp_path, bad, expected=2)
    inventory = status(postgres_engine, validate=True)
    assert inventory["transaction_source_rows"] == 4
    assert inventory["property_transactions"] == 3
    with checked_connection(postgres_engine) as c, exclusive_run(c):
        with pytest.raises(RuntimeError, match="Another ingestion"):
            ingest(postgres_engine, tmp_path, source, dry_run=True)


def test_precise_parser() -> None:
    """Malformed values retain findings, while zero and missing stay distinct."""
    findings: list[str] = []
    assert parsed_price("1.001", findings) is None
    assert parsed_price("NaN", findings) is None
    assert parsed_price("0", findings) == Decimal("0.00")
    assert parsed_price("", findings) is None
    assert parsed_date("2020-02-30", "SALEDATE", findings) is None
    assert len(findings) == 3


def test_precedence_matching_explorer_and_rollback(
    postgres_engine: Engine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Annual evidence cannot supersede combined; failed replacement rolls back all grains."""
    from sqlalchemy.engine import Connection

    from sheriff_pipeline.assessments.csv_layout import file_hash
    from sheriff_pipeline.transactions import ingestion
    from sheriff_pipeline.transactions.explorer import TransactionFilters, browse
    from sheriff_pipeline.transactions.source import COMBINED

    initialize(postgres_engine)
    parid = "0001A0000100000X"
    with postgres_engine.begin() as c:
        c.execute(
            text(
                f"INSERT INTO {application_relation(c, 'properties')} (county_parid,is_active) VALUES (:p,false)"
            ),
            {"p": parid},
        )
    combined = write_source(
        tmp_path / "combined.csv",
        [
            sale(
                parid,
                FULL_ADDRESS="10 MAIN ST",
                MUNIDESC="PITTSBURGH",
                PROPERTYZIP="15201",
            )
        ],
    )
    metadata = {
        "dataset_id": "sales",
        "resource": {
            "id": COMBINED,
            "name": "combined",
            "url": "https://example.test/sales.csv",
            "format": "CSV",
            "last_modified": "2026-12-01T00:00:00Z",
            "record_count": 1,
        },
        "retrieved_at": "2026-12-02T00:00:00Z",
        "sha256": file_hash(combined),
        "bytes": combined.stat().st_size,
        "original_filename": "combined.csv",
        "stored_filename": "combined.csv",
        "duration_seconds": 0,
    }
    from sheriff_pipeline.assessments.source import Archive

    unverified = Archive.model_validate(metadata)
    unverified.resource.record_count = None
    (tmp_path / "metadata.json").write_text(unverified.model_dump_json())
    with pytest.raises(ValueError, match="Publication requires"):
        ingest(postgres_engine, tmp_path, combined)
    (tmp_path / "metadata.json").write_text(json.dumps(metadata))
    ingest(postgres_engine, tmp_path, combined)
    annual_dir = tmp_path / "annual"
    annual_dir.mkdir()
    annual = write_source(
        annual_dir / "annual.csv", [sale(parid, PRICE="999.50", SALECODE="99")]
    )
    # County validation changes alone remain the same identity; corrective codes
    # intentionally prevent automatic price-correction merges.
    annual = write_source(annual, [sale(parid, PRICE="180000.00", SALECODE="9")])
    annual_meta = {
        **metadata,
        "resource": {
            "id": "annual",
            "name": "annual",
            "url": "https://example.test/annual.csv",
            "format": "CSV",
            "record_count": 1,
            "last_modified": "2026-12-03T00:00:00Z",
        },
        "sha256": file_hash(annual),
        "bytes": annual.stat().st_size,
    }
    (annual_dir / "metadata.json").write_text(json.dumps(annual_meta))
    assert ingest(postgres_engine, tmp_path, annual)["new_events"] == 0
    inventory = status(postgres_engine)
    assert inventory["current_source_id"] == 1
    assert inventory["current_event_classifications"] == {"ELIGIBLE": 1}
    with postgres_engine.connect() as c:
        records = browse(
            c,
            TransactionFilters(
                parcel=parid,
                address="MAIN",
                municipality="PITTSBURGH",
                zip_code="15201",
                minimum=Decimal("170000"),
            ),
        )
        assert len(records) == 1
        assert not browse(c, TransactionFilters(address="' OR true --"))
        assert (
            c.scalar(
                text(
                    f"SELECT evidence->>'property_state' FROM {application_relation(c, 'transaction_parcels')}"
                )
            )
            == "inactive"
        )
    replacement_dir = tmp_path / "replacement"
    replacement_dir.mkdir()
    replacement = write_source(
        replacement_dir / "new.csv", [sale(parid, DEEDBOOK="new")]
    )
    from sheriff_pipeline.transactions.bulk import publish_classes

    original = publish_classes

    def fail(c: Connection, source_id: int) -> None:
        raise ValueError("Injected failure after business inserts")

    monkeypatch.setattr(ingestion, "publish_classes", fail)
    with pytest.raises(ValueError, match="Injected"):
        ingest(postgres_engine, tmp_path, replacement, expected=1)
    assert status(postgres_engine)["property_transactions"] == 1
    assert status(postgres_engine)["transaction_source_rows"] == 2
    monkeypatch.setattr(ingestion, "publish_classes", original)
    ingest(postgres_engine, tmp_path, replacement, expected=1)
    assert status(postgres_engine)["property_transactions"] == 2


def test_compression_classification_revision_and_readonly(
    postgres_engine: Engine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Dry-run planning enforces READ ONLY and correction decisions retain history."""
    from sqlalchemy.engine import Connection

    from sheriff_pipeline.transactions import ingestion

    initialize(postgres_engine)
    original = write_source(tmp_path / "original.csv", [sale()])
    compressed = tmp_path / "original.csv.gz"
    with gzip.open(compressed, "wb") as stream:
        stream.write(original.read_bytes())
    from sheriff_pipeline.transactions.bulk import reconcile

    def readonly(c: Connection) -> None:
        assert c.scalar(text("SHOW transaction_read_only")) == "on"
        reconcile(c)

    monkeypatch.setattr(ingestion, "reconcile", readonly)
    ingest(postgres_engine, tmp_path, compressed, dry_run=True)
    monkeypatch.setattr(ingestion, "reconcile", reconcile)
    assert status(postgres_engine)["transaction_sources"] == 0
    ingest(postgres_engine, tmp_path, compressed, expected=1)
    changed = write_source(
        tmp_path / "changed.csv", [sale(SALECODE="9", SALEDESC="OTHER")]
    )
    ingest(postgres_engine, tmp_path, changed, expected=1)
    result = status(postgres_engine, validate=True)
    assert result["property_transactions"] == 1
    assert result["transaction_classifications"] == 2
    assert result["current_event_classifications"] == {"REVIEW": 1}


def test_incomplete_reference_overlap_and_validation_failure(
    postgres_engine: Engine, tmp_path: Path
) -> None:
    """Normalize money across uncertain overlapping releases and detect canonical corruption."""
    from sheriff_pipeline.postgres import configured_schema
    from sheriff_pipeline.settings import Settings
    from sheriff_pipeline.transactions.commands import Options, execute

    initialize(postgres_engine)
    a = write_source(tmp_path / "a.csv", [sale(DEEDBOOK="", PRICE="180000")])
    b = write_source(tmp_path / "b.csv", [sale(DEEDBOOK="", PRICE="180000.0")])
    ingest(postgres_engine, tmp_path, a, expected=1)
    assert ingest(postgres_engine, tmp_path, b, expected=1)["new_events"] == 0
    assert status(postgres_engine)["property_transactions"] == 1
    with postgres_engine.begin() as c:
        c.execute(
            text(
                f"UPDATE {application_relation(c, 'property_transactions')} SET consideration=999"
            )
        )
    failures = status(postgres_engine, validate=True)["integrity_failures"]
    assert isinstance(failures, dict)
    assert failures["inconsistent_current_event"] == 1
    settings = Settings.model_validate(
        {
            "POSTGRES_URL": postgres_engine.url.render_as_string(hide_password=False),
            "POSTGRES_SCHEMA": configured_schema(postgres_engine),
            "SHERIFF_DATA_DIR": tmp_path,
        }
    )
    with pytest.raises(ValueError, match="validation failed"):
        execute(settings, tmp_path, Options(tx_command="validate"))


def test_reappearing_correction_versions_remain_reviewable(
    postgres_engine: Engine, tmp_path: Path
) -> None:
    """A release containing both old and corrected evidence cannot update one event twice."""
    initialize(postgres_engine)
    original = write_source(tmp_path / "first.csv", [sale()])
    changed = write_source(tmp_path / "second.csv", [sale(PRICE="190000")])
    ingest(postgres_engine, tmp_path, original, expected=1)
    ingest(postgres_engine, tmp_path, changed, expected=1)
    conflict = write_source(tmp_path / "both.csv", [sale(), sale(PRICE="190000")])
    result = ingest(postgres_engine, tmp_path, conflict, expected=2)
    assert result["new_events"] == 1
    assert result["conflicting_events"] == 2
    inventory = status(postgres_engine, validate=True)
    assert inventory["property_transactions"] == 2
    assert inventory["event_consideration_once"] is None
    failures = inventory["integrity_failures"]
    assert isinstance(failures, dict) and not any(failures.values())
