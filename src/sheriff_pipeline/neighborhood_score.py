"""Experimental v1 peer rankings for complete annual market observations."""

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum


class Activity(StrEnum):
    """Public activity classifications."""

    VERY_HIGH = "Very High Activity"
    HIGH = "High Activity"
    MODERATE = "Moderate Activity"
    LOW = "Low Activity"
    VERY_LOW = "Very Low Activity"
    INSUFFICIENT = "Insufficient Data"


@dataclass(frozen=True)
class Components:
    """Turnover, year-over-year changes, and same-quarter volume momentum."""

    turnover: Decimal
    volume_growth: Decimal
    price_change: Decimal
    ppsf_change: Decimal
    momentum: Decimal

    def values(self) -> tuple[Decimal, ...]:
        """Return components in methodology order."""
        return (
            self.turnover,
            self.volume_growth,
            self.price_change,
            self.ppsf_change,
            self.momentum,
        )


@dataclass(frozen=True)
class Score:
    """Quantized score and midrank percentiles on a zero-to-one scale."""

    value: int
    classification: Activity
    percentiles: tuple[Decimal, ...]


@dataclass(frozen=True)
class Policy:
    """Version one requires every component and at least five comparable areas."""

    version: str = "experimental-market-activity-v1"
    weights: tuple[int, ...] = (30, 20, 20, 20, 10)
    minimum_sales: int = 20
    minimum_peers: int = 5

    def __post_init__(self) -> None:
        if (
            len(self.weights) != 5
            or sum(self.weights) != 100
            or min(self.weights) < 0
            or self.minimum_sales < 1
            or self.minimum_peers < 2
        ):
            raise ValueError("Invalid score policy")


def rank_peers(
    peers: dict[str, tuple[int, int, Components | None]], policy: Policy = Policy()
) -> dict[str, Score | None]:
    """Rank one geography type, reporting period and boundary version at a time."""
    complete = {
        k: c.values()
        for k, (recent, prior, c) in peers.items()
        if c is not None
        and min(recent, prior) >= policy.minimum_sales
        and all(v.is_finite() for v in c.values())
    }
    results: dict[str, Score | None] = {k: None for k in peers}
    n = len(complete)
    if n < policy.minimum_peers:
        return results
    classifications = (
        Activity.VERY_LOW,
        Activity.LOW,
        Activity.MODERATE,
        Activity.HIGH,
        Activity.VERY_HIGH,
    )
    columns = list(zip(*complete.values(), strict=True))
    for key, values in complete.items():
        percentiles = tuple(
            (
                Decimal(sum(v < x for v in column))
                + Decimal(sum(v == x for v in column) - 1) / 2
            )
            / (n - 1)
            for x, column in zip(values, columns, strict=True)
        )
        weighted = (
            sum(p * w for p, w in zip(percentiles, policy.weights, strict=True)) / 100
        )
        value = min(10, 1 + int(weighted * 10))
        results[key] = Score(value, classifications[(value - 1) // 2], percentiles)
    return results
