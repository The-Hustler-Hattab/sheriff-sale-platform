"""Expansion cohort regression: strict sample and proxy stay disjoint."""

import json
from pathlib import Path

import pytest

from sheriff_pipeline.assessments.csv_layout import file_hash
from sheriff_pipeline.transactions.expansion import analyze

ROOT = Path("data")
ARGS = (
    ROOT / "reports/transactions/price-adjustments/20261215T010622Z-31469eb3",
    ROOT / "derived/transactions/capstone-discovery/inventory-v2",
    ROOT / "derived/transactions/capstone-assessments-v2",
    ROOT / "derived/transactions/capstone-listings",
    ROOT / "reports/transactions/d610-research/phase36-41-42",
)


def test_expansion_reproduces_without_reclassifying(tmp_path: Path) -> None:
    if not all(p.exists() for p in ARGS):
        pytest.skip("Private frozen evidence is unavailable")
    a = analyze(*ARGS, tmp_path / "one")
    b = analyze(*ARGS, tmp_path / "two")
    first = json.loads(a.read_bytes())
    second = json.loads(b.read_bytes())
    assert first == second
    assert first["documented_strict"]["parcels"] == 59
    assert first["results_supported_auction_proxy"]["strict_proxy_overlap_parcels"] == 0
    assert (
        first["results_supported_auction_proxy"]["proxy_within_five_years"]["parcels"]
        == 194
    )
    assert file_hash(ARGS[-1] / "manifest.json") == first["inputs"]["prior_research"]
