"""Resumable seeded random search with nested chronological stopping."""

import json
import platform
import random
import subprocess
import time
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path

import numpy as np
import psutil

from sheriff_pipeline.valuations.estimator import digest

from .archive import verify
from .comparables import DATA
from .dataset import DATES
from .engine import (
    DEFAULT,
    FULL,
    SEED,
    THREADS,
    Encoder,
    Mask,
    Params,
    Table,
    Vector,
    predict,
    train_xgb,
)

BUDGET = {"smoke": 1, "standard": 8, "thorough": 50}
START = time.monotonic()
PROCESS = psutil.Process()


def log(phase: str, **fields: object) -> None:
    """Emit machine-readable local progress."""
    mem = PROCESS.memory_info()
    print(
        json.dumps(
            dict(
                phase=phase,
                seconds=round(time.monotonic() - START, 2),
                rss_mb=mem.rss // 2**20,
                peak_mb=getattr(mem, "peak_wset", mem.rss) // 2**20,
                cpu=PROCESS.cpu_percent(),
                **fields,
            )
        ),
        flush=True,
    )


def commit(path: Path, obj: object) -> None:
    """Publish a complete checkpoint once, never replace completed state."""
    if path.exists():
        raise FileExistsError(path)
    tmp = path.with_suffix(".partial")
    tmp.write_text(
        json.dumps(obj, default=str, indent=2, allow_nan=False), encoding="utf8"
    )
    tmp.rename(path)


def prepare(run: Path, mode: str, device: str) -> Path:
    """Lock membership, reference inputs, search and review policy before fitting."""
    inputs = json.loads((DATA / "hashes.json").read_bytes())
    for name, sha in inputs.items():
        verify(DATA / name, sha)
    from .checks import audit_dataset

    audit_dataset()
    run.mkdir(exist_ok=True, parents=True)
    policy = {
        "mode": mode,
        "seed": SEED,
        "device": device,
        "inputs": inputs,
        "origin_dates": DATES,
        "membership": "base.parquet by event_id, property_id and cohort. Full approved exclusion in protected.parquet",
        "eligibility": "Allegheny v2, latest nonfuture unambiguous R with positive area. Retrospective only. All prior ages retained.",
        "folds": "train era < i, validate era i fixed origin, i=1..3. Inner 90 days for early stopping. Later parcel era wins. Require recording before era end.",
        "calibration": "era 4 latest per parcel only",
        "test": "era 5, spatial longitude below -80.18 separate",
        "external": "previously inspected, all reserved, prelisting and last prelisting. Temporal subset from Jan 2026.",
        "optimization": "minimum mean 3-fold nominal MAE then trial number. Standard first 8, thorough first 50. XGB candidate only. CatBoost challenger.",
        "secondary": "parcel-balanced MAE, MdAPE, top decile MAE, signed error",
        "interval": "smallest 80% interval score on second half of final validation after first half calibration, parcel separated",
        "promotion": "Require paired lower 95% improvement over OLS on county and sheriff, lower absolute sheriff bias, sheriff MAE <60000, 75-85% coverage in both, >=90% eligible coverage, independently verified prospective test and reload. No automatic promotion.",
    }
    target = run / "manifest.json"
    if target.exists():
        if json.loads(target.read_bytes()) != json.loads(json.dumps(policy)):
            raise ValueError("Run policy or dataset changed")
    else:
        commit(target, policy)
    if not (run / "environment.json").exists():
        commit(
            run / "environment.json",
            dict(
                at=datetime.now(UTC),
                packages={
                    p: version(p)
                    for p in [
                        "numpy",
                        "duckdb",
                        "xgboost",
                        "catboost",
                        "scipy",
                        "matplotlib",
                        "scikit-learn",
                    ]
                },
                python=platform.python_version(),
                cpu=platform.processor(),
                threads=THREADS,
                memory=psutil.virtual_memory().total,
                git=subprocess.check_output(
                    ["git", "rev-parse", "HEAD"], text=True
                ).strip(),
                sources={
                    p.name: digest(p)
                    for p in sorted(Path(__file__).parent.glob("*.py"))
                },
            ),
        )
    return DATA / "features.parquet"


def folds(t: Table, i: int) -> tuple[Mask, Mask, Mask]:
    """Keep stopping parcels out of model fitting and require recorded labels."""
    train = t.is_group("development") & (t["era"] < i)
    start = int(np.datetime64(DATES[i - 1]).astype(int)) - 90
    stop = train & (t["day_num"] >= start)
    fit = (
        train
        & (t["recorded_num"] < start)
        & ~np.isin(t["property_id"], t["property_id"][stop])
    )
    val = (t["validation"] == 1) & (t["era"] == i)
    if np.intersect1d(t["property_id"][train], t["property_id"][val]).size:
        raise ValueError("Parcel leakage")
    return fit, stop, val


def stats(y: Vector, p: Vector, ids: Vector) -> dict[str, float]:
    """Core development scores and parcel-weighted sensitivity."""
    e = p - y
    _, ix, n = np.unique(ids, return_inverse=True, return_counts=True)
    return dict(
        mae=float(np.mean(abs(e))),
        parcel_mae=float(np.average(abs(e), weights=1 / n[ix])),
        mdape=float(np.median(abs(e) / y)),
        high_mae=float(np.mean(abs(e[y >= np.quantile(y, 0.9)]))),
        bias=float(e.mean()),
    )


def draw(i: int) -> tuple[Params, int]:
    """Independent trial seeds make the prefix identical after interruption."""
    if not i:
        return DEFAULT, 260
    r = random.Random(SEED + i)
    return {
        "objective": r.choice(
            ["reg:squarederror", "reg:squarederror", "reg:absoluteerror"]
        ),
        "eta": 10 ** r.uniform(-1.35, -0.78),
        "max_depth": r.randint(4, 8),
        "min_child_weight": r.randint(2, 35),
        "subsample": r.uniform(0.67, 1),
        "colsample_bytree": r.uniform(0.5, 1),
        "gamma": 10 ** r.uniform(-3, 1),
        "alpha": 10 ** r.uniform(-3, 1),
        "lambda": 10 ** r.uniform(-1, 1.5),
        "max_bin": r.choice([64, 128, 256]),
    }, r.choice([140, 220, 320, 420])


def tune(run: Path, mode: str, device: str = "cpu") -> None:
    """Run successive prefix budgets without reading calibration or test labels."""
    path = prepare(run, mode, device)
    if (run / "winner.json").exists():
        return
    t = Table.read(path, True)
    smoke = mode == "smoke"
    cache: list[tuple[object, object, object, Vector, Vector, Vector]] = []
    for i in range(1, 4):
        fit, stop, val = folds(t, i)
        if smoke:
            fit &= t["event_id"] % 12 == 0
        enc = Encoder.learn(t, fit, FULL)
        matrices = [
            enc.matrix(enc.apply(t, m), np.log(t["price"][m])) for m in (fit, stop, val)
        ]
        cache.append(
            (
                matrices[0],
                matrices[1],
                matrices[2],
                t["price"][stop],
                t["price"][val],
                t["property_id"][val],
            )
        )
    scores: list[float] = []
    started = time.monotonic()
    for j in range(BUDGET[mode]):
        file = run / f"trial-{j:03}.json"
        if not file.exists():
            params, rounds = draw(j)
            results = []
            begin = time.monotonic()
            for k, (tr, early, held, ys, y, ids) in enumerate(cache):
                history: dict[str, dict[str, list[float]]] = {}
                model = train_xgb(
                    tr, params, 6 if smoke else rounds, early, device, history
                )
                smear = float(np.mean(ys / np.exp(predict(model, early))))
                pred = np.exp(predict(model, held)) * smear
                results.append(
                    dict(
                        **stats(y, pred, ids),
                        fold=k + 1,
                        smear=smear,
                        trees=model.num_boosted_rounds(),
                        curve=history,
                    )
                )
            commit(
                file,
                dict(
                    params=params,
                    seed=SEED,
                    limit=rounds,
                    seconds=time.monotonic() - begin,
                    folds=results,
                    mae=float(np.mean([r["mae"] for r in results])),
                ),
            )
        trial = json.loads(file.read_bytes())
        if (
            (trial["params"], trial["limit"]) != draw(j)
            or trial["seed"] != SEED
            or len(trial["folds"]) != 3
        ):
            raise ValueError("Trial configuration changed during resume")
        scores.append(trial["mae"])
        log(
            "search",
            trial=j + 1,
            mae=scores[-1],
            best=min(scores),
            eta_seconds=round(
                (time.monotonic() - started) * (BUDGET[mode] - 1 - j) / (j + 1)
            ),
            location=str(file),
        )
    best = int(np.argmin(scores))
    result = json.loads((run / f"trial-{best:03}.json").read_bytes())
    commit(
        run / "winner.json",
        dict(
            trial=best,
            params=result["params"],
            mae=result["mae"],
            trees=int(np.median([r["trees"] for r in result["folds"]])),
            smear=float(np.mean([r["smear"] for r in result["folds"]])),
        ),
    )
