"""D610 membership, latest-sale selection, temporal area and local replay regressions."""

import csv
import json
from datetime import date
from pathlib import Path

import duckdb
import pytest
from sqlalchemy.engine import Engine
from test_price_adjustment import make_indexes, make_listings, make_market
from test_transaction_ingestion import initialize

from sheriff_pipeline.assessments.csv_layout import file_hash
from sheriff_pipeline.transactions.capstone import analyze, count, prepare, scenario
from sheriff_pipeline.transactions.capstone_listings import (
    ListingProperty,
    VerifiedListing,
    link_listings,
)
from sheriff_pipeline.transactions.capstone_sources import inventory_snapshot
from sheriff_pipeline.transactions.market_snapshot import write_json
from sheriff_pipeline.transactions.price_workflow import run_adjustment


def fixture_inputs(root: Path) -> tuple[Path, Path, Path, Path]:
    """Latest repeat sale has a newer nonresidential observation; older sale is usable."""
    market = make_market(root / "market")
    features = market / "private/features.csv"
    features.write_text(
        "property_id,source_id,observed,source_modified_at,downloaded_at,observed_until,class_code,area\n1,1,2026-01-01,2026-01-02,2026-01-02,,R,1500\n2,1,2026-01-01,2026-01-02,2026-01-02,,R,1600\n"
    )
    manifest = json.loads((market / "summary.json").read_bytes())
    manifest["evidence_sha256"]["features.csv"] = file_hash(features)
    write_json(market / "summary.json", manifest)
    frozen = make_listings(root / "frozen", market)
    listing_path = frozen / "listings.csv"
    listing_path.write_text(
        listing_path.read_text().replace("2020-03-01", "2020-07-01")
    )
    manifest = json.loads((frozen / "manifest.json").read_bytes())
    manifest["listings_sha256"] = file_hash(listing_path)
    write_json(frozen / "manifest.json", manifest)
    prices = run_adjustment(
        root, market, make_indexes(root / "indexes"), frozen, today=date(2026, 1, 3)
    ).parent
    inventory = root / "inventory"
    inventory.mkdir()
    (inventory / "approved.csv").write_text(
        "property_id,parcel_id,document_type,auction,municipality,current_municipality,case_number,sale_number,raw_parcel_id\n1,0001A00001000000,LISTINGS,2020-07-01,Town,Town,C1,S1,1-A-1\n2,0001A00002000000,RESULTS,2020-07-01,Town,Town,C2,S2,1-A-2\n"
    )
    (inventory / "documents.csv").write_text(
        "sale_date,document_type\n2020-07-01,LISTINGS\n2020-08-01,RESULTS\n"
    )
    write_json(
        inventory / "manifest.json",
        {
            "snapshot": {"read_only": "on"},
            "sha256": {p.name: file_hash(p) for p in inventory.glob("*.csv")},
        },
    )
    assessments = root / "assessments"
    assessments.mkdir()
    (assessments / "features.csv").write_text(
        "parcel_id,observed,class_code,area,municipality,source_hash\n0001A00001000000,2019-01-01,R,1100,Town,old\n0001A00001000000,2020-02-01,C,1200,Town,new\n0001A00002000000,2019-01-01,R,1300,Town,old\n"
    )
    write_json(
        assessments / "manifest.json",
        {
            "inventory_sha256": file_hash(inventory / "manifest.json"),
            "features_sha256": file_hash(assessments / "features.csv"),
        },
    )
    listings = root / "listings"
    listings.mkdir()
    (listings / "listings.csv").write_text(
        "property_id,parcel_id,auction,publication,source_hash\n"
    )
    refresh_listings(listings, inventory)
    return prices, inventory, assessments, listings


def refresh_listings(folder: Path, inventory: Path) -> None:
    """Update fixture lineage after intentional changes."""
    write_json(
        folder / "manifest.json",
        {
            "inventory_sha256": file_hash(inventory / "manifest.json"),
            "listings_sha256": file_hash(folder / "listings.csv"),
        },
    )


def test_selection_before_features_and_replay(tmp_path: Path) -> None:
    inputs = fixture_inputs(tmp_path)
    first = analyze(*inputs, tmp_path)
    second = analyze(*inputs, tmp_path)
    a = json.loads(first.read_bytes())
    b = json.loads(second.read_bytes())
    assert a["baseline"] == {
        "prelisting": {"events": 3, "parcels": 2},
        "strict": {"events": 0, "parcels": 0},
    }
    assert a["output_sha256"] == b["output_sha256"]
    groups = {
        x["selection"]: x
        for x in a["comparisons"]
        if x["scenario"] == "both" and x["maximum_age"] == "unrestricted"
    }
    assert groups["latest_eligible"]["selected"]["parcels"] == 2
    assert groups["latest_eligible"]["accepted"]["parcels"] == 1
    assert groups["latest_usable"]["accepted"]["parcels"] == 2
    with (first.parent / "analysis-both-latest_eligible-unrestricted.csv").open(
        newline=""
    ) as stream:
        output = list(csv.DictReader(stream))
    assert (
        len(output) == 2
        and "parcel_id" not in output[0]
        and "event_id" not in output[0]
    )
    assert any(r["sensitivity_price"] == "" for r in output)  # null index is retained
    assert all(r["later_proxy"] == "true" for r in output)


def test_duplicate_listings_and_same_day_cutoff(tmp_path: Path) -> None:
    prices, inventory, assessments, listings = fixture_inputs(tmp_path)
    row = "1,0001A00001000000,2020-07-01,2020-04-01,abc\n"
    with (listings / "listings.csv").open("a") as stream:
        stream.write(row + row)
    refresh_listings(listings, inventory)
    result = analyze(prices, inventory, assessments, listings, tmp_path)
    funnel = json.loads((result.parent / "funnel.json").read_bytes())
    same_day = next(
        x for x in funnel if x["scenario"] == "both" and x["stage"] == "on_listing_date"
    )
    prelisting = next(
        x
        for x in funnel
        if x["scenario"] == "both" and x["stage"] == "eligible_prelisting"
    )
    assert same_day["events"] == 1 and prelisting["events"] == 2
    assert prelisting["parcels"] == 2


def test_conflicting_approved_links_are_not_reused(tmp_path: Path) -> None:
    _, inventory, _, _ = fixture_inputs(tmp_path)
    with (inventory / "approved.csv").open("a") as stream:
        stream.write("2,0001A00002000000,RESULTS,2020-07-01,Town,Town,C1,S1,1-A-1\n")
    pdf = tmp_path / "fixture.pdf"
    pdf.write_bytes(b"fixture bytes; verified parsing tested separately")
    doc = VerifiedListing(
        path=pdf,
        sha256=file_hash(pdf),
        url="https://example.org/fixture.pdf",
        sale_date=date(2020, 7, 1),
        publication=date(2020, 6, 1),
        verified_listing=True,
        verification="fixture",
        properties=[
            ListingProperty(case_number="C1", sale_number="S1", parcel_ids=["1-A-1"])
        ],
    )
    result = link_listings(inventory, [doc, doc], tmp_path / "linked")
    manifest = json.loads((result / "manifest.json").read_bytes())
    assert manifest["counts"]["conflicting"] == 2
    assert manifest["counts"]["approved"] == 0
    assert manifest["counts"]["duplicate_occurrences"] == 1


def test_capstone_inventory_read_only(postgres_engine: Engine, tmp_path: Path) -> None:
    initialize(postgres_engine)
    folder = inventory_snapshot(postgres_engine, tmp_path / "inventory")
    assert (
        json.loads((folder / "manifest.json").read_bytes())["snapshot"]["read_only"]
        == "on"
    )


def test_altered_assessment_projection_rejected(tmp_path: Path) -> None:
    inputs = fixture_inputs(tmp_path)
    with (inputs[2] / "features.csv").open("a") as stream:
        stream.write("\n")
    with pytest.raises(ValueError, match="hash mismatch"):
        analyze(*inputs, tmp_path)


def test_same_day_latest_sales_are_ambiguous(tmp_path: Path) -> None:
    """Distinct same-day repeat events survive but cannot be arbitrarily chosen."""
    inputs = fixture_inputs(tmp_path)
    with duckdb.connect(str(tmp_path / "tie.duckdb")) as connection:
        connection.execute("SET threads=1")
        prepare(connection, *inputs)
        connection.execute(
            "UPDATE prices SET sale_date='2020-01-01' WHERE event_id='2'"
        )
        scenario(connection, "assessment_only")
        assert count(connection, "prelisting")["events"] == 3
        assert (
            count(
                connection,
                "evaluated",
                "sale_date::date=latest_sale AND same_day_events>1",
            )["events"]
            == 2
        )
        assert (
            count(
                connection,
                "evaluated",
                "sale_date::date=latest_sale AND same_day_events=1",
            )["parcels"]
            == 1
        )
