"""Retrospective model calculations, holdout validation and offline replay."""

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from sheriff_pipeline.transactions.county_regression import (
    filter_five,
    load_data,
    performance,
    run,
)

ROOT = Path("data")
ARGS = (
    ROOT / "reports/transactions/countywide-residential/v11",
    ROOT / "reports/transactions/price-adjustments/20261215T010622Z-31469eb3",
    ROOT / "derived/transactions/capstone-discovery/inventory-v2",
    ROOT / "derived/transactions/capstone-assessments-v2",
    ROOT / "derived/transactions/capstone-listings",
)


def test_performance_and_age_boundaries() -> None:
    """Signed errors and percentage bands have clear positive-observation denominators."""
    result = performance(pd.Series([100.0, 200.0]), np.array([110.0, 160.0]))
    assert result["mae"] == pytest.approx(25)
    assert result["mean_signed_error"] == pytest.approx(-15)
    assert result["within_10_pct"] == 50 and result["within_20_pct"] == 100
    frame = pd.DataFrame(
        {
            "assessment_date": ["2019-02-28", "2019-02-27"],
            "assessment_age_days": [1827, 1828],
        }
    )
    assert len(filter_five(frame)) == 1


def test_load_and_replay(tmp_path: Path) -> None:
    """Real frozen input has disjoint parcels, and two offline fits are identical."""
    if not all(x.exists() for x in ARGS):
        pytest.skip("Frozen private countywide evidence not installed")
    ready, internal, external, _ = load_data(ARGS[0])
    assert len(ready) == 76393 and len(external) == 353
    assert set(internal.parcel_key).isdisjoint(set(external.parcel_key))
    assert len(filter_five(ready)) == 68195
    one = run(*ARGS, tmp_path / "one")
    two = run(*ARGS, tmp_path / "two")
    a = json.loads(one.read_bytes())
    b = json.loads(two.read_bytes())
    assert a == b and a["training_events"] == 25818
    assert a["slope_per_sqft"] == pytest.approx(264.4858572532)
    training = pd.read_csv(one.parent / "analysis-data.csv")
    training = training.loc[training.analysis_cohort == "train"]
    design = np.column_stack((np.ones(len(training)), training.finished_living_area))
    target = training.hpi_price.to_numpy()
    coefficients = np.linalg.lstsq(design, target, rcond=None)[0]
    assert coefficients[1] == pytest.approx(a["slope_per_sqft"])
    residual = target - design @ coefficients
    cluster_ids, unique = pd.factorize(training.parcel_key)
    scores = np.zeros((len(unique), 2))
    np.add.at(scores, cluster_ids, design * residual[:, None])
    bread = np.linalg.inv(design.T @ design)
    covariance = bread @ (scores.T @ scores) @ bread
    covariance *= (
        len(unique) / (len(unique) - 1) * (len(training) - 1) / (len(training) - 2)
    )
    clustered = next(
        c
        for c in a["coefficients"]
        if c["covariance"] == "parcel_clustered" and c["term"] == "area_sqft"
    )
    assert np.sqrt(covariance[1, 1]) == pytest.approx(
        clustered["standard_error"], rel=1e-8
    )
    assert json.loads((one.parent / "manifest.json").read_bytes()) == json.loads(
        (two.parent / "manifest.json").read_bytes()
    )
