"""Leakage and provider regression guards for the private AVM."""

from datetime import date
from decimal import Decimal
from pathlib import Path

import duckdb
import numpy as np
import pytest

from sheriff_pipeline.valuations.estimator import (
    Estimate,
    Estimator,
    Features,
    ProviderMetadata,
    manifest,
)
from sheriff_pipeline.valuations.ml.comparables import neighbors
from sheriff_pipeline.valuations.ml.engine import (
    DEFAULT,
    Encoder,
    Table,
    predict,
    train_xgb,
)
from sheriff_pipeline.valuations.ml.intervals import constrain, correction
from sheriff_pipeline.valuations.ml.provider import Record, ShadowProvider
from sheriff_pipeline.valuations.ml.study import commit, folds
from sheriff_pipeline.valuations.ml.training import latest, load_native


def test_temporal_spatial_and_alias_guards() -> None:
    """Mutating future, invalid, aliased and held labels cannot change a feature."""
    with duckdb.connect() as c:
        c.execute("""create table batch as select 1 rid,1 property_id,'A' parcel_id,date '2024-01-10' cutoff,0 x,0 y,0 gx,0 gy,
        1000 area,1990 built,3 bedrooms,2 bath_eq,'r' subtype,'c' condition_code,'m' municipality,'n' neighborhood,'t' tract""")
        c.execute('alter table batch rename condition_code to "condition"')
        c.execute("""create table pool as select b.* exclude(property_id,parcel_id,area),i event_id,
          if(i=2,1,i) property_id,if(i=3,'A','B') parcel_id,if(i=9,0,1000) area,
          date '2024-01-10'-case when i=4 then 0 when i=5 then -1 else 4 end sale_date,
          date '2024-01-10'-if(i in (4,5,6),-1,2) recorded,i=7 sheriff,
          if(i=8,'test','development') cohort,if(i=10,-1,100000) price
          from batch b cross join range(2,12) t(i)""")
        for _ in range(2):
            neighbors(c)
            assert c.execute("select comp_n,comp_ppsf from local_sales").fetchone() == (
                1,
                100.0,
            )
            c.execute("update pool set price=456789 where event_id between 2 and 8")
        c.execute("update batch set x=null,gx=null")
        neighbors(c)
        assert not c.execute("select * from local_sales").fetchall()
        assert c.execute("select volume from market").fetchone() == (1,)


def test_training_only_mapping_and_reload(tmp_path: Path) -> None:
    """Retain real missingness and prove native categorical inference parity."""
    t = Table(
        {"area": np.arange(12, dtype=float)},
        {"style": np.array(["a"] * 5 + ["b"] * 5 + ["x", ""])},
    )
    fit = t["area"] < 10
    enc = Encoder.learn(t, fit, ["area", "style"])
    assert np.isnan(enc.apply(t, ~fit)[:, 1]).all()
    pytest.importorskip("xgboost")
    train = enc.matrix(enc.apply(t, fit), t["area"][fit])
    model = train_xgb(train, DEFAULT, 3)
    m = enc.matrix(enc.apply(t, ~fit))
    file = tmp_path / "point.ubj"
    model.save_model(str(file))
    np.testing.assert_array_equal(predict(model, m), predict(load_native(file), m))


def test_parcel_purge_and_latest() -> None:
    """A repeat crossing validation boundaries must be rejected."""
    t = Table(
        {
            k: np.asarray(v, dtype=float)
            for k, v in dict(
                validation=[0, 0, 1],
                era=[0, 0, 1],
                day_num=[1, 2, 3],
                recorded_num=[1, 2, 3],
                property_id=[1, 1, 1],
            ).items()
        },
        {"cohort": np.array(["development"] * 3)},
    )
    with pytest.raises(ValueError, match="leakage"):
        folds(t, 1)
    assert latest(t["property_id"], t["era"] == 0).tolist() == [False, True, False]


def test_calibration() -> None:
    """Rank, positive floor and crossing-quantile correction."""
    y = np.arange(1.0, 11.0)
    p = np.ones(10)
    assert correction(y, p, (p, p), 80, "split") == 8
    with pytest.raises(ValueError):
        correction(y[:1], p[:1], (p, p), 90, "split")
    for method in ("split", "cqr", "quantile"):
        low, high = constrain(p, (p * 2, p * 0.1), method, 3)
        assert ((0 < low) & (low <= p) & (p <= high)).all()


def test_version_and_support(tmp_path: Path) -> None:
    """Require exact current evidence, preserve old coefficients and immutable state."""
    today = date(2026, 12, 27)
    f = Features(2, "a", Decimal(1500), today, "RESIDENTIAL")

    def make(version: str, feature: Features) -> Estimator:
        return ShadowProvider(
            ProviderMetadata(
                version=version, basis="USD", method="split", currency="USD"
            ),
            "hash",
            (320, 10201),
            {2: Record(feature, today, Estimate(Decimal(1)))},
        )

    assert make("a", f).time_key(f, today, 5) != make("b", f).time_key(f, today, 5)
    for observed, area in [
        (date(2027, 1, 1), 1500),
        (today, 0),
        (today, 20000),
        (date(2010, 1, 1), 1500),
    ]:
        bad = Features(2, "a", Decimal(area), observed, "RESIDENTIAL")
        assert make("a", bad).score(bad, today, 5, 0).reason
    ols = manifest()
    assert round(ols.intercept + 1500 * ols.slope_per_sqft, 2) == Decimal("289000.73")
    commit(tmp_path / "state.json", {})
    with pytest.raises(FileExistsError):
        commit(tmp_path / "state.json", {})


@pytest.mark.parametrize(
    "mutation",
    [
        "update base set observed=date '2021-03-02'",
        "update base set recorded=date '2021-02-28'",
        "update base set price=1",
        "update base set area=0",
        "update base set property_id=null",
        "update base set cohort='shadow',retrieved=date '2022-01-01'",
        "insert into base select * from base",
        "insert into protected values(1,'p')",
        "insert into base select * replace(2 as event_id,'test' as cohort) from base",
        "insert into base select * replace(2 as event_id,2 as property_id) from base",
    ],
)
def test_reject_contaminated_population(mutation: str) -> None:
    """Deliberate membership, date, parcel or price contamination must fail."""
    from sheriff_pipeline.valuations.ml.checks import validate_base

    with duckdb.connect() as c:
        c.execute("""create table protected(property_id int,parcel_id varchar);
        create table base as select 1 event_id,1 property_id,'p' parcel_id,'t' transaction_key,
         date '2021-03-01' sale_date,date '2021-03-03' recorded,date '2020-12-01' observed,
         date '2026-01-01' retrieved,100000 price,1400 area,'development' cohort,false sheriff,'ready' quality_reason""")
        validate_base(c)
        c.execute(mutation)
        with pytest.raises(ValueError):
            validate_base(c)


def test_held_labels_do_not_affect_predictions() -> None:
    """Never pass held labels to the encoder or training algorithm."""
    pytest.importorskip("xgboost")
    table = Table(
        {
            "area": np.arange(200, dtype=float),
            "price": np.arange(200, dtype=float) + 1000,
        },
        {},
    )
    fit = table["area"] < 170

    def run() -> bytes:
        e = Encoder.learn(table, fit, ["area"])
        model = train_xgb(
            e.matrix(e.apply(table, fit), table["price"][fit]), DEFAULT, 4
        )
        return predict(model, e.matrix(e.apply(table, ~fit))).tobytes()

    first = run()
    table["price"][~fit] += 1000000
    assert first == run()


def test_ml_command_and_unknown_version(tmp_path: Path) -> None:
    """The offline dispatcher never opens an OLS publisher."""
    from sheriff_pipeline.cli import main
    from sheriff_pipeline.valuations.ml.provider import load_bundle

    with pytest.raises(SystemExit) as ex:
        main(["valuations", "ml", "--help"])
    assert ex.value.code == 0
    with pytest.raises(FileNotFoundError):
        load_bundle(tmp_path)
