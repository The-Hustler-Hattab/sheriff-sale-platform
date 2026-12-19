"""Exploratory comparison of countywide and latest pre-listing sheriff sales."""

import json
from importlib.metadata import version
from pathlib import Path
from typing import TypedDict

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import statsmodels.api as sm  # type: ignore[import-untyped]  # Statsmodels has no typing metadata.
from scipy import stats  # type: ignore[import-untyped]  # SciPy provides no typing metadata.

from sheriff_pipeline.assessments.csv_layout import file_hash
from sheriff_pipeline.transactions.county_regression import load_data, performance
from sheriff_pipeline.transactions.research import load_cohorts

VERSION = "comparative-residential-v1"


class Overlap(TypedDict):
    """Observed common support and event/parcel denominators."""

    shared_area_min: float
    shared_area_max: float
    selection_area_min: float
    selection_area_max: float
    shared_year_municipality_strata: int
    sheriff_events: int
    sheriff_parcels: int
    county_events: int
    county_parcels: int


def contrast(
    params: np.ndarray, covariance: np.ndarray, df: float, weights: np.ndarray
) -> dict[str, float]:
    """Calculate a two-sided Student-t contrast using the selected covariance."""
    estimate = float(weights @ params)
    standard_error = float(np.sqrt(weights @ covariance @ weights))
    if not np.isfinite(standard_error) or standard_error <= 0 or df <= 0:
        raise ValueError("Contrast has nonpositive variance or degrees of freedom")
    statistic = estimate / standard_error
    critical = float(stats.t.ppf(0.975, df))
    return {
        "estimate": estimate,
        "standard_error": standard_error,
        "t": statistic,
        "p_two_sided": float(2 * stats.t.sf(abs(statistic), df)),
        "ci_low": estimate - critical * standard_error,
        "ci_high": estimate + critical * standard_error,
        "degrees_freedom": df,
    }


def load_inputs(
    county: Path, previous: Path, capstone: Path, original: Path
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, dict[str, object]]:
    """Reconcile frozen outputs and reproduce latest-sale-first sheriff membership."""
    ready, internal, external, manifest = load_data(county)
    model_manifest = json.loads((previous / "manifest.json").read_bytes())
    model = json.loads((previous / "regression-results.json").read_bytes())
    funnel = pd.read_csv(previous / "sample-funnel.csv")
    for name in ("regression-results.json", "sample-funnel.csv", "analysis-data.csv"):
        if file_hash(previous / name) != model_manifest["outputs"][name]:
            raise ValueError("Previous model evidence hash mismatch")
    if model_manifest["inputs"]["countywide"] != file_hash(county / "summary.json"):
        raise ValueError("Previous model references a different countywide snapshot")
    expected = {
        ("train", "fhfa_available"): 25818,
        ("test", "fhfa_available"): 37491,
        ("external_all", "fhfa_available"): 286,
        ("external_prelisting", "within_five_years_and_fhfa"): 65,
    }
    for (cohort, stage), n in expected.items():
        selected = funnel[(funnel.cohort == cohort) & (funnel.stage == stage)]
        if len(selected) != 1 or int(selected.events.iloc[0]) != n:
            raise ValueError("Previous model sample counts do not reconcile")
    prelisting_row = funnel[
        (funnel.cohort == "external_prelisting")
        & (funnel.stage == "within_five_years_and_fhfa")
    ]
    if int(prelisting_row.parcels.iloc[0]) != 59:
        raise ValueError("Prior pre-listing parcel count does not reconcile")
    selected = load_cohorts(capstone)["5y"]
    original_manifest = json.loads((original / "manifest.json").read_bytes())
    if (
        file_hash(original / "research-data.csv")
        != original_manifest["outputs"]["research-data.csv"]
    ):
        raise ValueError("Original sheriff research dataset hash mismatch")
    old = pd.read_csv(
        original / "research-data.csv",
        dtype={"observation_id": "string", "parcel_key": "string"},
    )
    if set(zip(selected.observation_id, selected.parcel_key, strict=True)) != set(
        zip(old.observation_id, old.parcel_key, strict=True)
    ):
        raise ValueError("Latest-sale-first membership differs from original research")
    sheriff = ready.merge(
        selected[["observation_id", "parcel_key"]],
        left_on=["transaction_key", "parcel_key"],
        right_on=["observation_id", "parcel_key"],
        validate="one_to_one",
    )
    if (
        len(sheriff) != 59
        or sheriff.parcel_key.nunique() != 59
        or sheriff.hpi_price.isna().any()
    ):
        raise ValueError("Sheriff latest-sales cohort or FHFA coverage mismatch")
    if not set(sheriff.transaction_key) <= set(external.transaction_key):
        raise ValueError("Sheriff sample is not reserved from prior countywide model")
    # Use both prior disjoint countywide partitions as a descriptive comparison;
    # the interaction is newly fitted and must not be called independent validation.
    county_ids = set(internal.transaction_key)
    comparison = ready[ready.transaction_key.isin(county_ids)].copy()
    comparison = comparison[
        (comparison.assessment_date >= comparison.sale_date - pd.DateOffset(years=5))
        & comparison.hpi_price.notna()
    ].copy()
    if len(comparison) != 25818 + 37491 or not set(comparison.parcel_key).isdisjoint(
        set(sheriff.parcel_key)
    ):
        raise ValueError("County comparison count or parcel separation mismatch")
    return sheriff, comparison, selected, model


def common_support(
    sheriff: pd.DataFrame, county: pd.DataFrame
) -> tuple[pd.DataFrame, pd.DataFrame, Overlap]:
    """Retain shared year/municipality strata and overlapping observed area ranges."""
    if sheriff.municipality.isna().any():
        raise ValueError("Sheriff municipality missing for overlap analysis")
    county = county.dropna(subset=["municipality"]).copy()
    keys = ["sale_year", "municipality"]
    sheriff_pairs = set(map(tuple, sheriff[keys].itertuples(index=False, name=None)))
    county_pairs = set(map(tuple, county[keys].itertuples(index=False, name=None)))
    shared = sheriff_pairs & county_pairs
    sheriff = sheriff[
        [tuple(x) in shared for x in sheriff[keys].itertuples(index=False, name=None)]
    ].copy()
    county = county[
        [tuple(x) in shared for x in county[keys].itertuples(index=False, name=None)]
    ].copy()
    if len(sheriff) < 5 or len(county) < 5:
        raise ValueError("Insufficient shared geography/year support")
    low = max(
        float(sheriff.finished_living_area.min()),
        float(county.finished_living_area.min()),
    )
    high = min(
        float(sheriff.finished_living_area.max()),
        float(county.finished_living_area.max()),
    )
    if low >= high:
        raise ValueError("No overlapping observed area support")
    selection_min, selection_max = low, high
    sheriff = sheriff[sheriff.finished_living_area.between(low, high)].copy()
    county = county[county.finished_living_area.between(low, high)].copy()
    # Trim strata again because area support can empty a stratum in either population.
    shared = set(map(tuple, sheriff[keys].itertuples(index=False, name=None))) & set(
        map(tuple, county[keys].itertuples(index=False, name=None))
    )
    sheriff = sheriff[
        [tuple(x) in shared for x in sheriff[keys].itertuples(index=False, name=None)]
    ].copy()
    county = county[
        [tuple(x) in shared for x in county[keys].itertuples(index=False, name=None)]
    ].copy()
    if sheriff.empty or county.empty:
        raise ValueError("No shared strata remain after area trimming")
    low = max(
        float(sheriff.finished_living_area.min()),
        float(county.finished_living_area.min()),
    )
    high = min(
        float(sheriff.finished_living_area.max()),
        float(county.finished_living_area.max()),
    )
    if low >= high:
        raise ValueError("No common area support remains after stratum filtering")
    return (
        sheriff,
        county,
        {
            "shared_area_min": low,
            "shared_area_max": high,
            "selection_area_min": selection_min,
            "selection_area_max": selection_max,
            "shared_year_municipality_strata": len(shared),
            "sheriff_events": len(sheriff),
            "sheriff_parcels": sheriff.parcel_key.nunique(),
            "county_events": len(county),
            "county_parcels": county.parcel_key.nunique(),
        },
    )


def run(
    county: Path, previous: Path, capstone: Path, original: Path, output: Path
) -> Path:
    """Fit prespecified sheriff and overlap-restricted interaction models offline."""
    sheriff, county_sales, selected, prior_model = load_inputs(
        county, previous, capstone, original
    )
    output.mkdir(parents=True, exist_ok=False)
    spec = {
        "version": VERSION,
        "sheriff_selection": "latest eligible pre-listing sale per parcel before checking features, five-year maximum age",
        "sheriff_model": "FHFA 2026Q3 price ~ 1 + finished square feet",
        "sheriff_sensitivity": "nominal price, identical events",
        "interaction": "FHFA price ~ 1 + centered square feet + sheriff indicator + centered square feet × sheriff indicator",
        "center_sqft": 1500,
        "interaction_covariance": "parcel-clustered, finite sample correction, Student t with clusters minus one degrees of freedom",
        "comparison": "pooled frozen county training and testing events; restrict both groups to common municipality-year strata and common observed area range",
        "alpha": 0.05,
        "two_sided": True,
        "interpretation": "exploratory, retrospective, not independently validated; previous external validation was inspected",
        "prior_model_sha256": file_hash(previous / "regression-results.json"),
    }
    (output / "specification.json").write_text(json.dumps(spec, indent=2) + "\n")
    merge = sheriff.merge(
        selected[
            ["observation_id", "historical_finished_area", "nominal", "hpi_price"]
        ],
        on="observation_id",
        suffixes=("", "_original"),
        validate="one_to_one",
    )
    for current, former in [
        ("finished_living_area", "historical_finished_area"),
        ("nominal", "nominal_original"),
        ("hpi_price", "hpi_price_original"),
    ]:
        if not np.allclose(
            merge[current].to_numpy(dtype=float),
            merge[former].to_numpy(dtype=float),
            rtol=0,
            atol=0.005,
        ):
            raise ValueError(
                "Sheriff sample numeric values differ from frozen original"
            )
    sheriff = sheriff.sort_values("transaction_key").reset_index(drop=True)
    models = []
    for target in ("hpi_price", "nominal"):
        x = sheriff.finished_living_area.astype(float)
        y = sheriff[target].astype(float)
        fitted = sm.OLS(y, sm.add_constant(x)).fit()
        for covariance, fit in [
            ("conventional", fitted),
            ("HC3", fitted.get_robustcov_results(cov_type="HC3", use_t=True)),
        ]:
            param = np.asarray(fit.params, dtype=float)
            cov = np.asarray(fit.cov_params(), dtype=float)
            for term, weights in [
                ("intercept", np.array([1.0, 0.0])),
                ("slope_per_sqft", np.array([0.0, 1.0])),
            ]:
                models.append(
                    {
                        "target": target,
                        "covariance": covariance,
                        "term": term,
                        "events": len(sheriff),
                        "parcels": sheriff.parcel_key.nunique(),
                        "r_squared": float(fitted.rsquared),
                        **contrast(param, cov, float(fitted.df_resid), weights),
                    }
                )
    pd.DataFrame(models).to_csv(
        output / "sheriff-regression.csv", index=False, float_format="%.12g"
    )
    shared_sheriff, shared_county, overlap = common_support(sheriff, county_sales)
    shared_sheriff["group"] = "sheriff"
    shared_county["group"] = "county"
    pooled = pd.concat([shared_county, shared_sheriff], ignore_index=True)
    if set(shared_sheriff.parcel_key) & set(shared_county.parcel_key):
        raise ValueError("Sheriff and comparison parcel groups overlap")
    centered = pooled.finished_living_area.astype(float) - 1500
    indicator = (pooled.group == "sheriff").astype(float)
    design = pd.DataFrame(
        {
            "intercept": 1.0,
            "area_centered": centered,
            "sheriff": indicator,
            "interaction": centered * indicator,
        }
    )
    fitted = sm.OLS(pooled.hpi_price.astype(float), design).fit()
    clustered = fitted.get_robustcov_results(
        cov_type="cluster", groups=pooled.parcel_key.astype(str).to_numpy(), use_t=True
    )
    params = np.asarray(clustered.params, dtype=float)
    cov = np.asarray(clustered.cov_params(), dtype=float)
    df = float(pooled.parcel_key.nunique() - 1)
    comparisons = {
        name: contrast(params, cov, df, np.array(w, dtype=float))
        for name, w in {
            "county_slope": [0, 1, 0, 0],
            "sheriff_slope": [0, 1, 0, 1],
            "slope_difference": [0, 0, 0, 1],
            "group_difference_at_1500": [0, 0, 1, 0],
        }.items()
    }
    chosen = sorted(
        set(
            float(v)
            for v in shared_sheriff.finished_living_area.quantile(
                [0.25, 0.5, 0.75]
            ).tolist()
        )
    )
    for value in chosen:
        if not overlap["shared_area_min"] <= value <= overlap["shared_area_max"]:
            raise ValueError("Price contrast outside shared area support")
        comparisons[f"group_difference_at_{value:g}_sqft"] = contrast(
            params, cov, df, np.array([0, 0, 1, value - 1500], dtype=float)
        )
    interaction = {
        "center_sqft": 1500,
        "events": len(pooled),
        "parcels": pooled.parcel_key.nunique(),
        "r_squared": float(fitted.rsquared),
        "clusters": pooled.parcel_key.nunique(),
        "coefficient_order": list(design.columns),
        "coefficients": params.tolist(),
        "contrasts": comparisons,
        "covariance": "clustered by parcel, small-sample correction, Student t",
        "price_contrast_points": "quartiles of shared sheriff group, within global shared area range; no municipality-year adjustment is included in model",
    }
    (output / "interaction-results.json").write_text(
        json.dumps(interaction, indent=2) + "\n"
    )
    pd.DataFrame(
        [{"contrast": name, **value} for name, value in comparisons.items()]
    ).to_csv(output / "interaction-contrasts.csv", index=False, float_format="%.12g")
    sheriff_fit = sm.OLS(
        sheriff.hpi_price.astype(float),
        sm.add_constant(sheriff.finished_living_area.astype(float)),
    ).fit()
    sheriff["sheriff_fit"] = sheriff_fit.predict(
        sm.add_constant(sheriff.finished_living_area.astype(float))
    )
    sheriff["county_prior_prediction"] = (
        float(str(prior_model["intercept"]))
        + float(str(prior_model["slope_per_sqft"])) * sheriff.finished_living_area
    )
    sheriff["sheriff_residual"] = sheriff.hpi_price - sheriff.sheriff_fit
    sheriff["county_prior_error"] = sheriff.county_prior_prediction - sheriff.hpi_price
    scores = {
        "sheriff_model_in_sample": performance(
            sheriff.hpi_price, sheriff.sheriff_fit.to_numpy(dtype=float)
        ),
        "previous_county_model_on_same_59": performance(
            sheriff.hpi_price, sheriff.county_prior_prediction.to_numpy(dtype=float)
        ),
        "warning": "Sheriff model fitted and assessed on the same 59 properties; not independent validation. Previous county model performance was already inspected.",
    }
    (output / "prediction-comparison.json").write_text(
        json.dumps(scores, indent=2) + "\n"
    )
    coverage = []
    for name, frame in [
        ("sheriff_full", sheriff),
        ("county_all", county_sales),
        ("sheriff_shared", shared_sheriff),
        ("county_shared", shared_county),
    ]:
        for dimension in ("sale_year", "municipality"):
            for group_value, subset in frame.groupby(
                dimension, dropna=False, observed=True
            ):
                coverage.append(
                    {
                        "population": name,
                        "dimension": dimension,
                        "value": str(group_value),
                        "events": len(subset),
                        "parcels": subset.parcel_key.nunique(),
                    }
                )
    pd.DataFrame(coverage).to_csv(output / "overlap-coverage.csv", index=False)
    size_summary = []
    for name, frame in [
        ("sheriff_full", sheriff),
        ("county_all", county_sales),
        ("sheriff_shared", shared_sheriff),
        ("county_shared", shared_county),
    ]:
        values = frame.finished_living_area
        size_summary.append(
            {
                "population": name,
                "events": len(frame),
                "parcels": frame.parcel_key.nunique(),
                "min": float(values.min()),
                "q1": float(values.quantile(0.25)),
                "median": float(values.median()),
                "q3": float(values.quantile(0.75)),
                "max": float(values.max()),
            }
        )
    pd.DataFrame(size_summary).to_csv(
        output / "size-overlap.csv", index=False, float_format="%.12g"
    )
    pooled_fields = [
        "transaction_key",
        "parcel_key",
        "sale_year",
        "municipality",
        "finished_living_area",
        "nominal",
        "hpi_price",
        "group",
    ]
    pooled[pooled_fields].to_csv(
        output / "interaction-data.csv", index=False, float_format="%.12g"
    )
    sheriff[
        [
            "transaction_key",
            "parcel_key",
            "sale_year",
            "municipality",
            "finished_living_area",
            "nominal",
            "hpi_price",
            "sheriff_fit",
            "county_prior_prediction",
            "sheriff_residual",
            "county_prior_error",
        ]
    ].to_csv(output / "sheriff-analysis.csv", index=False, float_format="%.12g")
    plt.rcParams.update({"figure.dpi": 120, "savefig.dpi": 300, "font.size": 10})
    county_display = shared_county.iloc[
        np.linspace(0, len(shared_county) - 1, min(4000, len(shared_county)), dtype=int)
    ]
    fig, ax = plt.subplots(figsize=(7.5, 5))
    ax.scatter(
        county_display.finished_living_area,
        county_display.hpi_price,
        s=7,
        alpha=0.18,
        color="#326a94",
        label="County comparison (display sample)",
    )
    ax.scatter(
        shared_sheriff.finished_living_area,
        shared_sheriff.hpi_price,
        s=28,
        alpha=0.8,
        color="#a32f2f",
        label="Sheriff pre-listing",
    )
    area_grid = np.linspace(
        float(overlap["shared_area_min"]), float(overlap["shared_area_max"]), 200
    )
    for indicator_value, label, color in [
        (0, "County interaction fit", "#184a75"),
        (1, "Sheriff interaction fit", "#a32f2f"),
    ]:
        p = (
            params[0]
            + params[1] * (area_grid - 1500)
            + params[2] * indicator_value
            + params[3] * (area_grid - 1500) * indicator_value
        )
        ax.plot(area_grid, p, color=color, linewidth=2, label=label)
    ax.set(
        xlabel="Finished living area (square feet)",
        ylabel="FHFA adjusted market price ($)",
        title="Exploratory interaction: shared observed support",
    )
    ax.legend()
    fig.tight_layout()
    fig.savefig(
        output / "comparison-regression-lines.png", metadata={"Software": "D610"}
    )
    plt.close(fig)
    fig, ax = plt.subplots(figsize=(6, 5))
    ax.scatter(
        sheriff.hpi_price,
        sheriff.county_prior_prediction,
        s=23,
        alpha=0.7,
        label="Frozen county model",
    )
    ax.scatter(
        sheriff.hpi_price,
        sheriff.sheriff_fit,
        s=23,
        alpha=0.7,
        label="Sheriff fit (in sample)",
    )
    extent = [
        float(
            min(
                sheriff.hpi_price.min(),
                sheriff.sheriff_fit.min(),
                sheriff.county_prior_prediction.min(),
            )
        ),
        float(
            max(
                sheriff.hpi_price.max(),
                sheriff.sheriff_fit.max(),
                sheriff.county_prior_prediction.max(),
            )
        ),
    ]
    ax.plot(extent, extent, color="black", linewidth=1)
    ax.set(
        xlabel="Observed FHFA adjusted market price ($)",
        ylabel="Predicted adjusted price ($)",
        title="Same 59 sheriff sales: actual versus predicted",
    )
    ax.legend()
    fig.tight_layout()
    fig.savefig(output / "actual-vs-predicted.png", metadata={"Software": "D610"})
    plt.close(fig)
    fig, ax = plt.subplots(figsize=(7, 4.5))
    ax.hist(
        sheriff.sheriff_residual, bins=15, alpha=0.55, label="Sheriff model (in-sample)"
    )
    ax.hist(
        -sheriff.county_prior_error, bins=15, alpha=0.5, label="Frozen county model"
    )
    ax.axvline(0, color="black", linewidth=1)
    ax.set(
        xlabel="Observed minus predicted price ($)",
        ylabel="Properties",
        title="Residual distributions on the same sheriff sample",
    )
    ax.legend()
    fig.tight_layout()
    fig.savefig(output / "residual-distributions.png", metadata={"Software": "D610"})
    plt.close(fig)
    fig, ax = plt.subplots(figsize=(7, 3.5))
    ax.boxplot(
        [abs(sheriff.sheriff_residual), abs(sheriff.county_prior_error)],
        orientation="horizontal",
        tick_labels=["Sheriff fit (in sample)", "Frozen county model"],
    )
    ax.set(
        xlabel="Absolute prediction error ($)",
        title="Error comparison on the same 59 properties",
    )
    fig.tight_layout()
    fig.savefig(
        output / "prediction-error-comparison.png", metadata={"Software": "D610"}
    )
    plt.close(fig)
    fig, ax = plt.subplots(figsize=(7, 4.5))
    bins = np.linspace(
        float(overlap["shared_area_min"]), float(overlap["shared_area_max"]), 20
    )
    ax.hist(
        shared_county.finished_living_area,
        bins=bins.tolist(),
        density=True,
        alpha=0.5,
        label="County comparison",
    )
    ax.hist(
        shared_sheriff.finished_living_area,
        bins=bins.tolist(),
        density=True,
        alpha=0.5,
        label="Sheriff pre-listing",
    )
    ax.set(
        xlabel="Finished living area (square feet)",
        ylabel="Density",
        title="Size distribution in shared support",
    )
    ax.legend()
    fig.tight_layout()
    fig.savefig(output / "area-distributions.png", metadata={"Software": "D610"})
    plt.close(fig)
    primary = next(
        x
        for x in models
        if x["target"] == "hpi_price"
        and x["covariance"] == "HC3"
        and x["term"] == "slope_per_sqft"
    )
    nominal = next(
        x
        for x in models
        if x["target"] == "nominal"
        and x["covariance"] == "HC3"
        and x["term"] == "slope_per_sqft"
    )
    comp = comparisons["slope_difference"]
    sh_slope = comparisons["sheriff_slope"]
    ct_slope = comparisons["county_slope"]
    result = {
        "version": VERSION,
        "original_membership_matches": True,
        "selected_sheriff_events": len(sheriff),
        "selected_sheriff_parcels": sheriff.parcel_key.nunique(),
        "prior_external_events": 65,
        "countywide_training_events": 25818,
        "countywide_test_events": 37491,
        "countywide_sheriff_external_events": 286,
        "sheriff_hc3_fhfa": primary,
        "sheriff_hc3_nominal": nominal,
        "interaction": interaction,
        "overlap": overlap,
        "prediction_comparison": scores,
    }
    (output / "summary.json").write_text(json.dumps(result, indent=2) + "\n")
    sign = "reject" if float(str(primary["p_two_sided"])) < 0.05 else "fail to reject"
    text = f"""# Comparative residential market regression — exploratory\n\nThis analysis uses archived 2026Q3 FHFA-adjusted market prices and prior observations, whose publication/vintage availability at historical sale dates has not been established. It is retrospective, not a causal analysis or leakage-verified forecast. The earlier countywide external results were already inspected, so all new comparative models are exploratory. No sheriff auction price was used.\n\nThe original latest-eligible-sale-first rules reproduce the same {len(sheriff)} events and parcels as the earlier 59-property study. The prior external validation had 65 events across 59 parcels because it retained repeat sales; choosing latest before assessing area yields one event per parcel. Monetary values and areas match the earlier 59-property evidence.\n\nFor the full 59-property sheriff sample, FHFA-adjusted OLS slope is ${primary["estimate"]:.2f} per square foot; HC3 95% CI [${primary["ci_low"]:.2f}, ${primary["ci_high"]:.2f}], two-sided p={primary["p_two_sided"]:.5g}. At alpha .05, we {sign} the zero-slope null; failure to reject is not proof of no relationship. Nominal sensitivity on the same events has HC3 slope ${nominal["estimate"]:.2f}, CI [${nominal["ci_low"]:.2f}, ${nominal["ci_high"]:.2f}], p={nominal["p_two_sided"]:.5g}. Conventional and HC3 intercept/slope results are in sheriff-regression.csv.\n\nThe interaction model pools the earlier county training and test observations as a descriptive comparison, then restricts both groups to common municipality-year strata and an initial shared global area range {overlap["selection_area_min"]:.0f}–{overlap["selection_area_max"]:.0f} sqft. After selection, actual global common range is {overlap["shared_area_min"]:.0f}–{overlap["shared_area_max"]:.0f} sqft; reported price contrasts and plotted lines stay within that range. This selection is not matching within each stratum on size, nor adjustment for municipality/year in the fitted equation. The restricted comparison has {len(shared_county):,} county events / {shared_county.parcel_key.nunique():,} parcels and {len(shared_sheriff)} sheriff events / {shared_sheriff.parcel_key.nunique()} parcels, clustered by parcel. Area is centered at 1,500 sqft. County slope ${ct_slope["estimate"]:.2f}; sheriff slope ${sh_slope["estimate"]:.2f} (clustered 95% CI [${sh_slope["ci_low"]:.2f}, ${sh_slope["ci_high"]:.2f}], p={sh_slope["p_two_sided"]:.5g}); difference ${comp["estimate"]:.2f} per sqft (95% CI [${comp["ci_low"]:.2f}, ${comp["ci_high"]:.2f}], p={comp["p_two_sided"]:.5g}). Price differences at shared sheriff-area quartiles appear in interaction-contrasts.csv. Comparing significance of separate slopes alone does not test whether slopes differ; the interaction contrast does. Cluster inference uses all cluster degrees of freedom although the sheriff group has only {len(shared_sheriff)} clusters; asymptotic inference may be optimistic. Geographic dependence and within-stratum size mismatch remain concerns.\n\nThe sheriff model is fitted and scored on the same 59 properties. Its in-sample errors cannot be compared as independent validation with the fixed county model's previously inspected external errors. Countywide significance, sheriff-specific significance, between-group interaction, and prediction error answer different questions. Small sheriff sample, geographic/time and size distributions, historical-area staleness, selection into listings and unmeasured property characteristics limit interpretation and transportability. None of these results validates a deployed valuation model.\n"""
    (output / "methodology-findings.md").write_text(text, encoding="utf-8")
    (output / "data-dictionary.md").write_text(
        "# Data dictionary\n\nAll tables are de-identified but pseudonyms, geography, year and prices can be linkable; keep local. `transaction_key` and `parcel_key` are stable keyed pseudonyms; group denotes sheriff or county comparison; area is prior residential finished square feet; nominal and FHFA prices are market consideration; fitted values and errors are analytical outputs, not valuations. The sheriff fit is in-sample.\n",
        encoding="utf-8",
    )
    (output / "screenshot-checklist.md").write_text(
        "# D610 screenshot checklist\n\n1. Show frozen baseline and 59-event membership reconciliation without raw identifiers.\n2. Show sheriff model conventional/HC3 outputs and matched nominal sensitivity.\n3. Show overlap coverage, 1,500 sqft center and clustered interaction contrasts.\n4. Show comparison lines, actual/predicted, residuals, errors and area distributions.\n5. Show exploratory, retrospective and non-independent-validation caveats and manifest hashes.\n",
        encoding="utf-8",
    )
    inputs = {
        "county_summary": file_hash(county / "summary.json"),
        "county_model": file_hash(previous / "manifest.json"),
        "capstone_summary": file_hash(capstone / "summary.json"),
        "original_research": file_hash(original / "manifest.json"),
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
    return output / "summary.json"
