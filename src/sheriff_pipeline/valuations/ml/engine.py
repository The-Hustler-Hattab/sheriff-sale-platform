"""Typed NumPy boundary for optional native training libraries."""

import os
from dataclasses import dataclass
from importlib import import_module
from pathlib import Path
from typing import Protocol, Self

import duckdb
import numpy as np
import psutil
from numpy.typing import NDArray

from .comparables import COMPS, MARKET
from .dataset import CATEGORICAL, GEO, PHYSICAL, PRIOR, TIME, VALUES

type Vector = NDArray[np.float64]
type Mask = NDArray[np.bool_]
type Params = dict[str, int | float | str]
SEED = 5017
THREADS = min(
    8,
    max(1, (os.cpu_count() or 2) // 2),
    max(1, int(psutil.virtual_memory().available / 2**30)),
)
FULL = PHYSICAL + GEO + TIME + MARKET + COMPS
GROUPS = {
    "physical": PHYSICAL,
    "geography": PHYSICAL + GEO,
    "market": PHYSICAL + GEO + TIME + MARKET,
    "comparables": PHYSICAL + GEO + COMPS,
    "all": FULL,
    "assessment": FULL + VALUES,
    "prior": FULL + PRIOR,
}
DEFAULT: Params = {
    "objective": "reg:squarederror",
    "max_depth": 6,
    "eta": 0.09,
    "subsample": 0.85,
    "colsample_bytree": 0.8,
    "min_child_weight": 8,
    "max_bin": 128,
    "lambda": 3,
}


class Native(Protocol):
    """Narrow interface to the optional XGBoost/CatBoost APIs."""

    def predict(self, data: object, **kwargs: object) -> object: ...
    def save_model(self, path: str) -> None: ...
    def load_model(self, path: str) -> None: ...
    def fit(self, x: object, y: object, **kwargs: object) -> Self: ...
    def num_boosted_rounds(self) -> int: ...


@dataclass
class Table:
    """Column arrays, already sorted by sale date and canonical event."""

    columns: dict[str, Vector]
    strings: dict[str, NDArray[np.str_]]

    def __getitem__(self, name: str) -> Vector:
        return self.columns[name]

    def is_group(self, group: str) -> Mask:
        """Restrict to one partition and its designated feature view."""
        return np.asarray(
            (self.strings["cohort"] == group) & (self["validation"] == 0), dtype=bool
        )

    @classmethod
    def read(
        cls, path: Path, development: bool = False, calibrating: bool = False
    ) -> Self:
        """Restrict tuning reads to development rows only."""
        where = "where cohort='development'" if development else ""
        if calibrating:
            where = "where cohort in ('development','calibration') and not validation"
        with duckdb.connect() as c:
            raw = c.execute(
                f"""select * exclude(observed,retrieved,sale_date,recorded,era_end,cutoff),
            epoch(sale_date)/86400 day_num,epoch(recorded)/86400 recorded_num,
            cast(observed as varchar) assessment_date,cast(sale_date as varchar) valuation_date
            from read_parquet(?) {where} order by sale_date,event_id,validation""",
                [str(path)],
            ).fetchnumpy()
        strings: dict[str, NDArray[np.str_]] = {}
        cols: dict[str, Vector] = {}
        for name, a in raw.items():
            if a.dtype.kind in "OUS" or name in CATEGORICAL:
                strings[name] = np.array(
                    ["" if x is None or x is np.ma.masked else str(x) for x in a]
                )
            else:
                cols[name] = np.ma.asarray(a, dtype=float).filled(np.nan)
        return cls(cols, strings)


@dataclass
class Encoder:
    """Training-only unordered codes. Unseen, rare and missing map to missing."""

    names: list[str]
    levels: dict[str, dict[str, int]]

    @classmethod
    def learn(cls, t: Table, train: Mask, names: list[str]) -> Self:
        """Pool sparse categories using training frequency only."""
        levels: dict[str, dict[str, int]] = {}
        for name in names:
            if name in CATEGORICAL:
                values, counts = np.unique(t.strings[name][train], return_counts=True)
                levels[name] = {
                    str(k): i
                    for i, k in enumerate(values[(counts >= 5) & (values != "")])
                }
        return cls(names, levels)

    def apply(self, t: Table, rows: Mask) -> Vector:
        """Use the identical order and missing policy at prediction time."""
        out = np.empty((int(rows.sum()), len(self.names)))
        for i, k in enumerate(self.names):
            if k in self.levels:
                out[:, i] = [self.levels[k].get(s, np.nan) for s in t.strings[k][rows]]
            else:
                out[:, i] = t[k][rows]
        return out

    def matrix(self, x: Vector, y: Vector | None = None) -> object:
        """Construct native categorical histogram input without ordinal semantics."""
        return import_module("xgboost").DMatrix(
            x,
            label=y,
            feature_names=self.names,
            feature_types=["c" if k in self.levels else "q" for k in self.names],
            nthread=THREADS,
        )

    def cat_data(self, x: Vector) -> NDArray[np.object_]:
        """Explicit string levels for the CatBoost challenger."""
        a = x.astype(object)
        for k in self.levels:
            i = self.names.index(k)
            a[:, i] = np.nan_to_num(x[:, i], nan=-1).astype(int).astype(str)
        return a


def train_xgb(
    train: object,
    params: Params,
    rounds: int,
    stop: object | None = None,
    device: str = "cpu",
    history: dict[str, dict[str, list[float]]] | None = None,
) -> Native:
    """Fit with an optional inner chronological stopping set."""
    xgb = import_module("xgboost")
    model: Native = xgb.train(
        {
            "seed": SEED,
            "tree_method": "hist",
            "device": device,
            "nthread": THREADS,
            "eval_metric": "mae",
            **params,
        },
        train,
        num_boost_round=rounds,
        evals=[(train, "fit"), (stop, "stop")] if stop is not None else [],
        evals_result=history,
        verbose_eval=False,
        callbacks=[xgb.callback.EarlyStopping(rounds=22, save_best=True)]
        if stop is not None
        else [],
    )
    return model


def train_cat(enc: Encoder, x: Vector, y: Vector, rounds: int) -> Native:
    """Use one-hot categories and disable all filesystem side effects."""
    model: Native = import_module("catboost").CatBoostRegressor(
        iterations=rounds,
        depth=7,
        learning_rate=0.095,
        random_seed=SEED,
        one_hot_max_size=65535,
        thread_count=THREADS,
        allow_writing_files=False,
        verbose=False,
    )
    return model.fit(
        enc.cat_data(x), y, cat_features=[enc.names.index(k) for k in enc.levels]
    )


def predict(model: Native, x: object) -> Vector:
    """Normalize native regression predictions."""
    return np.asarray(model.predict(x), dtype=float)
