"""Paired chronological challenger diagnostics and retrospective replay."""

import json

import numpy as np

from .challenge import OLD, OUT, cat
from .comparables import DATA
from .engine import FULL, Encoder, Mask, Table, Vector, predict, train_xgb
from .evaluation import bootstrap, metrics, subsets
from .intervals import Bounds, interval_stats
from .provider import infer, load_bundle
from .study import commit, folds, stats
from .training import latest


def weights(z: Vector, y: Vector) -> Vector:
    """Optimize MAE on prior folds only and regularize the stack toward equal weights."""
    w = np.linspace(0, 1, 101)
    loss = np.mean(
        abs(z[:, 0, None] * w + z[:, 1, None] * (1 - w) - y[:, None]), axis=0
    )
    a = w[loss.argmin()]
    ridge = np.eye(2) * len(y) * 10000**2
    coef = np.linalg.solve(z.T @ z + ridge, z.T @ y + ridge @ np.full(2, 0.5))
    return np.array([[a, 1 - a], coef])


def development() -> None:
    """Evaluate additional objectives without opening the retrospective labels."""
    t = Table.read(DATA / "features.parquet", True)
    win = json.loads((OLD / "winner.json").read_bytes())
    hist = json.loads((OLD / "trial-004.json").read_bytes())["folds"]
    trials = [json.loads((OUT / f"cat{i}.json").read_bytes()) for i in range(50)]
    best = min(range(50), key=lambda i: np.mean([f["mae"] for f in trials[i]["folds"]]))
    previous = np.empty((0, 3))
    records = []
    for i in range(1, 4):
        a, b, v = folds(t, i)
        enc = Encoder.learn(t, a, FULL)
        x = enc.apply(t, a)
        valid = enc.matrix(enc.apply(t, v))
        y = t["price"][a]
        actual = t["price"][v]
        p = np.load(OUT / f"x{i}.npy")
        c = np.load(OUT / f"c{best}-{i}.npy")
        z = np.column_stack((p, c))
        plain = p / hist[i - 1]["smear"]
        comp = np.where(np.isfinite(t["comp_estimate"]), t["comp_estimate"], 200000.0)
        candidates = {
            "incumbent": p,
            "cat": c,
            "equal": z.mean(axis=1),
            "comp_blend": 0.9 * p + 0.1 * comp[v],
            "unsmeared": plain,
        }
        for key, obj in [
            ("absolute", "absoluteerror"),
            ("huber", "pseudohubererror"),
            ("median", "quantileerror"),
            ("weighted", "absoluteerror"),
            ("residual", "squarederror"),
        ]:
            params = {**win["params"], "objective": "reg:" + obj}
            if key == "median":
                params["quantile_alpha"] = 0.5
            if key == "huber":
                params["base_score"] = 2.0
            target = np.log(y / comp[a]) if key == "residual" else y / 100000
            mat = enc.matrix(x, target)
            if key == "weighted":
                getattr(mat, "set_weight")(np.clip(150000 / y, 0.4, 3))
            m = train_xgb(mat, params, 160)
            raw = predict(m, valid)
            candidates[key] = (
                np.exp(raw) * comp[v]
                if key == "residual"
                else np.maximum(1.0, raw * 100000)
            )
        if i > 1:
            z0 = previous[:, :2]
            y0 = previous[:, 2]
            w = weights(z0, y0)
            candidates["weighted_blend"], candidates["stack"] = w @ z.T
            candidates["bias"] = p - np.mean(z0[:, 0] - y0)
            cond = p.copy()
            for k in range(4):
                edges = [125000, 250000, 400000]
                subset = np.digitize(z0[:, 0], edges) == k
                cond[np.digitize(p, edges) == k] *= np.mean(y0[subset] / z0[subset, 0])
            candidates["conditional"] = cond
            prev = (t["validation"] == 1) & (t["era"] >= 1) & (t["era"] < i)
            gate = prev.copy()
            gate[prev] = (z0[:, 0] < 160000) & (t["area"][prev] < 2500)
            specialist = train_xgb(
                enc.matrix(enc.apply(t, gate), np.log(t["price"][gate])),
                win["params"],
                80,
            )
            candidates["specialist"] = np.where(
                (p < 160000) & (t["area"][v] < 2500),
                np.exp(predict(specialist, valid)),
                p,
            )
        previous = np.vstack((previous, np.column_stack((z, actual))))
        ids = t["property_id"][v]
        records.append(
            {
                key: {
                    label: metrics(actual[s], pred[s], ids[s])
                    for label, s in [("all", actual > 0), ("low", actual < 100000)]
                }
                for key, pred in candidates.items()
            }
        )
    commit(
        OUT / "development.json",
        dict(
            best=best,
            trial=trials[best],
            records=records,
            weights=weights(previous[:, :2], previous[:, 2]).tolist(),
        ),
    )


def report(t: Table, h: Mask, p: Vector, base: Vector) -> dict[str, object]:
    """Match populations before paired parcel bootstrapping."""
    y = t["price"][h]
    ids = t["property_id"][h]
    groups = subsets(t, h)
    groups["low"] = groups["external"] & (y < 100000)
    return {
        k: dict(
            **metrics(y[s], p[s], ids[s]), ci=bootstrap(y[s], p[s], base[s], ids[s])
        )
        for k, s in groups.items()
        if k in ("county", "external", "future_external", "low")
    }


def compare() -> None:
    """Run locked models on previously inspected sales."""
    dev = json.loads((OUT / "development.json").read_bytes())
    t = Table.read(DATA / "features.parquet")
    h = t.is_group("test") | t.is_group("external")
    fit = t.is_group("development")
    enc = Encoder.learn(t, fit, FULL)
    trial = dev["trial"]
    model = cat(
        {
            **trial["params"],
            "iterations": int(np.median([f["trees"] for f in trial["folds"]])),
        }
    )
    model.fit(
        enc.cat_data(enc.apply(t, fit)),
        np.log(t["price"][fit]),
        cat_features=[FULL.index(k) for k in enc.levels],
    )
    c = np.exp(predict(model, enc.cat_data(enc.apply(t, h)))) * np.mean(
        [f["smear"] for f in trial["folds"]]
    )
    batch = infer(OLD, t, h)
    p = batch.point
    result = {
        k: report(t, h, v, p)
        for k, v in {
            "fixed": p,
            "plain": p / load_bundle(OLD).smear,
            "cat": c,
            "equal": (c + p) / 2,
            "weighted": np.array(dev["weights"][0]) @ np.vstack((p, c)),
            "stack": np.array(dev["weights"][1]) @ np.vstack((p, c)),
        }.items()
    }
    for path in sorted(OUT.glob("*.parquet")):
        r = Table.read(path)
        s = r["event_id"] > 0
        np.testing.assert_array_equal(r["event_id"][s], t["event_id"][h])
        b = infer(OLD, r, s, all_intervals=False)
        result[path.stem] = report(r, s, b.point, p)
        if path.stem == "day0":
            win = json.loads((OLD / "winner.json").read_bytes())
            update = fit | (
                t.is_group("calibration")
                & (t["recorded_num"] < int(np.datetime64("2026-01-01").astype(int)))
            )
            update &= ~np.isin(t["property_id"], t["property_id"][h])
            e = Encoder.learn(t, update, FULL)
            m = train_xgb(
                e.matrix(e.apply(t, update), np.log(t["price"][update])),
                win["params"],
                win["trees"],
            )
            new = np.exp(predict(m, e.matrix(e.apply(r, s)))) * win["smear"]
            result["january_refit"] = report(
                r, s, np.where(r["era"][s] == 5, new, b.point), p
            )
    commit(OUT / "scores.json", result)
    diagnostics(t, h, p, batch.intervals)


def diagnostics(t: Table, h: Mask, p: Vector, intervals: dict[str, Bounds]) -> None:
    """Measure asymmetric and scaled errors with pooled fallback for sparse strata."""
    cal = latest(t["property_id"], t.is_group("calibration"))
    cp = infer(OLD, t, cal, all_intervals=False).point
    cy = t["price"][cal]
    y = t["price"][h]
    ids = t["property_id"][h]
    groups = subsets(t, h)
    ext = groups["external"]
    groups = {
        "county": groups["county"],
        "external": ext,
        "recent": groups["future_external"],
        "low": ext & (y < 100000),
    }
    pred = np.zeros(len(h))
    pred[h] = p
    pred[cal] = cp
    strata = {
        "price": np.digitize(pred, [100000, 200000, 400000]),
        "support": np.digitize(t["comp_n"], [5, 20, 100, 500]),
        "missing": t["missing"] > 0,
        "type": t.strings["subtype"],
        "geo": t.strings["municipality"],
    }
    for key, val in strata.items():
        for g in np.unique(val[h]):
            groups[f"{key}-{g}"] = val[h] == g
    output = {}
    for level in (80, 90):
        alpha = (1 - level / 100) / 2
        methods = {k: v for k, v in intervals.items() if k.endswith(str(level))}
        for name in ["scaled", "asymmetric", "recent_cal", *strata]:
            labels = strata.get(name, np.zeros(len(h)))
            scale = pred if name != "asymmetric" else np.ones(len(h))
            res = (cy - cp) / scale[cal]
            lo, hi = p.copy(), p.copy()
            for g in np.unique(labels[h]):
                take = labels[cal] == g
                if name == "recent_cal":
                    take = t["day_num"][cal] >= t["day_num"][cal].max() - 90
                if take.sum() < 100:
                    take[:] = True
                sel = labels[h] == g
                lower_q, u = np.quantile(
                    res[take], [alpha, 1 - alpha], method="inverted_cdf"
                )
                if name == "scaled":
                    u = np.quantile(abs(res[take]), level / 100, method="higher")
                    lower_q = -u
                lo[sel] += min(lower_q, 0) * scale[h][sel]
                hi[sel] += max(u, 0) * scale[h][sel]
            methods[name + str(level)] = (np.maximum(0.01, lo), hi)
        for key, (lower, upper) in methods.items():
            output[key] = {
                label: interval_stats(y[s], (lower[s], upper[s]), level)
                for label, s in groups.items()
                if s.any()
            }
    commit(OUT / "intervals.json", output)
    low = groups["low"]
    bins = {
        "actual": np.digitize(y, [100000, 200000, 400000]),
        "age": np.digitize(t["age"][h], [50, 100]),
        "similarity": np.digitize(t["similarity"][h], [0.15, 0.25, 0.4]),
        "area": np.digitize(t["area"][h], [800, 2500]),
        "vintage": np.digitize(t["assessment_days"][h], [365, 1825]),
        "grade": t.strings["grade"][h],
        "condition": t.strings["condition"][h],
        **{k: v[h] for k, v in strata.items()},
    }
    commit(
        OUT / "bands.json",
        {
            f"{key}-{g}": stats(y[s], p[s], ids[s]) | {"n": int(s.sum())}
            for key, val in bins.items()
            for g in np.unique(val)
            if (s := ((ext if key == "actual" else low) & (val == g))).any()
        },
    )
