"""Comparative sample integrity, clustered contrasts and deterministic replay."""

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import statsmodels.api as sm  # type: ignore[import-untyped]  # Statsmodels has no typing metadata.

from sheriff_pipeline.transactions.comparative import (
    common_support,
    contrast,
    load_inputs,
    run,
)

ROOT = Path("data")
ARGS = (
    ROOT / "reports/transactions/countywide-residential/v11",
    ROOT / "reports/transactions/countywide-regression/v3",
    ROOT / "reports/transactions/capstone-backfill/20261215T013744Z-e72082d2",
    ROOT / "reports/transactions/d610-research/phase36-41-42",
)


def test_cluster_contrast_matches_statsmodels() -> None:
    """Independent explicit covariance contrast matches the library's t test."""
    x = np.tile(np.arange(1.0, 7.0), 4)
    g = np.repeat(np.arange(4), 6)
    s = np.tile([0, 0, 0, 1, 1, 1], 4)
    matrix = np.column_stack([np.ones(len(x)), x, s, x * s])
    y = 20 + 3 * x + 5 * s + 2 * x * s + np.sin(x + g)
    fit = (
        sm.OLS(y, matrix)
        .fit()
        .get_robustcov_results(cov_type="cluster", groups=g, use_t=True)
    )
    w = np.array([0.0, 1.0, 0.0, 1.0])
    actual = contrast(np.asarray(fit.params), np.asarray(fit.cov_params()), 3.0, w)
    expected = fit.t_test(w)
    assert actual["estimate"] == pytest.approx(
        float(np.asarray(expected.effect).item())
    )
    assert actual["p_two_sided"] == pytest.approx(
        float(np.asarray(expected.pvalue).item())
    )
    assert actual["ci_low"] == pytest.approx(float(expected.conf_int()[0, 0]))


def test_common_support_excludes_nonshared_strata() -> None:
    """Shared geography/year and common area range are checked before modeling."""
    sheriff = pd.DataFrame(
        {
            "sale_year": [2020] * 5 + [2021],
            "municipality": ["A"] * 5 + ["B"],
            "finished_living_area": [900, 1000, 1100, 1200, 1300, 900],
            "parcel_key": list("abcdef"),
        }
    )
    county = pd.DataFrame(
        {
            "sale_year": [2020] * 6 + [2019],
            "municipality": ["A"] * 6 + ["A"],
            "finished_living_area": [800, 950, 1050, 1150, 1250, 1400, 1000],
            "parcel_key": list("ghijklm"),
        }
    )
    s, c, report = common_support(sheriff, county)
    assert set(s.municipality) == {"A"} and set(c.sale_year) == {2020}
    assert report["shared_area_min"] == 950 and report["shared_area_max"] == 1250
    assert s.finished_living_area.between(900, 1300).all()
    assert c.finished_living_area.between(900, 1300).all()


def test_frozen_comparison_and_replay(tmp_path: Path) -> None:
    """Original 59 parcels survive and repeated county parcels cluster without overlap."""
    if not all(p.exists() for p in ARGS):
        pytest.skip("Frozen private evidence not installed")
    sheriff, county, _, _ = load_inputs(*ARGS)
    assert len(sheriff) == 59 and sheriff.parcel_key.nunique() == 59
    assert set(sheriff.parcel_key).isdisjoint(set(county.parcel_key))
    a = run(*ARGS, tmp_path / "one")
    b = run(*ARGS, tmp_path / "two")
    report = json.loads(a.read_bytes())
    assert report == json.loads(b.read_bytes())
    assert report["original_membership_matches"] is True
    assert report["sheriff_hc3_fhfa"]["estimate"] == pytest.approx(29.4771517917)
    assert report["interaction"]["contrasts"]["slope_difference"][
        "estimate"
    ] == pytest.approx(-172.734484018)
    assert json.loads((a.parent / "manifest.json").read_bytes()) == json.loads(
        (b.parent / "manifest.json").read_bytes()
    )
