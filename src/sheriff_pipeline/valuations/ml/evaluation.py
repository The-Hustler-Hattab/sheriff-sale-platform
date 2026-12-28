"""Held-label evaluation after atomic selection and calibration."""

import csv
import json
from pathlib import Path

import duckdb
import numpy as np

from sheriff_pipeline.valuations.commands import REPORT
from sheriff_pipeline.valuations.estimator import manifest

from .archive import verify
from .comparables import DATA
from .engine import SEED, Encoder, Mask, Table, Vector, predict
from .intervals import Bounds, interval_stats
from .provider import infer, load_bundle
from .study import commit, log, stats
from .training import latest, load_native


def metrics(y: Vector, p: Vector, ids: Vector) -> dict[str, float | None]:
    """Report dollar errors on all supplied observations without trimming."""
    e = p - y
    return dict(
        n=len(y),
        parcels=len(np.unique(ids)),
        **stats(y, p, ids),
        median_absolute=float(np.median(abs(e))),
        rmse=float(np.sqrt(np.mean(e**2))),
        r2=float(1 - np.mean(e**2) / np.var(y)) if np.var(y) > 0 else None,
        median_ratio=float(np.median(p / y)),
        p90=float(np.quantile(abs(e), 0.9)),
        p95=float(np.quantile(abs(e), 0.95)),
        **{
            f"within_{k}": float(np.mean(abs(e) / y <= k / 100))
            for k in (5, 10, 15, 20, 30)
        },
    )


def bootstrap(
    y: Vector, p: Vector, baseline: Vector, ids: Vector
) -> dict[str, list[float]]:
    """Paired 95% percentile intervals, resampling entire parcels."""
    _, ix, n = np.unique(ids, return_inverse=True, return_counts=True)
    rng = np.random.default_rng(SEED)
    out: dict[str, list[float]] = {}
    draws = rng.integers(0, len(n), (600, len(n)))
    for key, values in {
        "mae": abs(p - y),
        "bias": p - y,
        "improvement": abs(baseline - y) - abs(p - y),
    }.items():
        summed = np.bincount(ix, weights=values)
        out[key] = np.quantile(
            summed[draws].sum(axis=1) / n[draws].sum(axis=1), [0.025, 0.975]
        ).tolist()
    return out


def historical() -> dict[str, object]:
    """Independently recompute original OLS on its original FHFA dollar basis."""
    path = REPORT / "analysis-data.csv"
    verify(
        path, json.loads((REPORT / "manifest.json").read_bytes())["outputs"][path.name]
    )
    m = manifest()
    with duckdb.connect() as c:
        a = c.execute("select * from read_csv(?)", [str(path)]).fetchnumpy()
    y = np.asarray(a["hpi_price"], dtype=float)
    p = np.asarray(a["finished_living_area"], dtype=float) * float(
        m.slope_per_sqft
    ) + float(m.intercept)
    return {
        k: metrics(
            y[v],
            p[v],
            np.unique(a["parcel_key"], return_inverse=True)[1][v].astype(float),
        )
        for k, v in {
            "county": np.asarray(a["analysis_cohort"]) == "test",
            "external": np.asarray(a["analysis_cohort"]) == "external_all",
            "prelisting": np.asarray(a["documented_prelisting"], dtype=bool),
        }.items()
    }


def ridge(t: Table, fit: Mask, held: Mask) -> Vector:
    """Standardized multivariate ridge with training-only median imputation."""
    x = np.column_stack(
        [
            t[k]
            for k in [
                "area",
                "age",
                "bath_eq",
                "lot",
                "bedrooms",
                "stories",
                "rooms",
                "latitude",
                "longitude",
                "downtown",
                "assessment_days",
                "yr",
                "comp_estimate",
            ]
        ]
    )
    x = np.where(np.isnan(x), np.nanmedian(x[fit], axis=0), x)
    x = (x - x[fit].mean(axis=0)) / np.maximum(x[fit].std(axis=0), 0.00001)
    y = t["price"][fit]
    coef = np.linalg.solve(
        x[fit].T @ x[fit] + 10 * np.eye(x.shape[1]), x[fit].T @ (y - y.mean())
    )
    return np.asarray(x[held] @ coef + y.mean(), dtype=float)


def subsets(t: Table, mask: Mask) -> dict[str, Mask]:
    """Primary and retrospective transport cohorts and one-sale sensitivities."""
    county = t.is_group("test")[mask]
    ext = t.is_group("external")[mask]
    pre = ext & (t["prelisting"][mask] == 1)
    ids = t["property_id"][mask]
    return {
        "county": county,
        "last_county": latest(ids, county),
        "spatial": t.is_group("spatial")[mask],
        "external": ext,
        "future_external": ext & (t["era"][mask] == 5),
        "prelisting": pre,
        "latest_prelisting": latest(ids, pre),
    }


def groups(
    t: Table, mask: Mask, cohorts: dict[str, Mask], p: Vector, b: Bounds, path: Path
) -> None:
    """Emit group denominators and warn on sparse evidence."""
    truth = t["price"][mask]
    labels = {
        name: t.strings[name][mask]
        for name in ("municipality", "neighborhood", "subtype", "condition")
    }
    for key, breaks in {
        "price": [100000, 200000, 400000, 800000],
        "area": [1000, 1500, 2000, 3000],
        "age": [20, 50, 100],
        "assessment_days": [365, 1095, 1826],
        "comp_n": [1, 5, 20, 100, 500],
        "missing": [1, 2, 3],
    }.items():
        v = t[key][mask]
        names = (
            [f"<{breaks[0]}"]
            + [f"[{a},{end})" for a, end in zip(breaks[:-1], breaks[1:], strict=True)]
            + [">=" + str(breaks[-1])]
        )
        labels[key] = np.where(
            np.isnan(v), "unknown", np.array(names)[np.digitize(v, breaks)]
        )
    labels["yr"] = t["yr"][mask].astype(int).astype(str)
    labels["coordinates"] = np.isfinite(t["latitude"][mask]).astype(str)
    with path.open("x", newline="", encoding="utf8") as stream:
        w = csv.writer(stream)
        w.writerow(
            [
                "cohort",
                "feature",
                "group",
                "n",
                "small",
                "mae",
                "bias",
                "mdape",
                "coverage",
                "median_width",
                "interval_score",
            ]
        )
        for cohort in ("county", "external", "spatial", "prelisting"):
            for key, label in labels.items():
                for name in np.unique(label[cohorts[cohort]]):
                    which = cohorts[cohort] & (label == name)
                    e = p[which] - truth[which]
                    interval = interval_stats(
                        truth[which], (b[0][which], b[1][which]), 80
                    )
                    w.writerow(
                        [
                            cohort,
                            key,
                            name or "missing",
                            len(e),
                            len(e) < 30,
                            abs(e).mean(),
                            e.mean(),
                            np.median(abs(e) / truth[which]),
                            interval["coverage"],
                            interval["median_width"],
                            interval["score"],
                        ]
                    )


def evaluate(run: Path) -> None:
    """Open final populations once and calculate paired, basis-compatible metrics."""
    bundle = load_bundle(run)
    if (run / "evaluation.json").exists():
        return
    spec = json.loads((run / "manifest.json").read_bytes())
    verify(DATA / "features.parquet", spec["inputs"]["features.parquet"])
    t = Table.read(DATA / "features.parquet")
    fit = t.is_group("development")
    mask = (
        t.is_group("test")
        | t.is_group("external")
        | (t.is_group("spatial") & (t["era"] == 5))
    )
    if np.intersect1d(
        t["property_id"][mask], t["property_id"][fit | t.is_group("calibration")]
    ).size:
        raise ValueError("Holdout contamination")
    batch = infer(run, t, mask)
    enc = Encoder(bundle.features, bundle.levels)
    decision = json.loads((run / "validation.json").read_bytes())
    cat = (
        np.exp(predict(load_native(run / "challenger.cbm"), enc.cat_data(batch.matrix)))
        * decision["cat_smear"]
    )
    y = t["price"][mask]
    ids = t["property_id"][mask]
    area = t["area"][mask]
    m = manifest()
    ols = area * float(m.slope_per_sqft) + float(m.intercept)
    adj = t["adjusted"][mask]
    constant = np.full(len(y), np.median(t["price"][fit]))
    comp = t["comp_estimate"][mask]
    predictions = {
        "median": constant,
        "ppsf": area * np.median(t["price"][fit] / t["area"][fit]),
        "local": np.where(np.isfinite(comp), comp, constant),
        "ridge": ridge(t, fit, mask),
        "catboost": cat,
        "xgboost": batch.point,
    }
    cohorts = subsets(t, mask)
    report: dict[str, object] = {}
    for label, selected in cohorts.items():
        same = selected & np.isfinite(adj)
        results = {
            name: metrics(y[selected], p[selected], ids[selected])
            for name, p in predictions.items()
        }
        paired = {
            name: metrics(y[same], p[same], ids[same])
            for name, p in {**predictions, "ols": ols * y / adj}.items()
        }
        ranges = {
            key: interval_stats(
                y[selected], (lo[selected], hi[selected]), int(key[-2:])
            )
            for key, (lo, hi) in batch.intervals.items()
        }
        report[label] = dict(
            models=results,
            paired=paired,
            intervals=ranges,
            ols_ci=bootstrap(
                y[same], batch.point[same], ols[same] * y[same] / adj[same], ids[same]
            ),
            cat_ci=bootstrap(
                y[selected], batch.point[selected], cat[selected], ids[selected]
            ),
            no_comps=int(np.sum(selected & ~np.isfinite(comp))),
        )
    key = bundle.method + "80"
    groups(
        t, mask, cohorts, batch.point, batch.intervals[key], run / "subgroups.partial"
    )
    # Only compare OLS and nominal predictions where a dated FHFA conversion exists.
    difference = batch.point - ols * y / adj
    reference = np.abs(difference[cohorts["county"] & np.isfinite(adj)])
    high_gap = float(np.quantile(reference, 0.95))
    with (run / "large-disagreements.partial").open(
        "w", newline="", encoding="utf8"
    ) as stream:
        writer = csv.writer(stream)
        writer.writerow(
            ["property_id", "event_id", "xgb_nominal", "ols_nominal", "gap"]
        )
        for i in np.flatnonzero(cohorts["external"] & (np.abs(difference) >= high_gap)):
            writer.writerow(
                [
                    int(ids[i]),
                    int(t["event_id"][mask][i]),
                    batch.point[i],
                    round(ols[i] * y[i] / adj[i], 2),
                    round(difference[i], 2),
                ]
            )
    np.savez_compressed(
        run / "held.npz",
        event=t["event_id"][mask],
        actual=y,
        point=batch.point,
        cat=cat,
        low=batch.intervals[key][0],
        high=batch.intervals[key][1],
        longitude=t["longitude"][mask],
        latitude=t["latitude"][mask],
        county=cohorts["county"],
        external=cohorts["external"],
        spatial=cohorts["spatial"],
    )
    for file in ["subgroups", "large-disagreements"]:
        (run / f"{file}.partial").replace(run / f"{file}.csv")
    commit(
        run / "evaluation.json",
        {"historical": historical(), "results": report, "gap_cutoff": high_gap},
    )
    log("evaluated", location=str(run))
