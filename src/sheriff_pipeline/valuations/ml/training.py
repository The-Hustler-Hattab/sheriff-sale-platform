"""Development experiments, fixed native artifact and conformal calibration."""

import json
from importlib import import_module
from pathlib import Path

import numpy as np

from sheriff_pipeline.valuations.estimator import digest

from .engine import (
    DEFAULT,
    FULL,
    GROUPS,
    THREADS,
    Encoder,
    Mask,
    Native,
    Table,
    Vector,
    predict,
    train_cat,
    train_xgb,
)
from .intervals import LEVELS, METHODS, Bounds, choose, correction
from .study import commit, log, prepare, stats


def latest(ids: Vector, mask: Mask) -> Mask:
    """Choose the last observed event per property from date-ordered input."""
    rows = np.flatnonzero(mask)[::-1]
    output = np.zeros(len(ids), dtype=bool)
    output[rows[np.unique(ids[rows], return_index=True)[1]]] = True
    return output


def quantiles(
    enc: Encoder,
    x: Vector,
    y: Vector,
    test: object,
    level: int,
    folder: Path | None = None,
) -> Bounds:
    """Fit lower and upper conditional log-price quantiles with histogram trees."""
    result = []
    train = enc.matrix(x, np.log(y))
    for side, q in enumerate(((100 - level) / 200, (100 + level) / 200)):
        model = train_xgb(
            train,
            {**DEFAULT, "objective": "reg:quantileerror", "quantile_alpha": q},
            175,
        )
        if folder:
            model.save_model(str(folder / f"q{level}-{side}.ubj"))
        result.append(np.exp(predict(model, test)))
    return result[0], result[1]


def validate(run: Path, t: Table) -> None:
    """Run predeclared diagnostics on the last development fold without opening test."""
    winner = json.loads((run / "winner.json").read_bytes())
    fit = t.is_group("development") & (t["era"] < 3)
    val = (t["validation"] == 1) & (t["era"] == 3)
    y = t["price"][fit]
    actual = t["price"][val]
    ids = t["property_id"][val]
    results: dict[str, dict[str, float]] = {}
    for label, names in GROUPS.items():
        enc = Encoder.learn(t, fit, names)
        x = enc.apply(t, fit)
        test = enc.matrix(enc.apply(t, val))
        model = train_xgb(enc.matrix(x, np.log(y)), DEFAULT, 175)
        pred = np.exp(predict(model, test))
        results[label] = stats(actual, pred, ids)
        log("ablation", feature_group=label, mae=results[label]["mae"])
    enc = Encoder.learn(t, fit, FULL)
    x = enc.apply(t, fit)
    test = enc.matrix(enc.apply(t, val))
    smearing = winner["smear"]
    model = train_xgb(enc.matrix(x, np.log(y)), winner["params"], winner["trees"])
    point = np.round(np.exp(predict(model, test)) * smearing, 2)
    results["tuned"] = stats(actual, point, ids)
    base = np.where(np.isfinite(t["comp_estimate"]), t["comp_estimate"], np.median(y))
    conversion = t["adjusted"][val] / actual
    if not np.isfinite(conversion).all():
        raise ValueError("Inconsistent FHFA sample")
    targets = {
        "nominal": y,
        "log": np.log(y),
        "adjusted": t["adjusted"][fit],
        "log_adjusted": np.log(t["adjusted"][fit]),
        "residual": np.log(y / base[fit]),
        "winsor": np.log(np.clip(y, *np.quantile(y, [0.005, 0.995]))),
    }
    for name, target in targets.items():
        m = train_xgb(enc.matrix(x, target), DEFAULT, 175)
        p = predict(m, test)
        if name not in ("nominal", "adjusted"):
            multiplier = float(np.mean(np.exp(target - predict(m, enc.matrix(x)))))
            p = np.exp(p) * multiplier
        if "adjusted" in name:
            p = p / conversion
        if name == "residual":
            p = p * base[val]
        results["target_" + name] = stats(actual, p, ids)
    for n in (1, 5, 10, 20, 50):
        p = (
            np.where(t["comp_n"][val] >= n, t["comp_ppsf"][val], t["market_ppsf"][val])
            * t["area"][val]
        )
        results[f"minimum_{n}"] = stats(
            actual, np.where(np.isfinite(p), p, np.median(y)), ids
        )
    challenger = train_cat(enc, x, np.log(y), 325)
    raw_cat = np.exp(predict(challenger, enc.cat_data(enc.apply(t, val))))
    split = len(actual) // 2
    cat_smear = float(np.mean(actual[:split] / raw_cat[:split]))
    results["catboost"] = stats(
        actual[split:], raw_cat[split:] * cat_smear, ids[split:]
    )
    results["xgb_matched"] = stats(actual[split:], point[split:], ids[split:])
    bounds = quantiles(enc, x, y, test, 80)
    method, intervals = choose(actual, point, bounds, ids)
    # Learn support cutoffs and typical absolute percentage errors solely from validation.
    support = t["comp_n"][val]
    limits = np.quantile(support, [0.25, 0.75])
    errors = abs(point - actual) / actual
    partitions = np.digitize(support, limits)
    evidence = [
        dict(
            n=int(sum(partitions == i)), mdape=float(np.median(errors[partitions == i]))
        )
        for i in range(3)
    ]
    commit(
        run / "validation.json",
        dict(
            cat_smear=cat_smear,
            scores=results,
            n=len(y),
            validation=len(ids),
            method=method,
            intervals=intervals,
            support=limits.tolist(),
            errors=evidence,
            median_error=float(np.median(errors)),
            upper_error=float(np.quantile(errors, 0.75)),
        ),
    )


def load_native(path: Path) -> Native:
    """Load without executable pickle payloads."""
    model: Native = (
        import_module("catboost").CatBoostRegressor(thread_count=THREADS)
        if path.suffix == ".cbm"
        else import_module("xgboost").Booster(params={"nthread": THREADS})
    )
    model.load_model(str(path))
    return model


def freeze(run: Path, mode: str, device: str = "cpu") -> None:
    """Fit the final candidates and seal all model files before evaluation."""
    if (run / "frozen.json").exists():
        return
    path = prepare(run, mode, device)
    if not (run / "validation.json").exists():
        validate(run, Table.read(path, True))
    t = Table.read(path, calibrating=True)
    fit = t.is_group("development")
    cal = latest(t["property_id"], t.is_group("calibration"))
    if np.intersect1d(t["property_id"][fit], t["property_id"][cal]).size:
        raise ValueError("Calibration parcel overlap")
    winner = json.loads((run / "winner.json").read_bytes())
    decision = json.loads((run / "validation.json").read_bytes())
    enc = Encoder.learn(t, fit, FULL)
    train = enc.apply(t, fit)
    held = enc.apply(t, cal)
    target = t["price"][fit]
    truth = t["price"][cal]
    outputs: dict[str, float] = {}
    if not (run / "point.ubj").exists():
        model = train_xgb(
            enc.matrix(train, np.log(target)),
            winner["params"],
            winner["trees"],
            device=device,
        )
        model.save_model(str(run / "point.ubj"))
    matrix = enc.matrix(held)
    point = np.round(
        np.exp(predict(load_native(run / "point.ubj"), matrix)) * winner["smear"], 2
    )
    log("refit", events=len(target), calibration=len(truth))
    if not (run / "challenger.cbm").exists():
        challenger = train_cat(enc, train, np.log(target), 325)
        challenger.save_model(str(run / "challenger.cbm"))
    log("challenger")
    for level in LEVELS:
        raw = quantiles(enc, train, target, matrix, level, run)
        for method in METHODS:
            outputs[f"{method}{level}"] = correction(truth, point, raw, level, method)
        log("calibrate", level=level)
    commit(
        run / "frozen.json",
        dict(
            version="allegheny_residential_xgb_v1_" + digest(run / "point.ubj")[:12],
            basis="nominal USD",
            scope="Allegheny County PA",
            training_end="2025-06-30",
            training_count=len(target),
            calibration_count=len(truth),
            features=enc.names,
            levels=enc.levels,
            missing="native missing, unknown and training count below five pooled as missing",
            dtypes={k: "category" if k in enc.levels else "float64" for k in enc.names},
            area=[float(min(t["area"][fit])), float(max(t["area"][fit]))],
            method=decision["method"],
            deltas=outputs,
            smear=winner["smear"],
            params=winner["params"],
            trees=winner["trees"],
            files={
                p.name: digest(p)
                for p in run.iterdir()
                if p.suffix in (".ubj", ".cbm", ".json")
            },
            implementation={
                p.name: digest(p) for p in Path(__file__).parent.glob("*.py")
            },
        ),
    )
