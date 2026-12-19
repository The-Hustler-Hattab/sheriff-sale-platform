"""Countywide temporal joins, parcel separation, and replay integrity."""

import csv
import json
from datetime import date
from pathlib import Path

import duckdb
import pytest
from test_capstone import fixture_inputs

from sheriff_pipeline.assessments.csv_layout import file_hash
from sheriff_pipeline.transactions.countywide import build
from sheriff_pipeline.transactions.market_snapshot import write_json


def fixture(tmp_path: Path) -> tuple[Path, Path, Path, Path, Path, Path]:
    """Three frozen market events on two properties; second is sheriff linked."""
    prices, inventory, _, listings = fixture_inputs(tmp_path)
    market = tmp_path / "market"
    (inventory / "identities.csv").write_text(
        "property_id,parcel_id\n1,0001A00001000000\n2,0001A00002000000\n"
    )
    inv = json.loads((inventory / "manifest.json").read_bytes())
    inv["sha256"]["identities.csv"] = file_hash(inventory / "identities.csv")
    write_json(inventory / "manifest.json", inv)
    lm = json.loads((listings / "manifest.json").read_bytes())
    lm["inventory_sha256"] = file_hash(inventory / "manifest.json")
    write_json(listings / "manifest.json", lm)
    projection = tmp_path / "projection"
    projection.mkdir()
    with duckdb.connect() as c:
        c.execute(
            """COPY (SELECT * FROM (VALUES
          ('0001A00001000000',DATE '2019-01-01','R',1000,'Town',3,1,0,1950,2019,'old'),
          ('0001A00001000000',DATE '2020-02-01','C',1100,'Town',3,1,0,1950,2020,'new'),
          ('0001A00002000000',DATE '2021-01-01','R',1200,'Town',3,1,0,1950,2021,'future')
        ) AS t(parcel_id,observed,class_code,area,municipality,bedrooms,full_baths,half_baths,year_built,assessment_year,source_hash)) TO ? (FORMAT PARQUET)""",
            [str(projection / "features.parquet")],
        )
    write_json(
        projection / "manifest.json",
        {
            "market_manifest_sha256": file_hash(market / "summary.json"),
            "price_manifest_sha256": file_hash(prices / "summary.json"),
            "inventory_manifest_sha256": file_hash(inventory / "manifest.json"),
            "features_sha256": file_hash(projection / "features.parquet"),
        },
    )
    key = tmp_path / "key"
    key.write_bytes(b"test-key")
    return market, prices, inventory, listings, projection, key


def test_county_dataset_temporal_and_replay(tmp_path: Path) -> None:
    inputs = fixture(tmp_path)
    a = build(*inputs, tmp_path / "one", date(2020, 12, 31), date(2020, 3, 1))
    b = build(*inputs, tmp_path / "two", date(2020, 12, 31), date(2020, 3, 1))
    result = json.loads(a.read_bytes())
    assert result == json.loads(b.read_bytes())
    assert result["baseline"]["events"] == 3
    assert result["training_test_overlap_parcels"] == 0
    assert result["training_sheriff_overlap_parcels"] == 0
    with (a.parent / "countywide-events.csv").open(newline="") as source:
        events = list(csv.DictReader(source))
    assert len(events) == 3
    assert events[0]["quality_reason"] == "ready"
    assert events[1]["quality_reason"] == "nonresidential"
    assert events[2]["quality_reason"] == "missing_prior_assessment"
    assert not events[1]["event_partition"] and not events[2]["event_partition"]
    assert events[2]["later_residential_proxy"] == "true"
    assert events[0]["nominal"] == "180000"
    assert all("parcel_id" not in row for row in events)
    with (a.parent / "as-of-vintage-train-test.csv").open(newline="") as source:
        reader = csv.DictReader(source)
        assert not list(reader)
        assert "hpi_price" not in (reader.fieldnames or [])
        assert "later_residential_proxy" not in (reader.fieldnames or [])
    with (a.parent / "sheriff-listing-targets.csv").open(newline="") as source:
        targets = list(csv.DictReader(source))
    assert len(targets) == 2
    assert all(row["valuation_ready"] == "false" for row in targets)


def test_projection_hash_rejected(tmp_path: Path) -> None:
    inputs = fixture(tmp_path)
    with (inputs[4] / "features.parquet").open("ab") as stream:
        stream.write(b"altered")
    with pytest.raises(ValueError, match="lineage mismatch"):
        build(*inputs, tmp_path / "output", date(2020, 12, 31), date(2020, 3, 1))
