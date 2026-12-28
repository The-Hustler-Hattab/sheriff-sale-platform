"""Bounded chronological CatBoost comparison with target-independent one-hot splits."""

import json
import random
from importlib import import_module
from pathlib import Path

import numpy as np

from sheriff_pipeline.valuations.estimator import digest

from .archive import ROOT, verify
from .comparables import DATA
from .engine import FULL, SEED, Encoder, Native, Params, Table, predict, train_xgb
from .study import commit, folds, log, stats

OLD = ROOT / "thorough-v2"
OUT = ROOT / "phase51"


def cat(params: Params) -> Native:
    """Create the categorical challenger without target encoding."""
    model: Native = import_module("catboost").CatBoostRegressor(
        **params,
        thread_count=6,
        random_seed=SEED,
        allow_writing_files=False,
        verbose=False,
        one_hot_max_size=65535,
        eval_metric="MAE",
    )
    return model


def search() -> None:
    """Save independent trial checkpoints and out-of-fold predictions."""
    OUT.mkdir(exist_ok=True)
    for name, sha in json.loads((OLD / "registry.json").read_bytes()).items():
        verify(OLD / name, sha)
    for name, sha in json.loads((OLD / "manifest.json").read_bytes())["inputs"].items():
        verify(DATA / name, sha)
    if not (OUT / "protocol.json").exists():
        commit(
            OUT / "protocol.json",
            dict(
                contract=digest(Path("docs/valuation/phase-5-1.md")),
                parent=digest(OLD / "registry.json"),
                seed=SEED,
            ),
        )
    t = Table.read(DATA / "features.parquet", True)
    lib = import_module("catboost")
    cache = []
    win = json.loads((OLD / "winner.json").read_bytes())
    for i in range(1, 4):
        a, b, v = folds(t, i)
        enc = Encoder.learn(t, a, FULL)
        x = [enc.apply(t, m) for m in (a, b, v)]
        y = [t["price"][m] for m in (a, b, v)]
        pools = [
            lib.Pool(
                enc.cat_data(z),
                np.log(u),
                cat_features=[FULL.index(k) for k in enc.levels],
                thread_count=4,
            )
            for z, u in zip(x, y, strict=True)
        ]
        cache.append((pools, y, t["property_id"][v]))
        if not (OUT / f"x{i}.npy").exists():
            model = train_xgb(
                enc.matrix(x[0], np.log(y[0])),
                win["params"],
                420,
                enc.matrix(x[1], np.log(y[1])),
            )
            np.save(
                OUT / f"x{i}.npy",
                np.exp(predict(model, enc.matrix(x[2])))
                * np.mean(y[1] / np.exp(predict(model, enc.matrix(x[1])))),
            )
    for j in range(50):
        file = OUT / f"cat{j}.json"
        if file.exists():
            continue
        r = random.Random(SEED + j)
        params: Params = dict(
            depth=r.randint(4, 7),
            iterations=r.choice([125, 175, 235, 290]),
            learning_rate=r.uniform(0.075, 0.18),
            l2_leaf_reg=r.uniform(1, 11),
            random_strength=r.uniform(0, 2),
            loss_function=r.choice(["MAE", "RMSE"]),
            bootstrap_type=r.choice(["Bernoulli", "Bayesian"]),
        )
        if params["bootstrap_type"] == "Bernoulli":
            params["subsample"] = r.uniform(0.65, 0.98)
        else:
            params["bagging_temperature"] = r.uniform(0.1, 2)
        results = []
        for k, (data, prices, ids) in enumerate(cache):
            m = cat(params)
            m.fit(data[0], None, eval_set=data[1], early_stopping_rounds=18)
            smear = float(np.mean(prices[1] / np.exp(predict(m, data[1]))))
            p = np.exp(predict(m, data[2])) * smear
            np.save(OUT / f"c{j}-{k + 1}.npy", p)
            results.append(
                dict(
                    **stats(prices[2], p, ids),
                    trees=getattr(m, "tree_count_"),
                    smear=smear,
                )
            )
        commit(file, dict(params=params, folds=results))
        log("cat", trial=j, mae=np.mean([s["mae"] for s in results]))
