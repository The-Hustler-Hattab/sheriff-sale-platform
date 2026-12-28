"""Secondary diagnostics only, with no route to model selection or publication."""

import json

import duckdb
import numpy as np

from .challenge import OLD, OUT
from .comparables import DATA
from .engine import FULL, Encoder, Table, predict, train_xgb
from .evaluation import subsets
from .intervals import interval_stats
from .provider import infer
from .study import commit, folds, stats


def assessment() -> None:
    """Study unverified assessment values on development folds only."""
    t = Table.read(DATA / "features.parquet", True)
    total = np.where(t["total_value"] > 0, t["total_value"], np.nan)
    extra = {
        "building_ppsf": t["building_value"] / t["area"],
        "land_share": t["land_value"] / total,
        "building_share": t["building_value"] / total,
    }
    t.columns.update(extra)
    win = json.loads((OLD / "winner.json").read_bytes())
    records = []
    for i in range(1, 4):
        fit, stop, val = folds(t, i)
        enc = Encoder.learn(t, fit, FULL + list(extra) + ["total_value"])
        train = enc.matrix(enc.apply(t, fit), np.log(t["price"][fit]))
        early = enc.matrix(enc.apply(t, stop), np.log(t["price"][stop]))
        model = train_xgb(train, win["params"], 420, early)
        forecast = np.exp(predict(model, enc.matrix(enc.apply(t, val)))) * np.mean(
            t["price"][stop] / np.exp(predict(model, early))
        )
        local = t.strings["municipality"]
        ratios = {}
        for g in np.unique(local[fit]):
            sample = fit & (local == g) & np.isfinite(total)
            if sample.sum() >= 30:
                ratios[g] = np.median(t["price"][sample] / total[sample])
        p = total[val] * np.array([ratios.get(g, np.nan) for g in local[val]])
        valid = np.isfinite(p)
        y = t["price"][val]
        ids = t["property_id"][val]
        records.append(
            dict(
                experimental=stats(y, forecast, ids),
                municipal=stats(y[valid], p[valid], ids[valid]),
                supported=int(valid.sum()),
                n=len(y),
            )
        )
    commit(OUT / "assessment.json", records)


def drift() -> None:
    """Use only earlier parcel-separated development residuals for rolling calibration."""
    t = Table.read(DATA / "features.parquet", True)
    result = {}
    for i in [2, 3]:
        prior = folds(t, i - 1)[2]
        current = folds(t, i)[2]
        p = np.load(OUT / f"x{i}.npy")
        old = np.load(OUT / f"x{i - 1}.npy")
        scores = abs(t["price"][prior] / old - 1)
        for level in [80, 90]:
            delta = np.quantile(scores, level / 100, method="higher")
            result[f"fold{i}-{level}"] = interval_stats(
                t["price"][current],
                (np.maximum(0.01, p * (1 - delta)), p * (1 + delta)),
                level,
            )
    commit(OUT / "drift.json", result)


def replay_ranges() -> None:
    """Measure sharpness at each replay cutoff and reporting delay for the frozen model."""
    results = {}
    for file in sorted(OUT.glob("*.parquet")):
        t = Table.read(file)
        mask = t["event_id"] > 0
        batch = infer(OLD, t, mask)
        groups = subsets(t, mask)
        results[file.stem] = {
            f"{g}-{level}": interval_stats(t["price"][mask][s], (lo[s], hi[s]), level)
            for level in [80, 90]
            for lo, hi in [batch.intervals[f"quantile{level}"]]
            for g, s in groups.items()
            if g in ("county", "external", "future_external")
        }
    commit(OUT / "rolling-ranges.json", results)


def audit() -> None:
    """Flag unusual consideration and physical records for review without dropping sales."""
    with duckdb.connect() as d:
        d.execute(
            "create table raw as select * from read_parquet(?)",
            [str(DATA / "base.parquet")],
        )
        counts = d.execute("""select count(*) as n,count(distinct property_id) parcels,countif(price/area<25) as low_unit,
        countif(area<800 or area>2500) as extreme_size,countif(subtype<>'010') as other_use,
        countif(missing>0) as incomplete,countif(not prelisting) as after_listing,countif(observed>sale_date) as future_assessment,
        countif(retrieved<sale_date) as verified_retrieval
        from raw where cohort='external' and price<100000""")
        data = dict(
            zip([c[0] for c in counts.description], counts.fetchall()[0], strict=True)
        )
        data["aliases"] = d.execute(
            "select count(*) from (select property_id from raw group by 1 having count(distinct parcel_id)>1)"
        ).fetchall()[0][0]
        data["reverse_aliases"] = d.execute(
            "select count(*) from (select parcel_id from raw group by 1 having count(distinct property_id)>1)"
        ).fetchall()[0][0]
        commit(OUT / "audit-low.json", data)


if __name__ == "__main__":
    for name, task in [
        ("audit-low", audit),
        ("drift", drift),
        ("assessment", assessment),
        ("rolling-ranges", replay_ranges),
    ]:
        if not (OUT / f"{name}.json").exists():
            task()
