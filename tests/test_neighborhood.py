"""Geographic assignment and score policy regression checks."""

from decimal import Decimal

import pytest
from shapely.geometry import box

from sheriff_pipeline.neighborhood_boundaries import Area, Boundaries
from sheriff_pipeline.neighborhood_score import Components, rank_peers


def test_boundary_ambiguity() -> None:
    """Shared edges retain both candidates."""
    layer = Boundaries(
        [Area("1", "A", box(0, 0, 1, 1)), Area("2", "B", box(1, 0, 2, 1))]
    )
    assert layer.matches(1, 0.5) == ["1", "2"]
    assert layer.matches(0.5, 0.5) == ["1"]
    assert layer.matches(3, 3) == []
    with pytest.raises(ValueError):
        layer.matches(float("nan"), 0)


def test_score_bounds_and_suppression() -> None:
    """Exclude small samples and incomplete areas from all peer ranks."""
    peers: dict[str, tuple[int, int, Components | None]] = {}
    for i in range(5):
        value = Decimal(i)
        peers[str(i)] = (20, 20, Components(value, value, value, value, value))
    peers["small"] = (50, 19, peers["4"][2])
    peers["missing"] = (20, 20, None)
    scores = rank_peers(peers)
    assert scores["small"] is scores["missing"] is None
    low, high = scores["0"], scores["4"]
    assert low and high and low.value == 1 and high.value == 10
    assert scores == rank_peers(dict(reversed(peers.items())))
