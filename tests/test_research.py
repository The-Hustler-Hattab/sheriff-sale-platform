"""Regression sample validation and deterministic archived replay."""

import csv
import json
import shutil
from pathlib import Path

import pytest

from sheriff_pipeline.assessments.csv_layout import file_hash
from sheriff_pipeline.transactions.research import load_cohorts, run

EVIDENCE = Path("data/reports/transactions/capstone-backfill/20261215T013744Z-e72082d2")


def test_frozen_analysis_replay(tmp_path: Path) -> None:
    if not EVIDENCE.exists():
        pytest.skip("Local private capstone evidence is not installed")
    first = run(EVIDENCE, tmp_path / "one")
    second = run(EVIDENCE, tmp_path / "two")
    result = json.loads(first.read_bytes())
    assert result["n"] == 59
    assert result["slope"] == pytest.approx(26.0756744514)
    assert result["slope_p_two_sided"] == pytest.approx(0.1943183801)
    assert {p.name: file_hash(p) for p in first.parent.iterdir()} == {
        p.name: file_hash(p) for p in second.parent.iterdir()
    }


def test_hash_tampering_rejected(tmp_path: Path) -> None:
    if not EVIDENCE.exists():
        pytest.skip("Local private capstone evidence is not installed")
    for name in ("summary.json", "funnel.json", "analysis-both-latest_eligible-1y.csv"):
        shutil.copy(EVIDENCE / name, tmp_path / name)
    with (tmp_path / "analysis-both-latest_eligible-1y.csv").open("a") as f:
        f.write("\n")
    with pytest.raises(ValueError, match="hash mismatch"):
        load_cohorts(tmp_path)


@pytest.mark.parametrize("defect", ["duplicate", "late", "missing", "age", "same_day"])
def test_rejects_invalid_frozen_rows(tmp_path: Path, defect: str) -> None:
    """Rehashed malformed input must still fail domain checks."""
    if not EVIDENCE.exists():
        pytest.skip("Local private capstone evidence is not installed")
    for name in ("summary.json", "funnel.json", "analysis-both-latest_eligible-1y.csv"):
        shutil.copy(EVIDENCE / name, tmp_path / name)
    path = tmp_path / "analysis-both-latest_eligible-1y.csv"
    with path.open(newline="", encoding="utf-8") as source:
        reader = csv.DictReader(source)
        fields = reader.fieldnames or []
        data = list(reader)
    selected = next(row for row in data if row["accepted"] == "true")
    if defect == "duplicate":
        data[1]["parcel_key"] = data[0]["parcel_key"]
    elif defect == "late":
        selected["assessment_date"] = "2099-01-01"
    elif defect == "missing":
        selected["nominal"] = ""
    elif defect == "age":
        selected["assessment_date"] = "1900-01-01"
    else:
        selected["listing_cutoff"] = selected["sale_date"]
    with path.open("w", newline="", encoding="utf-8") as output:
        writer = csv.DictWriter(output, fieldnames=fields)
        writer.writeheader()
        writer.writerows(data)
    manifest = json.loads((tmp_path / "summary.json").read_bytes())
    manifest["output_sha256"][path.name] = file_hash(path)
    (tmp_path / "summary.json").write_text(json.dumps(manifest))
    with pytest.raises(ValueError):
        load_cohorts(tmp_path)
