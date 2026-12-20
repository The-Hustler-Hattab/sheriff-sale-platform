"""Frozen coefficients, eligibility checks and parcel-held-out historical errors."""

import csv
import hashlib
import hmac
import json
import math
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from statistics import mean, median
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict

VERSION = "countywide_ols_fhfa_2026q3_v1"


class ProviderMetadata(BaseModel):
    """Publication metadata shared across estimator implementations."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    version: str
    basis: str
    method: str
    currency: Literal["USD"]


class Manifest(ProviderMetadata):
    """Immutable model identity and expected archive provenance."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    version: str
    feature: Literal["finished_living_area_sqft"]
    units: Literal["sqft"]
    currency: Literal["USD"]
    basis: str
    slope_per_sqft: Decimal
    intercept: Decimal
    archive_digest: str
    method: str


def digest(path: Path) -> str:
    """Hash the original file bytes."""
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def manifest() -> Manifest:
    """Read the single registered v1 coefficient artifact."""
    return Manifest.model_validate_json(
        Path(__file__).with_name(VERSION + ".json").read_bytes()
    )


def cents(amount: Decimal) -> Decimal:
    """Round a final dollar amount once, half up."""
    return amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class Features:
    """Latest observation attached to an approved, singular county identity."""

    property_id: int
    parcel: str
    area: Decimal | None
    observed: date | None
    kind: str | None


@dataclass(frozen=True)
class Estimate:
    """Provider-independent scoring result."""

    point: Decimal | None = None
    lower: Decimal | None = None
    upper: Decimal | None = None
    reason: str | None = None
    range_reason: str | None = None
    diagnostics: tuple[str, ...] = field(default=(), repr=False)


class Estimator(Protocol):
    """Providers return one complete point/interval combination per observation."""

    @property
    def metadata(self) -> ProviderMetadata: ...

    def time_key(self, f: Features, as_of: date, age: int) -> str: ...

    def score(self, f: Features, as_of: date, age: int, minimum: int) -> Estimate: ...


@dataclass(frozen=True)
class Residual:
    parcel: str
    ratio: float
    observed: float
    predicted: float
    area: float
    prelisting: bool


def factors(
    rows: list[Residual], omit: str, minimum: int
) -> tuple[float, float] | None:
    """Inverse weighted CDF of log errors with one total vote per reference parcel."""
    ref = [r for r in rows if r.parcel != omit]
    counts = Counter(r.parcel for r in ref)
    if len(counts) < minimum:
        return None
    cumulative = 0.0
    low: float | None = None
    for r in sorted(ref, key=lambda r: r.ratio):
        cumulative += 1 / counts[r.parcel]
        if low is None and cumulative + 1e-10 >= 0.1 * len(counts):
            low = r.ratio
        if low is not None and cumulative + 1e-10 >= 0.9 * len(counts):
            return math.exp(low), math.exp(r.ratio)
    return None


def oldest(day: date, years: int) -> date:
    """Calendar-year age cutoff, including leap-day anniversaries."""
    try:
        return day.replace(year=day.year - years)
    except ValueError:
        return date(day.year - years, 2, 28)


class CountyEstimator:
    """Score only within observed training support using the frozen OLS equation."""

    def __init__(
        self,
        metadata: Manifest,
        limits: tuple[Decimal, Decimal],
        reference: list[Residual],
        key: bytes | None,
    ) -> None:
        self.metadata: Manifest = metadata
        self.limits: tuple[Decimal, Decimal] = limits
        self.reference: list[Residual] = reference
        self.key: bytes | None = key
        self._parcels: set[str] = {r.parcel for r in reference}
        self._cache: dict[tuple[str, int], tuple[float, float] | None] = {}

    def time_key(self, f: Features, as_of: date, age: int) -> str:
        """Change cache identity when an observation enters or leaves its freshness window."""
        if f.observed is None:
            return "missing"
        if f.observed > as_of:
            return "future"
        return "expired" if f.observed < oldest(as_of, age) else "current"

    def score(self, f: Features, as_of: date, age: int, minimum: int) -> Estimate:
        """Score the current area and use only other parcels for historical errors."""
        if f.kind != "RESIDENTIAL":
            return Estimate(reason="unsupported_property_type")
        if not f.observed:
            return Estimate(reason="missing_assessment_date")
        if f.observed > as_of:
            return Estimate(reason="future_assessment")
        if f.observed < oldest(as_of, age):
            return Estimate(reason="stale_assessment")
        if f.area is None:
            return Estimate(reason="missing_living_area")
        if not f.area.is_finite() or f.area <= 0:
            return Estimate(reason="invalid_living_area")
        if not self.limits[0] <= f.area <= self.limits[1]:
            return Estimate(reason="outside_training_support")
        raw = self.metadata.intercept + self.metadata.slope_per_sqft * f.area
        point = cents(raw)
        if point <= 0:
            return Estimate(reason="nonpositive_prediction")
        if not self.reference and self.key is None:
            return Estimate(point, range_reason="missing_reference_evidence")
        if self.key is None:
            return Estimate(point, range_reason="unverified_reference_crosswalk")
        subject = hmac.digest(
            self.key, ("parcel:" + f.parcel).encode(), "sha256"
        ).hex()[:24]
        cache_key = (subject if subject in self._parcels else "", minimum)
        if cache_key not in self._cache:
            self._cache[cache_key] = factors(self.reference, *cache_key)
        limits = self._cache[cache_key]
        if not limits:
            return Estimate(point, range_reason="insufficient_reference_parcels")
        low, high = (cents(raw * Decimal(str(v))) for v in limits)
        if not 0 < low <= point <= high or low == high:
            return Estimate(
                point,
                range_reason="invalid_historical_bounds",
                diagnostics=tuple(str(n) for n in (*limits, raw, low, high)),
            )
        return Estimate(point, low, high)


def load_evidence(folder: Path, keyfile: Path) -> CountyEstimator:
    """Check frozen provenance, support, event separation and external error fidelity."""
    m = manifest()
    if digest(folder / "manifest.json") != m.archive_digest:
        raise ValueError("Quarantined: archive manifest mismatch")
    archive = json.loads((folder / "manifest.json").read_bytes())
    for name in [
        "analysis-data.csv",
        "regression-results.json",
        "performance.csv",
        "specification.json",
        "data-dictionary.md",
    ]:
        if digest(folder / name) != archive["outputs"][name]:
            raise ValueError("Quarantined: changed " + name)
    fit = json.loads(
        (folder / "regression-results.json").read_bytes(), parse_float=Decimal
    )
    spec = json.loads((folder / "specification.json").read_bytes())
    if (
        (fit["slope_per_sqft"], fit["intercept"]) != (m.slope_per_sqft, m.intercept)
        or m.version != VERSION
        or m.basis != "Pittsburgh FHFA 2026 Q3"
        or m.method != "parcel_weighted_log_errors_v1"
        or spec["target"] != "FHFA 2026Q3 adjusted market price"
        or spec["predictor"] != "finished_living_area"
    ):
        raise ValueError("Quarantined: model specification mismatch")
    groups: dict[str, set[str]] = defaultdict(set)
    events: set[str] = set()
    counts: Counter[str] = Counter()
    training: list[Decimal] = []
    reference: list[Residual] = []
    with (folder / "analysis-data.csv").open(newline="", encoding="utf-8") as stream:
        for row in csv.DictReader(stream):
            group = row["analysis_cohort"]
            parcel = row["parcel_key"]
            event = row["transaction_key"]
            if (
                group not in {"train", "test", "external_all"}
                or event in events
                or not parcel
            ):
                raise ValueError("Quarantined: unexpected cohort or duplicate")
            events.add(event)
            groups[group].add(parcel)
            counts[group] += 1
            area = Decimal(row["finished_living_area"])
            price = Decimal(row["hpi_price"])
            if not area.is_finite() or not price.is_finite() or min(price, area) <= 0:
                raise ValueError("Quarantined: invalid reference input")
            if group == "train":
                training.append(area)
            if group == "external_all":
                raw = m.intercept + m.slope_per_sqft * area
                if raw <= 0:
                    raise ValueError(
                        "Quarantined: unexpected nonpositive external prediction"
                    )
                reference.append(
                    Residual(
                        parcel,
                        math.log(float(price / raw)),
                        float(price),
                        float(raw),
                        float(area),
                        row["documented_prelisting"].lower() == "true",
                    )
                )
    if (
        counts != {"train": 25818, "test": 37491, "external_all": 286}
        or len(groups["train"]) != 24911
        or len(groups["external_all"]) != 264
        or any(
            groups[a] & groups[b]
            for a, b in (
                ("train", "test"),
                ("train", "external_all"),
                ("test", "external_all"),
            )
        )
    ):
        raise ValueError("Quarantined: cohort mismatch")
    if (
        abs(mean(abs(r.predicted - r.observed) for r in reference) - 122200.502031)
        > 0.01
        or abs(mean(r.predicted - r.observed for r in reference) - 82342.5368198) > 0.01
    ):
        raise ValueError("Quarantined: external errors differ")
    key = keyfile.read_bytes() if keyfile.is_file() else None
    if (
        key is not None
        and hashlib.sha256(key).hexdigest() != archive["inputs"]["pseudonym_key"]
    ):
        raise ValueError("Quarantined: private crosswalk mismatch")
    return CountyEstimator(m, (min(training), max(training)), reference, key)


def backcheck(
    model: CountyEstimator, minimum: int
) -> dict[str, dict[str, int | float | None]]:
    """Evaluate events against errors from other parcels and report subgroup counts."""
    groups: dict[str, list[tuple[Residual, float, float]]] = defaultdict(list)
    for r in model.reference:
        limits = factors(model.reference, r.parcel, minimum)
        if not limits:
            continue
        lo, hi = (r.predicted * f for f in limits)
        names = [
            "all",
            "under_1000"
            if r.area < 1000
            else "1000_to_1999"
            if r.area < 2000
            else "2000_plus",
        ]
        if r.prelisting:
            names.append("documented_prelisting")
        for name in names:
            groups[name].append((r, lo, hi))
    return {
        name: {
            "events": len(items),
            "parcels": len({r.parcel for r, _, _ in items}),
            "coverage": mean(lo <= r.observed <= hi for r, lo, hi in items),
            "median_width": median(hi - lo for _, lo, hi in items),
            "mean_bias": mean(r.predicted - r.observed for r, _, _ in items),
            "lower_misses": sum(r.observed < lo for r, lo, _ in items),
            "upper_misses": sum(r.observed > hi for r, _, hi in items),
        }
        for name, items in groups.items()
    }
