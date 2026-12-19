"""Index arithmetic, frozen lineage, coverage and read-only capstone regressions."""

import csv
import json
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import event as sql_event
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.engine.interfaces import DBAPICursor, ExecutionContext
from test_transaction_ingestion import initialize
from test_transaction_market import clean_event

from sheriff_pipeline.assessments.csv_layout import file_hash
from sheriff_pipeline.transactions.market_rules import classify
from sheriff_pipeline.transactions.price_adjustment import (
    Unavailable,
    adjust,
    reference_quarter,
)
from sheriff_pipeline.transactions.price_evidence import (
    eligible_events,
    listing_snapshot,
    verify_listings,
    verify_market,
)
from sheriff_pipeline.transactions.price_indexes import (
    IndexBundle,
    IndexPoint,
    IndexSnapshot,
    Quarter,
    RawIndexFile,
    SeriesId,
    load_indexes,
    positive,
    quarterly,
)
from sheriff_pipeline.transactions.price_workflow import run_adjustment


def make_indexes(folder: Path) -> Path:
    """Archive minimal real provider layouts; normalization must match source bytes."""
    folder.mkdir(parents=True)
    snapshots = []
    retrieved = datetime(2026, 1, 2, 12, tzinfo=UTC)
    for series in SeriesId:
        points = []
        for month in range(1, 7):
            if series == SeriesId.SENSITIVITY and month < 4:
                continue
            if series == SeriesId.HPI and month not in (1, 4):
                continue
            points.append(
                IndexPoint(
                    period=date(2020, month, 1),
                    value=Decimal(150 if month < 4 else 180),
                )
            )
        path = folder / f"{series}.{'csv' if series == SeriesId.HPI else 'json'}"
        if series == SeriesId.HPI:
            path.write_text(
                "\n".join(
                    f'"Pittsburgh, PA",38300,2020,{Quarter.of(p.period).quarter},{p.value},( 1.0)'
                    for p in points
                )
            )
        else:
            path.write_text(
                json.dumps(
                    {
                        "status": "REQUEST_SUCCEEDED",
                        "message": [],
                        "Results": {
                            "series": [
                                {
                                    "seriesID": series,
                                    "data": [
                                        {
                                            "year": str(p.period.year),
                                            "period": f"M{p.period.month:02}",
                                            "value": str(p.value),
                                        }
                                        for p in points
                                    ],
                                }
                            ]
                        },
                    }
                )
            )
        snapshots.append(
            IndexSnapshot(
                series_id=series,
                provider="fixture",
                geography="fixture",
                frequency="Quarterly" if series == SeriesId.HPI else "Monthly",
                units="fixture",
                coverage="fixture",
                revision_policy="fixture",
                vintage="fixture retrieved January 2 2026",
                available_by=retrieved,
                availability_evidence="retrieval",
                files=[
                    RawIndexFile(
                        filename=path.name,
                        url="https://example.org/fixture",
                        sha256=file_hash(path),
                        retrieved_at=retrieved,
                    )
                ],
                points=points,
            )
        )
    (folder / "manifest.json").write_text(
        IndexBundle(series=snapshots).model_dump_json(indent=2)
    )
    return folder


def make_market(folder: Path) -> Path:
    """Three canonical events on two parcels, with repeat sales and later area."""
    private = folder / "private"
    private.mkdir(parents=True)
    events = []
    for ident, month, property_id, amount in [
        (1, 1, 1, 180000),
        (2, 4, 1, 200000),
        (3, 1, 2, 210000),
    ]:
        raw = clean_event().model_copy(
            update={
                "id": ident,
                "sold": date(2020, month, 1),
                "recorded": date(2020, 6, 1),
                "property_ids": [property_id],
                "parcel_ids": [f"0001A0000{property_id}000000"],
                "amount": Decimal(amount),
                "reported_amount": Decimal(amount),
            }
        )
        events.append(classify(raw, date(2026, 1, 3)).model_dump_json())
    (private / "events.jsonl").write_text("\n".join(events))
    (private / "sources.csv").write_text("id,content_hash\n1," + "a" * 64 + "\n")
    (private / "listed.csv").write_text("property_id\n1\n2\n")
    (private / "features.csv").write_text(
        "property_id,source_id,observed,source_modified_at,downloaded_at,observed_until,class_code,area\n1,1,2020-02-01,2020-02-02,2020-02-03,,R,1100\n2,1,2019-01-01,2019-01-02,2019-01-03,,R,1200\n"
    )
    manifest = {
        "rule_version": "transaction-market-preview-v2",
        "snapshot": {
            "id": "fixture",
            "at": "2026-01-03T00:00:00Z",
            "read_only": "on",
            "events": 3,
        },
        "totals": {"events": 3, "eligible": 3},
        "source_rules": [{"source_id": 1, "source_hash": "a" * 64, "old_rule": "v1"}],
        "evidence_sha256": {p.name: file_hash(p) for p in private.iterdir()},
    }
    (folder / "summary.json").write_text(json.dumps(manifest))
    return folder


def make_listings(folder: Path, market: Path) -> Path:
    """Both parcels listed; April repeat sale falls after the March cutoff."""
    folder.mkdir(parents=True)
    (folder / "listings.csv").write_text(
        "property_id,sale_property_id,source_document_id,document_hash,auction,publication\n1,1,1,"
        + "b" * 64
        + ",2020-07-01,2020-03-01\n2,2,1,"
        + "b" * 64
        + ",2020-07-01,2020-02-01\n"
    )
    (folder / "manifest.json").write_text(
        json.dumps(
            {
                "snapshot": {
                    "id": "fixture",
                    "at": "2026-01-03T00:00:00Z",
                    "read_only": "on",
                    "events": 2,
                },
                "market_manifest_sha256": file_hash(market / "summary.json"),
                "listings_sha256": file_hash(folder / "listings.csv"),
            }
        )
    )
    return folder


def test_decimal_adjustment_and_calendar(tmp_path: Path) -> None:
    """Worked example, reference factor one, dates and nominal precision are exact."""
    bundle = load_indexes(make_indexes(tmp_path / "indexes"))
    snapshot = bundle.series[0]
    values = quarterly(snapshot)
    nominal = Decimal("180000.00")
    result = adjust(
        nominal,
        date(2020, 3, 31),
        Quarter.parse("2020-Q2"),
        snapshot,
        values,
        date(2026, 1, 3),
    )
    assert result.factor == Decimal("1.2") and result.price == Decimal("216000.00")
    assert nominal == Decimal("180000.00")
    assert (
        adjust(
            nominal,
            date(2020, 4, 1),
            Quarter.parse("2020Q2"),
            snapshot,
            values,
            date(2026, 1, 3),
        ).factor
        == 1
    )
    assert str(Quarter.of(date(2020, 12, 31))) == "2020Q4"
    assert str(Quarter.of(date(2021, 1, 1))) == "2021Q1"
    assert str(reference_quarter(bundle, None, date(2026, 1, 3))) == "2020Q2"
    precise = adjust(
        Decimal("0.01"),
        date(2020, 1, 1),
        Quarter.parse("2020Q2"),
        snapshot,
        {"2020Q1": Decimal(3), "2020Q2": Decimal(5)},
        date(2026, 1, 3),
    )
    assert (
        precise.price == Decimal("0.02")
        and precise.factor is not None
        and len(str(precise.factor)) == 51
    )


@pytest.mark.parametrize("value", ["0", "-1", "NaN", "Infinity", "oops"])
def test_invalid_indexes(value: str) -> None:
    with pytest.raises(ValueError):
        positive(value)


def test_incomplete_and_duplicate_months(tmp_path: Path) -> None:
    snapshot = load_indexes(make_indexes(tmp_path / "indexes")).series[1]
    snapshot.points = [p for p in snapshot.points if p.period.month != 2]
    assert "2020Q1" not in quarterly(snapshot)
    assert quarterly(snapshot)["2020Q2"] == 180
    snapshot.points.append(snapshot.points[0])
    with pytest.raises(ValueError, match="Duplicate"):
        quarterly(snapshot)


def test_cutoff_and_missing_coverage(tmp_path: Path) -> None:
    snapshot = load_indexes(make_indexes(tmp_path / "indexes")).series[0]
    values = quarterly(snapshot)
    args = (
        Decimal(180000),
        date(2020, 1, 1),
        Quarter.parse("2020Q2"),
        snapshot,
        values,
        date(2026, 1, 3),
    )
    assert adjust(*args, cutoff=date(2021, 1, 1)).reason == Unavailable.VINTAGE
    assert adjust(*args, cutoff=date(2026, 1, 2)).price == 216000
    assert (
        adjust(
            Decimal(1),
            date(2020, 9, 1),
            Quarter.parse("2020Q2"),
            snapshot,
            values,
            date(2026, 1, 3),
        ).reason
        == Unavailable.SALE_GAP
    )
    assert (
        adjust(
            Decimal(1),
            date(2020, 1, 1),
            Quarter.parse("2099Q1"),
            snapshot,
            values,
            date(2026, 1, 3),
        ).reason
        == Unavailable.FUTURE_REFERENCE
    )


def test_frozen_workflow_and_offline_replay(tmp_path: Path) -> None:
    """Repeat events survive, recording dates are ignored and denominators match."""
    market = make_market(tmp_path / "market")
    indexes = make_indexes(tmp_path / "indexes")
    listings = make_listings(tmp_path / "listings", market)
    first = run_adjustment(tmp_path, market, indexes, listings, today=date(2026, 1, 3))
    second = run_adjustment(tmp_path, market, indexes, listings, today=date(2026, 1, 3))
    a = json.loads(first.read_bytes())
    b = json.loads(second.read_bytes())
    assert a["output_sha256"] == b["output_sha256"]
    assert a["totals"] == {"events": 3, "unique_events": 3, "distinct_parcels": 2}
    assert a["coverage"][0]["adjusted"] == 3 and a["coverage"][2]["adjusted"] == 1
    for coverage in a["coverage"]:
        assert coverage["adjusted"] + coverage["unavailable"] == 3
        assert coverage["median_denominator"] == coverage["adjusted"]
    assert a["cpi_sensitivity"]["matched_events"] == 1
    assert a["cpi_sensitivity"]["nominal_median"] == "200000.00"
    assert a["d610"]["membership"]["eligible_events"] == 3
    assert a["d610"]["pre_listing"]["eligible_events"] == 2
    assert a["d610"]["pre_listing"]["historical_area_events"] == 1
    assert a["d610"]["pre_listing"]["later_proxy_events"] == 1
    with (first.parent / "private/adjusted-sales.csv").open(newline="") as stream:
        output = list(csv.DictReader(stream))
    assert output[0]["hpi_price"] == "216000.00" and output[0]["nominal"] == "180000"
    assert output[0]["sale_quarter"] == "2020Q1"  # recording date was June
    assert output[0]["sensitivity_price"] == "" and output[0]["sensitivity_reason"]


def test_evidence_mismatch_and_bundle_rejection(tmp_path: Path) -> None:
    market = make_market(tmp_path / "market")
    manifest = verify_market(market)
    path = market / "private/events.jsonl"
    original = path.read_text()
    path.write_text(original + "\n")
    with pytest.raises(ValueError, match="hash mismatch"):
        verify_market(market)
    path.write_text(original)
    data = [json.loads(line) for line in original.splitlines()]
    data[0]["parcel_ids"].append("bundle-second-parcel")
    path.write_text("\n".join(json.dumps(row) for row in data))
    with pytest.raises(ValueError, match="single-parcel"):
        list(eligible_events(market, manifest))
    data[0]["parcel_ids"].pop()
    data[0]["source_hash"] = "f" * 64
    path.write_text("\n".join(json.dumps(row) for row in data))
    with pytest.raises(ValueError, match="source hash"):
        list(eligible_events(market, manifest))


def test_listing_supplement_is_read_only(
    postgres_engine: Engine, tmp_path: Path
) -> None:
    """Only SELECT/SET reach disposable PostgreSQL; the supplement verifies on replay."""
    initialize(postgres_engine)
    market = make_market(tmp_path / "market")
    statements: list[str] = []

    def observe(
        connection: Connection,
        cursor: DBAPICursor,
        statement: str,
        parameters: object,
        context: ExecutionContext,
        executemany: bool,
    ) -> None:
        statements.append(statement.split()[0].upper())

    sql_event.listen(postgres_engine, "before_cursor_execute", observe)
    try:
        folder = listing_snapshot(postgres_engine, tmp_path, market)
    finally:
        sql_event.remove(postgres_engine, "before_cursor_execute", observe)
    assert set(statements) <= {"SET", "SELECT"}
    assert verify_listings(folder, market).snapshot.read_only == "on"


def test_archive_integrity_and_duplicate_events(tmp_path: Path) -> None:
    """Changed raw inputs and repeated canonical IDs cannot silently enter a run."""
    indexes = make_indexes(tmp_path / "indexes")
    raw = next(indexes.glob("*.csv"))
    raw.write_text(raw.read_text() + "\n")
    with pytest.raises(ValueError, match="hash"):
        load_indexes(indexes)
    market = make_market(tmp_path / "market")
    manifest = verify_market(market)
    path = market / "private/events.jsonl"
    original = path.read_text()
    path.write_text(original + "\n" + original.splitlines()[0])
    with pytest.raises(ValueError, match="[Dd]uplicate"):
        list(eligible_events(market, manifest))


def test_cpi_mean_and_missing_reference(tmp_path: Path) -> None:
    """Only complete calendar quarters contribute, and missing references stay null."""
    bundle = load_indexes(make_indexes(tmp_path / "indexes"))
    cpi = bundle.series[1].model_copy(
        update={
            "points": [
                IndexPoint(period=date(2020, month, 1), value=Decimal(value))
                for month, value in [(1, 100), (2, 110), (3, 120), (4, 130)]
            ]
        }
    )
    assert quarterly(cpi) == {"2020Q1": Decimal(110)}
    result = adjust(
        Decimal(180000),
        date(2020, 1, 1),
        Quarter.parse("2020Q2"),
        cpi,
        quarterly(cpi),
        date(2026, 1, 3),
    )
    assert result.reason == Unavailable.REFERENCE_GAP and result.price is None


def test_area_categories_are_independent(tmp_path: Path) -> None:
    """A parcel can have both dated historical area and a later proxy observation."""
    market = make_market(tmp_path / "market")
    features = market / "private/features.csv"
    with features.open("a") as stream:
        stream.write("2,2,2021-01-01,2021-01-02,2021-01-03,,R,1250\n")
    manifest_path = market / "summary.json"
    manifest = json.loads(manifest_path.read_bytes())
    manifest["evidence_sha256"]["features.csv"] = file_hash(features)
    manifest_path.write_text(json.dumps(manifest))
    report = run_adjustment(
        tmp_path,
        market,
        make_indexes(tmp_path / "indexes"),
        make_listings(tmp_path / "listings", market),
        today=date(2026, 1, 3),
    )
    counts = json.loads(report.read_bytes())["d610"]["pre_listing"]
    assert counts["historical_area_events"] == 1
    assert counts["later_proxy_events"] == 2
    assert counts["area_overlap_events"] == 1


def test_price_dashboard_and_allowlisted_job(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Viewing reports and configuring archived replay never launches a job."""
    pytest.importorskip("streamlit")
    from streamlit.testing.v1 import AppTest

    from admin.jobs import JobRequest, Operation

    market = make_market(tmp_path / "reports/transactions/market-validation/fixture")
    indexes = make_indexes(tmp_path / "raw/transactions/price-indexes/fixture")
    listings = make_listings(
        tmp_path / "derived/transactions/price-listings/fixture", market
    )
    run_adjustment(tmp_path, market, indexes, listings, today=date(2026, 1, 3))
    monkeypatch.setenv("SHERIFF_DATA_DIR", str(tmp_path))
    app = AppTest.from_string(
        "from admin.pages.transaction_prices import price_reports\n"
        "from admin.ui import Context\n"
        "from sheriff_pipeline.settings import load_settings\n"
        "price_reports(Context(load_settings(),True))",
        default_timeout=20,
    ).run()
    assert not app.exception
    for view in ("Missing periods", "Annual comparisons"):
        app.selectbox(key="price-table").select(view).run()
        assert not app.exception
    app.toggle(key="price-configure").set_value(True).run()
    assert not app.exception
    assert not (tmp_path / "admin-jobs").exists()
    args = JobRequest(
        operation=Operation.TX_ADJUST,
        data_dir=tmp_path,
        market_evidence=market,
        index_archive=indexes,
        listing_evidence=listings,
        reference_quarter="2020Q2",
        price_skip_db=True,
    ).arguments()
    assert "--skip-db" in args and "--indexes" in args
    assert "--listing-evidence" in args and "2020Q2" in args
