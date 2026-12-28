"""A private, version-isolated batch provider compatible with the estimator contract."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path

import numpy as np
from pydantic import BaseModel, ConfigDict

from sheriff_pipeline.valuations.estimator import (
    Estimate,
    Features,
    ProviderMetadata,
    digest,
    oldest,
)

from .archive import verify
from .engine import Encoder, Mask, Table, Vector, predict
from .intervals import LEVELS, METHODS, Bounds, constrain
from .training import load_native


class Bundle(BaseModel):
    """Portable schema for the private estimator registry."""

    model_config = ConfigDict(frozen=True)
    version: str
    basis: str
    method: str
    files: dict[str, str]
    features: list[str]
    levels: dict[str, dict[str, int]]
    area: tuple[float, float]
    deltas: dict[str, float]
    smear: float


def load_bundle(run: Path) -> Bundle:
    """Reject missing, replaced or mis-versioned dependencies."""
    bundle = Bundle.model_validate_json((run / "frozen.json").read_bytes())
    for name, sha in bundle.files.items():
        verify(run / name, sha)
    if not bundle.version.endswith(bundle.files["point.ubj"][:12]):
        raise ValueError("Provider version mismatch")
    # Identical trees can carry different retransformation or interval parameters.
    return bundle.model_copy(
        update={"version": f"{bundle.version}_{digest(run / 'frozen.json')[:12]}"}
    )


@dataclass
class Batch:
    """Model outputs in row order and native log contributions when requested."""

    point: Vector
    intervals: dict[str, Bounds]
    shap: Vector
    matrix: Vector


def infer(
    run: Path,
    t: Table,
    mask: Mask,
    *,
    explain: bool = False,
    all_intervals: bool = True,
) -> Batch:
    """Score from raw engineered observations using only the frozen encoder."""
    artifact = load_bundle(run)
    enc = Encoder(artifact.features, artifact.levels)
    x = enc.apply(t, mask)
    m = enc.matrix(x)
    model = load_native(run / "point.ubj")
    log_price = predict(model, m)
    point = np.round(np.exp(log_price) * artifact.smear, 2)
    shap = np.empty((0, 0))
    if explain:
        shap = np.asarray(model.predict(m, pred_contribs=True), dtype=float)
        if not np.allclose(shap.sum(axis=1), log_price, atol=0.0001):
            raise ValueError("SHAP scale mismatch")
    intervals: dict[str, Bounds] = {}
    for level in LEVELS if all_intervals else (80,):
        raw = (point, point)
        if all_intervals or artifact.method != "split":
            q = [
                np.exp(predict(load_native(run / f"q{level}-{side}.ubj"), m))
                for side in range(2)
            ]
            raw = (q[0], q[1])
        for method in METHODS if all_intervals else (artifact.method,):
            key = f"{method}{level}"
            intervals[key] = constrain(point, raw, method, artifact.deltas[key])
    return Batch(point, intervals, shap, x)


@dataclass(frozen=True)
class Record:
    """Bind precomputed amounts to the exact approved assessment."""

    features: Features
    as_of: date
    estimate: Estimate


@dataclass(frozen=True)
class ShadowProvider:
    """No online training dependency or fallback to an area-only prediction."""

    metadata: ProviderMetadata
    identity: str
    support: tuple[float, float]
    records: dict[int, Record]

    def time_key(self, f: Features, as_of: date, age: int) -> str:
        """Use a distinct cache key for each model, feature release and day."""
        return f"{self.metadata.version}/{self.identity}/{as_of}/{age}/{f.property_id}"

    def score(self, f: Features, as_of: date, age: int, minimum: int) -> Estimate:
        """Require a matching, fresh, single-parcel feature record."""
        row = self.records.get(f.property_id)
        if row is None or row.features != f or row.as_of != as_of:
            return Estimate(reason="unverified_features")
        if f.kind != "RESIDENTIAL":
            return Estimate(reason="unsupported_class")
        if f.observed is None or not oldest(as_of, age) <= f.observed <= as_of:
            return Estimate(reason="assessment_date")
        if f.area is None or not f.area.is_finite() or f.area <= 0:
            return Estimate(reason="invalid_area")
        if not self.support[0] <= float(f.area) <= self.support[1]:
            return Estimate(reason="outside_training_support")
        return row.estimate


def provider(run: Path, t: Table, mask: Mask, batch: Batch) -> ShadowProvider:
    """Wrap an immutable batch in the existing estimator protocol."""
    bundle = load_bundle(run)
    records: dict[int, Record] = {}
    lower, upper = batch.intervals[bundle.method + "80"]
    for j, i in enumerate(np.flatnonzero(mask)):
        f = Features(
            int(t["property_id"][i]),
            str(t.strings["parcel_id"][i]),
            Decimal(str(t["area"][i])),
            date.fromisoformat(t.strings["assessment_date"][i]),
            "RESIDENTIAL",
        )
        result = Estimate(
            Decimal(str(batch.point[j])), Decimal(str(lower[j])), Decimal(str(upper[j]))
        )
        records[f.property_id] = Record(
            f, date.fromisoformat(t.strings["valuation_date"][i]), result
        )
    return ShadowProvider(
        ProviderMetadata(
            version=bundle.version,
            basis=bundle.basis,
            method=bundle.method,
            currency="USD",
        ),
        digest(run / "frozen.json"),
        bundle.area,
        records,
    )
