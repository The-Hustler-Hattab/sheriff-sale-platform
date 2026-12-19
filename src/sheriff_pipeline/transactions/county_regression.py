"""Retrospective countywide simple OLS and parcel-disjoint sheriff validation."""

import hashlib
import hmac
import json
import re
from importlib.metadata import version
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import statsmodels.api as sm  # type: ignore[import-untyped]  # No Statsmodels typing metadata.
from scipy import stats  # type: ignore[import-untyped]  # No SciPy typing metadata.
from statsmodels.stats.diagnostic import het_breuschpagan, linear_reset  # type: ignore[import-untyped]  # No Statsmodels typing metadata.

from sheriff_pipeline.assessments.csv_layout import file_hash
from sheriff_pipeline.transactions.capstone import prepare, scenario

VERSION = "countywide-retrospective-ols-v1"


def load_data(
    folder: Path,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, dict[str, object]]:
    """Verify v11 hashes, baseline, time ordering and parcel separation."""
    manifest: dict[str, object] = json.loads((folder / "summary.json").read_bytes())
    if manifest["reference_quarter"] != "2026Q3" or manifest["baseline"] != {
        "events": 99328,
        "unique_events": 99328,
        "parcels": 85863,
        "fhfa_adjustable": 98718,
    }:
        raise ValueError("Unexpected frozen countywide baseline")
    if not isinstance(manifest["outputs"], dict):
        raise ValueError("Missing output hash manifest")
    frames = []
    for name in (
        "countywide-residential-ready.csv",
        "retrospective-train-test.csv",
        "sheriff-validation.csv",
        "sheriff-listing-targets.csv",
    ):
        path = folder / name
        if file_hash(path) != manifest["outputs"][name]:
            raise ValueError("Countywide evidence hash mismatch")
        frames.append(
            pd.read_csv(
                path, dtype={"transaction_key": "string", "parcel_key": "string"}
            )
        )
    ready, internal, external, targets = frames
    if (
        len(ready) != 76393
        or ready.parcel_key.nunique() != 68523
        or len(external) != 353
        or external.parcel_key.nunique() != 326
        or int(targets.valuation_ready.sum()) != 564
        or manifest["sheriff_linked"] != {"properties": 2911, "parcels": 2911}
    ):
        raise ValueError("Countywide denominator mismatch")
    ready["assessment_date"] = pd.to_datetime(ready.assessment_date, errors="raise")
    ready["sale_date"] = ready.assessment_date + pd.to_timedelta(
        ready.assessment_age_days, unit="D"
    )
    if (ready.assessment_age_days < 0).any() or not (
        ready.sale_date.dt.year == ready.sale_year
    ).all():
        raise ValueError("Invalid assessment chronology")
    if (
        int((ready.assessment_date >= ready.sale_date - pd.DateOffset(years=5)).sum())
        != 68195
    ):
        raise ValueError("Five-year baseline mismatch")
    if ready.transaction_key.duplicated().any() or ready.parcel_key.isna().any():
        raise ValueError("Duplicate event or missing parcel")
    if (
        not (ready.quality_reason == "ready").all()
        or not (ready.class_code == "R").all()
        or (ready.finished_living_area <= 0).any()
        or (ready.nominal <= 0).any()
    ):
        raise ValueError("Invalid residential eligibility")
    if (
        not np.isfinite(ready.finished_living_area).all()
        or not np.isfinite(ready.nominal).all()
    ):
        raise ValueError("Area and nominal prices must be finite")
    covered = ready.dropna(subset=["hpi_price"])
    if (covered.hpi_price <= 0).any() or not np.isfinite(covered.hpi_price).all():
        raise ValueError("FHFA-adjusted prices must be finite and positive")
    if (
        len(internal) + len(external) > len(ready)
        or internal.transaction_key.duplicated().any()
        or external.transaction_key.duplicated().any()
    ):
        raise ValueError("Duplicate input event")
    train = set(
        internal.loc[internal.event_partition == "chronological_train", "parcel_key"]
    )
    test = set(
        internal.loc[internal.event_partition == "chronological_test", "parcel_key"]
    )
    sheriff = set(ready.loc[ready.sheriff_linked, "parcel_key"])
    if train & test or (train | test) & sheriff or not external.sheriff_linked.all():
        raise ValueError("Parcel holdout overlap")
    if not set(internal.transaction_key) | set(external.transaction_key) <= set(
        ready.transaction_key
    ):
        raise ValueError("Input event missing from frozen cohort")
    ready["documented_listing"] = ready.parcel_key.isin(set(targets.parcel_key))
    return ready, internal, external, manifest


def prepare_prelisting(
    prices: Path, inventory: Path, assessments: Path, listings: Path, output: Path
) -> set[str]:
    """Reconstruct documented pre-listing event IDs from verified prior-phase evidence."""
    key = (listings / "pseudonym.key").read_bytes()
    with (
        TemporaryDirectory(dir=output) as tmp,
        duckdb.connect(str(Path(tmp) / "links.duckdb")) as c,
    ):
        c.execute("SET threads=1")
        c.execute("SET memory_limit='512MB'")
        prepare(c, prices, inventory, assessments, listings)
        scenario(c, "both")
        event_rows = c.execute(
            "SELECT event_id FROM prelisting ORDER BY event_id::bigint"
        ).fetchall()
        parcels = c.execute(
            "SELECT count(distinct parcel_id) FROM prelisting"
        ).fetchone()
        if len(event_rows) != 85 or parcels != (77,):
            raise ValueError("Documented pre-listing evidence does not reconcile")
    return {
        hmac.new(key, ("event:" + str(row[0])).encode(), hashlib.sha256).hexdigest()[
            :24
        ]
        for row in event_rows
    }


def filter_five(frame: pd.DataFrame) -> pd.DataFrame:
    """Apply calendar five-year rule and leave missing price adjustments to callers."""
    dates = pd.to_datetime(frame.assessment_date, errors="raise")
    sale = dates + pd.to_timedelta(frame.assessment_age_days, unit="D")
    return frame.loc[dates >= sale - pd.DateOffset(years=5)].copy()


def performance(
    actual: pd.Series, predicted: np.ndarray
) -> dict[str, float | int | None]:
    """Score a fixed prediction vector; percentages use positive observed prices."""
    y = actual.to_numpy(dtype=float)
    if len(y) == 0:
        return {
            "n": 0,
            "mae": None,
            "rmse": None,
            "median_absolute_error": None,
            "r_squared": None,
            "mean_signed_error": None,
            "within_10_pct": None,
            "within_20_pct": None,
            "within_30_pct": None,
            "nonpositive_predictions": 0,
        }
    error = predicted - y
    denom = float(np.sum((y - y.mean()) ** 2))
    return {
        "n": len(y),
        "mae": float(np.mean(np.abs(error))),
        "rmse": float(np.sqrt(np.mean(error**2))),
        "median_absolute_error": float(np.median(np.abs(error))),
        "r_squared": float(1 - np.sum(error**2) / denom) if denom else None,
        "mean_signed_error": float(np.mean(error)),
        "within_10_pct": float(np.mean(np.abs(error) / y <= 0.1) * 100),
        "within_20_pct": float(np.mean(np.abs(error) / y <= 0.2) * 100),
        "within_30_pct": float(np.mean(np.abs(error) / y <= 0.3) * 100),
        "nonpositive_predictions": int(np.sum(predicted <= 0)),
    }


def run(
    folder: Path,
    prices: Path,
    inventory: Path,
    assessments: Path,
    listings: Path,
    output: Path,
) -> Path:
    """Freeze the primary specification, fit once, then evaluate predefined cohorts."""
    ready, internal, external, baseline = load_data(folder)
    output.mkdir(parents=True, exist_ok=False)
    spec = {
        "version": VERSION,
        "target": "FHFA 2026Q3 adjusted market price",
        "predictor": "finished_living_area",
        "model": "OLS with intercept",
        "assessment_max_age_years": 5,
        "inference": "parcel-clustered standard errors, two-sided alpha 0.05",
        "split": "frozen chronological parcel-disjoint",
        "interpretation": "retrospective observational; not leakage-verified forecasting",
        "source_summary_sha256": file_hash(folder / "summary.json"),
    }
    (output / "specification.json").write_text(json.dumps(spec, indent=2) + "\n")
    prelisting = prepare_prelisting(prices, inventory, assessments, listings, output)
    train_ids = set(
        internal.loc[
            internal.event_partition == "chronological_train", "transaction_key"
        ]
    )
    test_ids = set(
        internal.loc[
            internal.event_partition == "chronological_test", "transaction_key"
        ]
    )
    external_ids = set(external.transaction_key)
    five = filter_five(ready)
    cohorts = {
        name: frame.copy()
        for name, frame in {
            "train": five[five.transaction_key.isin(train_ids)],
            "test": five[five.transaction_key.isin(test_ids)],
            "external_all": five[five.transaction_key.isin(external_ids)],
        }.items()
    }
    funnel = []
    for name, ids in [
        ("train", train_ids),
        ("test", test_ids),
        ("external_all", external_ids),
    ]:
        for label, frame in [
            ("ready_before_age", ready[ready.transaction_key.isin(ids)]),
            ("within_five_years", cohorts[name]),
            ("fhfa_available", cohorts[name].dropna(subset=["hpi_price"])),
        ]:
            funnel.append(
                {
                    "cohort": name,
                    "stage": label,
                    "events": len(frame),
                    "parcels": frame.parcel_key.nunique(),
                }
            )
        cohorts[name] = cohorts[name].dropna(subset=["hpi_price"]).copy()
    cohorts["external_listed"] = cohorts["external_all"][
        cohorts["external_all"].documented_listing
    ].copy()
    cohorts["external_prelisting"] = cohorts["external_listed"][
        cohorts["external_listed"].transaction_key.isin(prelisting)
    ].copy()
    for name in ("external_listed", "external_prelisting"):
        funnel.append(
            {
                "cohort": name,
                "stage": "within_five_years_and_fhfa",
                "events": len(cohorts[name]),
                "parcels": cohorts[name].parcel_key.nunique(),
            }
        )
    pd.DataFrame(funnel).to_csv(output / "sample-funnel.csv", index=False)
    train = cohorts["train"]
    x = train.finished_living_area.astype(float)
    y = train.hpi_price.astype(float)
    if len(train) < 3 or train.parcel_key.nunique() < 2:
        raise ValueError("Insufficient training observations or clusters")
    model = sm.OLS(y, sm.add_constant(x)).fit()
    clustered = model.get_robustcov_results(
        cov_type="cluster", groups=train.parcel_key.astype(str).to_numpy(), use_t=True
    )
    hc3 = model.get_robustcov_results(cov_type="HC3", use_t=True)
    covariances = []
    for name, m in [
        ("conventional", model),
        ("HC3", hc3),
        ("parcel_clustered", clustered),
    ]:
        interval = np.asarray(m.conf_int())
        coef = np.asarray(m.params)
        se = np.asarray(m.bse)
        ts = np.asarray(m.tvalues)
        ps = np.asarray(m.pvalues)
        for i, label in enumerate(("intercept", "area_sqft")):
            covariances.append(
                {
                    "covariance": name,
                    "term": label,
                    "coefficient": float(coef[i]),
                    "standard_error": float(se[i]),
                    "t_statistic": float(ts[i]),
                    "p_two_sided": float(ps[i]),
                    "p_underflow": bool(ps[i] == 0),
                    "ci_low": float(interval[i, 0]),
                    "ci_high": float(interval[i, 1]),
                }
            )
    pd.DataFrame(covariances).to_csv(
        output / "regression-results.csv", index=False, float_format="%.12g"
    )
    result = {
        "training_events": len(train),
        "training_parcels": int(train.parcel_key.nunique()),
        "intercept": float(model.params.iloc[0]),
        "slope_per_sqft": float(model.params.iloc[1]),
        "difference_per_100_sqft": float(model.params.iloc[1] * 100),
        "r_squared": float(model.rsquared),
        "adjusted_r_squared": float(model.rsquared_adj),
        "f_statistic_conventional": float(model.fvalue),
        "f_p_conventional": float(model.f_pvalue),
        "f_statistic_clustered": float(clustered.fvalue),
        "f_p_clustered": float(clustered.f_pvalue),
        "pearson_r": float(x.corr(y)),
        "residual_standard_error": float(np.sqrt(model.mse_resid)),
        "primary_inference": "parcel_clustered",
        "clustered_slope_p_two_sided": float(clustered.pvalues[1]),
        "decision": "reject" if clustered.pvalues[1] < 0.05 else "fail to reject",
        "p_value_underflow_note": "Displayed zero denotes numerical underflow, not a mathematically zero probability.",
        "coefficients": covariances,
    }
    (output / "regression-results.json").write_text(json.dumps(result, indent=2) + "\n")
    summary = model.summary().as_text()
    summary = re.sub(
        r"Date:\s+\S+\s+\S+\s+\S+\s+\S+", "Date:              reproducible", summary
    )
    summary = re.sub(r"Time:\s+\S+", "Time:              reproducible", summary)
    (output / "statsmodels-summary.txt").write_text(summary + "\n")
    # Direct OLS influence formulas avoid constructing an n-by-n hat matrix.
    residual = np.asarray(model.resid)
    leverage = 1 / len(x) + (x.to_numpy() - float(x.mean())) ** 2 / float(
        np.sum((x - x.mean()) ** 2)
    )
    mse = float(model.mse_resid)
    cooks = (residual**2 / (2 * mse)) * leverage / (1 - leverage) ** 2
    external_variance = (model.df_resid * mse - residual**2 / (1 - leverage)) / (
        model.df_resid - 1
    )
    studentized = residual / np.sqrt(external_variance * (1 - leverage))
    bp = het_breuschpagan(residual, model.model.exog)
    reset = linear_reset(model, power=2, use_f=True)
    jb = stats.jarque_bera(residual)
    influence = pd.DataFrame(
        {
            "transaction_key": train.transaction_key,
            "cooks_distance": cooks,
            "leverage": leverage,
            "studentized_residual": studentized,
        }
    )
    influence.to_csv(output / "influence.csv", index=False, float_format="%.12g")
    diagnostics = {
        "breusch_pagan_lm": float(bp[0]),
        "breusch_pagan_p": float(bp[1]),
        "reset_f": float(reset.fvalue),
        "reset_p": float(reset.pvalue),
        "jarque_bera": float(jb.statistic),
        "jarque_bera_p": float(jb.pvalue),
        "cooks_threshold": 4 / len(train),
        "cook_flags": int((cooks > 4 / len(train)).sum()),
        "leverage_threshold": 4 / len(train),
        "leverage_flags": int((leverage > 4 / len(train)).sum()),
        "studentized_abs_gt_3": int((np.abs(studentized) > 3).sum()),
        "clusters": int(train.parcel_key.nunique()),
        "repeat_events": int(len(train) - train.parcel_key.nunique()),
        "limitations": "Large samples give formal tests high power; cluster covariance accounts for within-parcel correlation only, not temporal or spatial dependence.",
    }
    (output / "diagnostics.json").write_text(json.dumps(diagnostics, indent=2) + "\n")
    median = float(y.median())
    median_ppsf = float((y / x).median())
    metrics = []
    for name, frame in cohorts.items():
        if name == "train":
            continue
        area = frame.finished_living_area.to_numpy(dtype=float)
        actual = frame.hpi_price
        for predictor, pred in [
            ("ols", result["intercept"] + result["slope_per_sqft"] * area),
            ("training_median", np.full(len(frame), median)),
            ("training_median_ppsf", median_ppsf * area),
        ]:
            metrics.append(
                {
                    "cohort": name,
                    "model": predictor,
                    "parcels": frame.parcel_key.nunique(),
                    **performance(actual, np.asarray(pred)),
                }
            )
    pd.DataFrame(metrics).to_csv(
        output / "performance.csv", index=False, float_format="%.12g"
    )
    (output / "performance.json").write_text(
        json.dumps(
            {
                "baselines": {"median": median, "median_ppsf": median_ppsf},
                "metrics": metrics,
            },
            indent=2,
        )
        + "\n"
    )
    groups = []
    for name in ("test", "external_all", "external_listed", "external_prelisting"):
        frame = cohorts[name].copy()
        frame["size_band"] = pd.cut(
            frame.finished_living_area,
            [0, 1000, 1500, 2000, 3000, np.inf],
            include_lowest=True,
        ).astype(str)
        frame["price_band"] = pd.cut(
            frame.hpi_price,
            [0, 100000, 200000, 300000, 500000, np.inf],
            include_lowest=True,
        ).astype(str)
        for field in ("municipality", "size_band", "sale_year", "price_band"):
            for group, subset in frame.groupby(field, dropna=False, observed=True):
                if len(subset) < 10:
                    continue
                prediction = result["intercept"] + result[
                    "slope_per_sqft"
                ] * subset.finished_living_area.to_numpy(dtype=float)
                groups.append(
                    {
                        "cohort": name,
                        "dimension": field,
                        "group": str(group),
                        "parcels": subset.parcel_key.nunique(),
                        **performance(subset.hpi_price, np.asarray(prediction)),
                    }
                )
    pd.DataFrame(groups).to_csv(
        output / "performance-groups.csv", index=False, float_format="%.12g"
    )
    sensitivity = []
    training_all = ready[ready.transaction_key.isin(train_ids)].copy()
    variants = []
    for age in (1, 3, 5, None):
        sample = (
            training_all
            if age is None
            else training_all[
                training_all.assessment_date
                >= training_all.sale_date - pd.DateOffset(years=age)
            ]
        )
        variants.append(
            (
                f"age_{age or 'unrestricted'}_fhfa",
                sample.dropna(subset=["hpi_price"]),
                "hpi_price",
            )
        )
    for target in ("nominal", "cpi_price", "sensitivity_price"):
        matched = cohorts["train"].dropna(subset=[target]).copy()
        if (matched[target] <= 0).any() or not np.isfinite(matched[target]).all():
            raise ValueError("Sensitivity prices must be finite and positive")
        variants.extend(
            (
                (f"{target}_matched_fhfa", matched, "hpi_price"),
                (target, matched, target),
            )
        )
    # Sort by reconstructed sale date and stable pseudonymous event key; one sale per parcel.
    one = (
        cohorts["train"]
        .sort_values(["parcel_key", "sale_date", "transaction_key"])
        .drop_duplicates("parcel_key", keep="last")
    )
    variants.append(("one_latest_sale_per_parcel", one, "hpi_price"))
    for label, frame, target in variants:
        fit = sm.OLS(
            frame[target].astype(float),
            sm.add_constant(frame.finished_living_area.astype(float)),
        ).fit()
        clustered_fit = fit.get_robustcov_results(
            cov_type="cluster",
            groups=frame.parcel_key.astype(str).to_numpy(),
            use_t=True,
        )
        interval = clustered_fit.conf_int()[1]
        sensitivity.append(
            {
                "variant": label,
                "target": target,
                "events": len(frame),
                "parcels": frame.parcel_key.nunique(),
                "slope": float(fit.params.iloc[1]),
                "cluster_ci_low": float(interval[0]),
                "cluster_ci_high": float(interval[1]),
                "cluster_p_two_sided": float(clustered_fit.pvalues[1]),
                "r_squared": float(fit.rsquared),
            }
        )
    pd.DataFrame(sensitivity).to_csv(
        output / "sensitivity.csv", index=False, float_format="%.12g"
    )
    analysis = []
    for name in ("train", "test", "external_all"):
        frame = cohorts[name].copy()
        frame["analysis_cohort"] = name
        frame["documented_prelisting"] = frame.transaction_key.isin(prelisting)
        analysis.append(frame)
    combined = pd.concat(analysis, ignore_index=True)
    selected = [
        "transaction_key",
        "parcel_key",
        "sale_year",
        "sale_quarter",
        "municipality",
        "nominal",
        "hpi_price",
        "cpi_price",
        "sensitivity_price",
        "finished_living_area",
        "assessment_age_days",
        "analysis_cohort",
        "documented_listing",
        "documented_prelisting",
    ]
    combined[selected].to_csv(
        output / "analysis-data.csv", index=False, float_format="%.12g"
    )
    train_desc = train.copy()
    train_desc["price_per_sqft"] = (
        train_desc.hpi_price / train_desc.finished_living_area
    )
    variables = [
        "finished_living_area",
        "nominal",
        "hpi_price",
        "price_per_sqft",
        "assessment_age_days",
        "sale_year",
    ]
    descriptions = train_desc[variables].describe(percentiles=[0.25, 0.5, 0.75]).T
    descriptions["missing"] = train_desc[variables].isna().sum()
    descriptions.to_csv(output / "descriptive-statistics.csv", float_format="%.12g")
    train_desc[variables].corr(method="pearson").to_csv(
        output / "pearson-correlations.csv", float_format="%.12g"
    )
    train.municipality.fillna("Unknown").value_counts().rename_axis(
        "municipality"
    ).reset_index(name="events").to_csv(output / "geographic-coverage.csv", index=False)
    comparison = []
    for name in (
        "train",
        "test",
        "external_all",
        "external_listed",
        "external_prelisting",
    ):
        frame = cohorts[name]
        comparison.append(
            {
                "cohort": name,
                "events": len(frame),
                "parcels": int(frame.parcel_key.nunique()),
                "median_sqft": float(frame.finished_living_area.median())
                if len(frame)
                else None,
                "median_fhfa_price": float(frame.hpi_price.median())
                if len(frame)
                else None,
                "median_sale_year": float(frame.sale_year.median())
                if len(frame)
                else None,
            }
        )
    pd.DataFrame(comparison).to_csv(
        output / "cohort-characteristics.csv", index=False, float_format="%.12g"
    )
    plt.rcParams.update({"savefig.dpi": 300, "figure.dpi": 120, "font.size": 10})
    top_municipalities = (
        train.municipality.fillna("Unknown").value_counts().head(15).sort_values()
    )
    fig, ax = plt.subplots(figsize=(8, 6))
    ax.barh(
        top_municipalities.index.astype(str),
        top_municipalities.to_numpy(),
        color="#245c87",
    )
    ax.set(xlabel="Training events", title="Municipalities with most training events")
    fig.tight_layout()
    fig.savefig(output / "municipalities.png", metadata={"Software": "D610"})
    plt.close(fig)
    for field, title in [
        ("finished_living_area", "Finished area (square feet)"),
        ("nominal", "Nominal sale price ($)"),
        ("hpi_price", "FHFA adjusted price ($)"),
        ("price_per_sqft", "FHFA price per square foot ($)"),
        ("assessment_age_days", "Assessment age (days)"),
        ("sale_year", "Sale year"),
    ]:
        values = train_desc[field]
        fig, ax = plt.subplots(figsize=(7, 4.5))
        ax.hist(values, bins=40, color="#245c87", edgecolor="white")
        ax.set(
            xlabel=title,
            ylabel="Training events",
            title=f"Training distribution: {title}",
        )
        fig.tight_layout()
        fig.savefig(output / f"histogram-{field}.png", metadata={"Software": "D610"})
        plt.close(fig)
        fig, ax = plt.subplots(figsize=(7, 3))
        ax.boxplot(values, orientation="horizontal")
        ax.set(xlabel=title, title=f"Training boxplot: {title}")
        fig.tight_layout()
        fig.savefig(output / f"boxplot-{field}.png", metadata={"Software": "D610"})
        plt.close(fig)
    # Plot the full model but cap displayed points deterministically for legibility.
    plot = train.iloc[np.linspace(0, len(train) - 1, min(4000, len(train)), dtype=int)]
    grid = np.linspace(float(x.min()), float(x.max()), 200)
    pred = model.get_prediction(sm.add_constant(grid)).summary_frame(alpha=0.05)
    fig, ax = plt.subplots(figsize=(7, 5))
    ax.scatter(
        plot.finished_living_area,
        plot.hpi_price,
        s=7,
        alpha=0.25,
        label="Training events (display sample)",
    )
    ax.plot(grid, pred["mean"], color="#a32929", label="OLS fitted mean")
    ax.fill_between(
        grid,
        pred["mean_ci_lower"].to_numpy(),
        pred["mean_ci_upper"].to_numpy(),
        alpha=0.2,
        color="#a32929",
        label="95% conventional mean confidence band",
    )
    ax.set(
        xlabel="Finished living area (square feet)",
        ylabel="FHFA adjusted price ($)",
        title="Countywide OLS: retrospective training data",
    )
    ax.legend()
    fig.tight_layout()
    fig.savefig(output / "regression-scatter.png", metadata={"Software": "D610"})
    plt.close(fig)
    display = np.linspace(0, len(train) - 1, min(5000, len(train)), dtype=int)
    fig, ax = plt.subplots(figsize=(7, 4.5))
    ax.scatter(
        np.asarray(model.fittedvalues)[display], residual[display], s=7, alpha=0.35
    )
    ax.axhline(0, color="black")
    ax.set(
        xlabel="Fitted FHFA price ($)",
        ylabel="Residual ($)",
        title="Training residuals versus fitted",
    )
    fig.tight_layout()
    fig.savefig(output / "residuals.png", metadata={"Software": "D610"})
    plt.close(fig)
    # A deterministic quantile sample retains both tails without rendering tens of thousands of points.
    sorted_res = np.sort(residual)
    idx = np.linspace(0, len(sorted_res) - 1, min(5000, len(sorted_res)), dtype=int)
    theory = stats.norm.ppf((idx + 0.5) / len(sorted_res))
    z = (sorted_res[idx] - float(np.mean(residual))) / float(np.std(residual, ddof=1))
    fig, ax = plt.subplots(figsize=(5, 5))
    ax.scatter(theory, z, s=6, alpha=0.4)
    lim = [
        min(float(theory.min()), float(z.min())),
        max(float(theory.max()), float(z.max())),
    ]
    ax.plot(lim, lim, color="#a32929")
    ax.set(
        xlabel="Normal theoretical quantile",
        ylabel="Standardized residual quantile",
        title="Residual Q–Q plot",
    )
    fig.tight_layout()
    fig.savefig(output / "qq-plot.png", metadata={"Software": "D610"})
    plt.close(fig)
    for name, values, threshold in [
        ("cooks-distance", cooks, 4 / len(train)),
        ("studentized-residuals", studentized, 3),
    ]:
        fig, ax = plt.subplots(figsize=(7, 4.5))
        ax.scatter(np.arange(len(values))[display], values[display], s=6, alpha=0.4)
        ax.axhline(threshold, color="#a32929", label=f"threshold {threshold:.3g}")
        if name == "studentized-residuals":
            ax.axhline(-threshold, color="#a32929")
        ax.set(
            xlabel="Training event order (display sample)",
            ylabel=name.replace("-", " "),
            title=name.replace("-", " ").title(),
        )
        ax.legend()
        fig.tight_layout()
        fig.savefig(output / f"{name}.png", metadata={"Software": "D610"})
        plt.close(fig)
    primary_test = next(
        m for m in metrics if m["cohort"] == "test" and m["model"] == "ols"
    )
    primary_external = next(
        m for m in metrics if m["cohort"] == "external_all" and m["model"] == "ols"
    )
    p_text = (
        "< 1e-300 (numerical underflow)"
        if result["clustered_slope_p_two_sided"] == 0
        else f"= {result['clustered_slope_p_two_sided']:.6g}"
    )
    (output / "methodology-findings.md").write_text(
        f"""# Countywide residential market-price model — retrospective\n\nThe fixed specification uses a five-calendar-year maximum assessment age, one independent variable (finished living area), an intercept and the 2026Q3 Pittsburgh FHFA adjusted market price. It preserves repeat sales and uses parcel-clustered inference. It is an observational association, not a causal effect or leakage-verified historical forecast. Source archive publication timing and historical index vintages remain unverified.\n\nTraining: {len(train):,} events / {train.parcel_key.nunique():,} parcels. Equation: adjusted price = {result["intercept"]:.2f} + {result["slope_per_sqft"]:.2f} × square feet; per 100 square feet ${result["difference_per_100_sqft"]:.2f}. Parcel-clustered slope p {p_text}; at two-sided alpha .05 we {result["decision"]} the null of zero slope. R²={result["r_squared"]:.4f}. Conventional, HC3 and clustered estimates and confidence intervals are in regression-results.csv.\n\nInternal testing has {len(cohorts["test"]):,} events / {cohorts["test"].parcel_key.nunique():,} parcels, MAE ${primary_test["mae"]:,.2f}, RMSE ${primary_test["rmse"]:,.2f}, R²={primary_test["r_squared"]:.4f}. External sheriff-linked validation has {len(cohorts["external_all"]):,} events / {cohorts["external_all"].parcel_key.nunique():,} parcels, MAE ${primary_external["mae"]:,.2f}, RMSE ${primary_external["rmse"]:,.2f}, R²={primary_external["r_squared"]:.4f}. See performance.csv for signed errors, percentage bands and two training-derived baselines; external listing and prelisting cohorts are reported separately. All are recorded market sale prices, never auction prices.\n\nBreusch–Pagan p={diagnostics["breusch_pagan_p"]:.5g}; RESET p={diagnostics["reset_p"]:.5g}; Jarque–Bera p={diagnostics["jarque_bera_p"]:.5g}. Zero-valued p-values indicate numerical underflow, not exactly zero probability. Large samples make formal tests sensitive to small departures. See diagnostic plots and diagnostics.json; no flagged observation was removed. Clustered standard errors address within-parcel dependence only; geographic and temporal dependence may remain. Confidence band in the scatterplot is conventional, not cluster-robust.\n\nCohort differences and geographic coverage are summarized in cohort-characteristics.csv and geographic-coverage.csv. Sheriff-linked parcels were held out, but a single nonrandom external cohort cannot establish broad generalization. Sale-date assessment and 2026 index vintages have not been shown available at historical sale dates, and property changes between observation and sale are unknown. Report these results as retrospective associations and descriptive holdout performance, not deployment-ready valuations.\n""",
        encoding="utf-8",
    )
    (output / "data-dictionary.md").write_text(
        "# Analysis dataset\n\nPseudonymous event and parcel keys, sale year/quarter, municipality, recorded nominal and independent adjusted market prices, area, assessment age and cohort labels. Documented listing/prelisting are evidence-derived booleans. No names, addresses, raw identifiers or auction prices. Pseudonyms and prices remain linkable; keep private.\n",
        encoding="utf-8",
    )
    external_listed = next(
        m for m in metrics if m["cohort"] == "external_listed" and m["model"] == "ols"
    )
    external_pre = next(
        m
        for m in metrics
        if m["cohort"] == "external_prelisting" and m["model"] == "ols"
    )
    (output / "external-validation.md").write_text(
        f"""# Sheriff-linked external validation — retrospective\n\nThe unchanged countywide model was evaluated on reserved sheriff-linked market transactions. All eligible sheriff-linked: {len(cohorts["external_all"])} events / {cohorts["external_all"].parcel_key.nunique()} parcels, MAE ${primary_external["mae"]:,.2f}, RMSE ${primary_external["rmse"]:,.2f}, R² {primary_external["r_squared"]:.4f}, mean prediction-minus-observation error ${primary_external["mean_signed_error"]:,.2f}.\n\nDocumented listing: {len(cohorts["external_listed"])} events / {cohorts["external_listed"].parcel_key.nunique()} parcels, MAE ${external_listed["mae"]:,.2f}, R² {external_listed["r_squared"]:.4f}. Documented prelisting: {len(cohorts["external_prelisting"])} events / {cohorts["external_prelisting"].parcel_key.nunique()} parcels, MAE ${external_pre["mae"]:,.2f}, R² {external_pre["r_squared"]:.4f}. These sets may overlap completely; repeated events are counted once each, parcels separately.\n\nCountywide test MAE ${primary_test["mae"]:,.2f}, R² {primary_test["r_squared"]:.4f}. A negative external R² indicates squared error worse than the external cohort mean benchmark, not negative correlation. Mean signed error is prediction minus recorded market price. The price-per-square-foot and fixed median baselines are derived exclusively from countywide training; see performance.csv. Group metrics with fewer than ten events are suppressed, but remaining groups can still be small. Cohort differences and nonrandom listing/assessment coverage limit transportability. Both source vintages and index revisions are retrospective; no auction prices are used.\n""",
        encoding="utf-8",
    )
    (output / "sensitivity-analysis.md").write_text(
        "# Prespecified sensitivities\n\nSee sensitivity.csv for one-, three-, five-year and unrestricted prior assessments; nominal and separate CPI measures; and one latest sale per parcel. Adjusted-price alternatives each include a baseline FHFA fit on exactly the same event IDs. Every slope interval and p-value is parcel-clustered; zero numerical p-values represent underflow. All sensitivity models reuse the frozen training parcel assignment, do not remove outliers, and are observational rather than historical forecasts.\n",
        encoding="utf-8",
    )
    (output / "screenshot-checklist.md").write_text(
        "# D610 evidence checklist\n\n1. Show frozen v11 source hashes, baseline and sample-funnel.csv without exposing identifiers.\n2. Show frozen specification, five-year filtering and parcel-disjoint split.\n3. Show descriptive statistics, geographic coverage and charts.\n4. Show OLS/clustered/HC3 coefficients, diagnostics and influential-point thresholds.\n5. Show internal, sheriff-linked, documented listing and prelisting comparisons and matched sensitivity models.\n6. Show manifest and commands; label every result retrospective and redact identifying rows.\n",
        encoding="utf-8",
    )
    inputs = {
        "countywide": file_hash(folder / "summary.json"),
        "prices": file_hash(prices / "summary.json"),
        "inventory": file_hash(inventory / "manifest.json"),
        "assessments": file_hash(assessments / "manifest.json"),
        "listings": file_hash(listings / "manifest.json"),
        "pseudonym_key": file_hash(listings / "pseudonym.key"),
    }
    manifest = {
        "version": VERSION,
        "inputs": inputs,
        "packages": {
            n: version(n)
            for n in ("pandas", "statsmodels", "scipy", "numpy", "matplotlib")
        },
        "outputs": {
            p.name: file_hash(p) for p in sorted(output.iterdir()) if p.is_file()
        },
    }
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return output / "regression-results.json"
