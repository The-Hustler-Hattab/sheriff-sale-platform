"""Offline D610 research analysis using the frozen, latest-sale-first cohort."""

import json
import re
from importlib.metadata import version
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import statsmodels.api as sm  # type: ignore[import-untyped]  # Statsmodels ships no typing metadata.
from scipy import stats  # type: ignore[import-untyped]  # SciPy ships no typing metadata in this environment.
from statsmodels.stats.diagnostic import het_breuschpagan, linear_reset  # type: ignore[import-untyped]  # Statsmodels has no typing metadata.

from sheriff_pipeline.assessments.csv_layout import file_hash

VERSION = "d610-ols-v1"
AGES = ("1y", "3y", "5y", "unrestricted")


def load_cohorts(folder: Path) -> dict[str, pd.DataFrame]:
    """Verify frozen hashes and validate latest-sale membership and temporal evidence."""
    manifest = json.loads((folder / "summary.json").read_bytes())
    funnel = json.loads((folder / "funnel.json").read_bytes())
    pre = next(
        x
        for x in funnel
        if x["scenario"] == "both" and x["stage"] == "eligible_prelisting"
    )
    if pre != {
        "scenario": "both",
        "stage": "eligible_prelisting",
        "events": 85,
        "parcels": 77,
    }:
        raise ValueError("Frozen pre-listing funnel differs from requested baseline")
    cohorts = {}
    for age, expected in (("1y", 24), ("3y", 51), ("5y", 59), ("unrestricted", 61)):
        name = f"analysis-both-latest_eligible-{age}.csv"
        path = folder / name
        if file_hash(path) != manifest["output_sha256"][name]:
            raise ValueError("Frozen cohort hash mismatch")
        frame = pd.read_csv(
            path, dtype={"parcel_key": "string", "observation_id": "string"}
        )
        if (
            len(frame) != 77
            or frame.parcel_key.isna().any()
            or frame.parcel_key.duplicated().any()
        ):
            raise ValueError(
                "Duplicate or missing parcel; expected 77 selected parcels"
            )
        frame["sale_date"] = pd.to_datetime(frame.sale_date, errors="raise")
        frame["listing_cutoff"] = pd.to_datetime(frame.listing_cutoff, errors="raise")
        frame["assessment_date"] = pd.to_datetime(
            frame.assessment_date, errors="coerce"
        )
        if not (frame.sale_date < frame.listing_cutoff).all():
            raise ValueError("Sale on or after listing cutoff")
        selected = frame.loc[frame.accepted == True].copy()  # noqa: E712
        if len(selected) != expected or selected.assessment_date.isna().any():
            raise ValueError("Unexpected accepted sample or missing assessment date")
        if not (selected.assessment_date <= selected.sale_date).all():
            raise ValueError("Assessment after sale")
        if (
            age != "unrestricted"
            and not (
                selected.assessment_date
                >= selected.sale_date - pd.DateOffset(years=int(age[0]))
            ).all()
        ):
            raise ValueError("Assessment exceeds selected age limit")
        for field in ("nominal", "historical_finished_area"):
            selected[field] = pd.to_numeric(selected[field], errors="raise")
            if (
                selected[field].isna().any()
                or not np.isfinite(selected[field]).all()
                or (selected[field] <= 0).any()
            ):
                raise ValueError(f"Missing or invalid {field}")
        cohorts[age] = selected
    if (
        not set(cohorts["1y"].observation_id)
        <= set(cohorts["3y"].observation_id)
        <= set(cohorts["5y"].observation_id)
        <= set(cohorts["unrestricted"].observation_id)
    ):
        raise ValueError("Age cohorts are not nested")
    return cohorts


def run(folder: Path, output: Path) -> Path:
    """Generate frozen specification, descriptive outputs, OLS, diagnostics and figures."""
    cohorts = load_cohorts(folder)
    output.mkdir(parents=True, exist_ok=True)
    primary = cohorts["5y"].copy()
    specification = {
        "version": VERSION,
        "alpha": 0.05,
        "two_sided": True,
        "primary": "nominal ~ intercept + historical_finished_area",
        "selection": "latest eligible pre-listing sale before feature checks",
        "maximum_age_years": 5,
        "cohort_input_sha256": file_hash(
            folder / "analysis-both-latest_eligible-5y.csv"
        ),
        "n": len(primary),
    }
    (output / "specification.json").write_text(
        json.dumps(specification, indent=2) + "\n"
    )
    primary["sale_year"] = primary.sale_date.dt.year
    fields = [
        "observation_id",
        "parcel_key",
        "sale_year",
        "historical_finished_area",
        "assessment_age_days",
        "nominal",
        "hpi_price",
        "cpi_price",
        "sensitivity_price",
        "reference_quarter",
    ]
    primary[fields].to_csv(
        output / "research-data.csv", index=False, date_format="%Y-%m-%d"
    )
    variables = [
        "historical_finished_area",
        "nominal",
        "hpi_price",
        "assessment_age_days",
        "sale_year",
    ]
    desc = primary[variables].describe(percentiles=[0.25, 0.5, 0.75]).T
    desc["missing"] = primary[variables].isna().sum()
    desc.to_csv(output / "descriptive-statistics.csv", float_format="%.10g")
    outliers = primary[["observation_id"]].copy()
    fences = {}
    for variable in ("historical_finished_area", "nominal"):
        q1, q3 = primary[variable].quantile([0.25, 0.75])
        lower, upper = q1 - 1.5 * (q3 - q1), q3 + 1.5 * (q3 - q1)
        outliers[variable + "_outlier"] = (primary[variable] < lower) | (
            primary[variable] > upper
        )
        fences[variable] = {
            "lower": float(lower),
            "upper": float(upper),
            "flagged": int(outliers[variable + "_outlier"].sum()),
        }
    outliers.to_csv(output / "outliers.csv", index=False)
    (output / "outlier-fences.json").write_text(json.dumps(fences, indent=2) + "\n")
    y = primary.nominal.astype(float)
    x = primary.historical_finished_area.astype(float)
    model = sm.OLS(y, sm.add_constant(x)).fit()
    robust = model.get_robustcov_results(cov_type="HC3")
    ci = model.conf_int()
    inf = model.get_influence()
    bp = het_breuschpagan(model.resid, model.model.exog)
    reset = linear_reset(model, power=2, use_f=True)
    shapiro = stats.shapiro(model.resid)
    influence = pd.DataFrame(
        {
            "observation_id": primary.observation_id,
            "cooks_distance": inf.cooks_distance[0],
            "leverage": inf.hat_matrix_diag,
            "studentized_residual": inf.resid_studentized_external,
        }
    )
    influence["cook_flag"] = influence.cooks_distance > 4 / len(primary)
    influence["leverage_flag"] = influence.leverage > 4 / len(primary)
    influence["studentized_flag"] = influence.studentized_residual.abs() > 3
    influence.to_csv(output / "influence.csv", index=False, float_format="%.12g")
    result = {
        "n": len(primary),
        "intercept": float(model.params.iloc[0]),
        "slope": float(model.params.iloc[1]),
        "per_100_sqft": float(model.params.iloc[1] * 100),
        "standard_errors": model.bse.tolist(),
        "confidence_intervals": ci.values.tolist(),
        "r_squared": float(model.rsquared),
        "adjusted_r_squared": float(model.rsquared_adj),
        "f_statistic": float(model.fvalue),
        "f_p_value": float(model.f_pvalue),
        "slope_t": float(model.tvalues.iloc[1]),
        "slope_p_two_sided": float(model.pvalues.iloc[1]),
        "pearson_r": float(x.corr(y)),
        "residual_standard_error": float(np.sqrt(model.mse_resid)),
        "hc3_standard_errors": robust.bse.tolist(),
        "hc3_confidence_intervals": robust.conf_int().tolist(),
        "hc3_slope_p_two_sided": float(robust.pvalues[1]),
        "decision": "reject" if model.pvalues.iloc[1] < 0.05 else "fail to reject",
    }
    diagnostics = {
        "breusch_pagan_lm": float(bp[0]),
        "breusch_pagan_p": float(bp[1]),
        "reset_f": float(reset.fvalue),
        "reset_p": float(reset.pvalue),
        "shapiro_w": float(shapiro.statistic),
        "shapiro_p": float(shapiro.pvalue),
        "cooks_threshold": 4 / len(primary),
        "leverage_threshold": 4 / len(primary),
        "cook_flag_count": int(influence.cook_flag.sum()),
        "leverage_flag_count": int(influence.leverage_flag.sum()),
        "studentized_flag_count": int(influence.studentized_flag.sum()),
        "independence": "One parcel each; geographic and temporal dependence remain possible.",
    }
    (output / "regression.json").write_text(json.dumps(result, indent=2) + "\n")
    pd.DataFrame([result]).to_csv(output / "regression.csv", index=False)
    (output / "diagnostics.json").write_text(json.dumps(diagnostics, indent=2) + "\n")
    summary_text = model.summary().as_text()
    summary_text = re.sub(
        r"Date:\s+\S+\s+\S+\s+\S+\s+\S+",
        "Date:              reproducible",
        summary_text,
    )
    summary_text = re.sub(
        r"Time:\s+\S+", "Time:              reproducible", summary_text
    )
    (output / "statsmodels-summary.txt").write_text(summary_text + "\n")
    sensitivity = []
    for age in AGES:
        frame = cohorts[age]
        choices = [("nominal", "nominal")]
        if age == "5y":
            choices += [
                (f"matched nominal for {col}", "nominal")
                for col in ("hpi_price", "cpi_price", "sensitivity_price")
            ]
            choices += [
                (col, col) for col in ("hpi_price", "cpi_price", "sensitivity_price")
            ]
        for label, col in choices:
            matching = (
                label.removeprefix("matched nominal for ")
                if label.startswith("matched nominal for ")
                else col
            )
            sample = frame.dropna(subset=[matching, col, "historical_finished_area"])
            fit = sm.OLS(
                sample[col].astype(float),
                sm.add_constant(sample.historical_finished_area.astype(float)),
            ).fit()
            limits = fit.conf_int().iloc[1]
            sensitivity.append(
                {
                    "age": age,
                    "measure": label,
                    "n": len(sample),
                    "slope": float(fit.params.iloc[1]),
                    "ci_low": float(limits.iloc[0]),
                    "ci_high": float(limits.iloc[1]),
                    "p_two_sided": float(fit.pvalues.iloc[1]),
                    "r_squared": float(fit.rsquared),
                }
            )
    pd.DataFrame(sensitivity).to_csv(
        output / "sensitivity.csv", index=False, float_format="%.12g"
    )
    funnel = [
        {"stage": "frozen eligible pre-listing events", "events": 85, "parcels": 77},
        {"stage": "latest eligible sale per parcel", "events": 77, "parcels": 77},
        {"stage": "usable prior assessment, unrestricted", "events": 61, "parcels": 61},
        {"stage": "assessment no older than five years", "events": 59, "parcels": 59},
        {"stage": "prior area missing or unusable", "events": 16, "parcels": 16},
        {"stage": "usable prior area older than five years", "events": 2, "parcels": 2},
    ]
    pd.DataFrame(funnel).to_csv(output / "sample-funnel.csv", index=False)
    (output / "data-dictionary.md").write_text(
        """# Research dataset dictionary\n\nAll records are pseudonymous; sale dates and prices can still be linkable. Keep the dataset private.\n\n| Field | Meaning |\n|---|---|\n| observation_id | Keyed pseudonym of selected canonical event |\n| parcel_key | Keyed pseudonym; one row per parcel |\n| sale_year | Calendar year of market sale |\n| historical_finished_area | Prior residential finished living area in square feet |\n| assessment_age_days | Calendar days from observation to sale |\n| nominal | Original sale consideration in dollars |\n| hpi_price | FHFA Pittsburgh adjusted dollars, nullable |\n| cpi_price | Northeast CPI adjusted dollars, nullable |\n| sensitivity_price | Middle Atlantic CPI adjusted dollars, nullable |\n| reference_quarter | Common adjustment reference quarter |\n""",
        encoding="utf-8",
    )
    (output / "screenshot-checklist.md").write_text(
        """# WGU Task 2 screenshot checklist\n\n1. Show frozen Phase 3.4 rule/source and Phase 3.5 evidence hashes; hide raw identifiers and credentials.\n2. Show the Phase 3.1B source manifest and sample-funnel.csv, including exclusions and five-year selection.\n3. Show specification.json, descriptive-statistics.csv and selected charts.\n4. Show statsmodels-summary.txt and regression.json, including two-sided p-value and confidence interval.\n5. Show diagnostics.json, residual and Q-Q plots, HC3 results, and sensitivity.csv.\n6. Record command, package versions and output hashes; redact pseudonyms and exact dates in screenshots if unnecessary.\n""",
        encoding="utf-8",
    )
    (output / "methodology-findings.md").write_text(
        f"""# D610 methodology and findings\n\nThe frozen v2 cohort was filtered to documented pre-listing market sales and the latest eligible sale per parcel before assessing area availability. A prior residential area observation at most five calendar years old was specified before estimation. Later proxies were excluded. The primary model is nominal price = intercept + slope × finished living area, with an intercept, alpha 0.05 and a two-sided test. This is an association, not a causal effect.\n\nThe funnel is 85 events / 77 parcels, 77 latest sales, 61 with prior area, and 59 within five years. Sixteen have no usable prior area and two have only older usable area. One parcel contributes at most once.\n\nThe fitted equation is price = {result["intercept"]:.2f} + {result["slope"]:.2f} × square feet. The estimated difference per additional 100 square feet is ${result["per_100_sqft"]:.2f}; conventional 95% CI per square foot is [{ci.iloc[1, 0]:.2f}, {ci.iloc[1, 1]:.2f}], p={result["slope_p_two_sided"]:.4f}, R²={result["r_squared"]:.4f}. At alpha 0.05 we {result["decision"]} the null of zero slope. This is not proof of no relationship.\n\nHC3 slope standard error is {robust.bse[1]:.2f}, 95% CI [{robust.conf_int()[1, 0]:.2f}, {robust.conf_int()[1, 1]:.2f}], p={robust.pvalues[1]:.4f}. RESET p={diagnostics["reset_p"]:.4f} suggests possible functional-form misspecification; Shapiro–Wilk p={diagnostics["shapiro_p"]:.4f} indicates residual non-normality. Breusch–Pagan p={diagnostics["breusch_pagan_p"]:.4f} does not establish constant variance. HC3 addresses heteroscedasticity, not misspecification or dependence. One parcel each limits repeated-parcel dependence, but geographic and temporal dependence remain plausible. Findings are conditional on these diagnostics.\n\nCook's distance flagged {diagnostics["cook_flag_count"]}, leverage flagged {diagnostics["leverage_flag_count"]}, and external studentized residuals flagged {diagnostics["studentized_flag_count"]} observations; flags overlap and no observations were removed. Boxplot 1.5-IQR fences flag potential outliers without automatically excluding them. See influence.csv and outlier-fences.json.\n\nSee sensitivity.csv for age restrictions and adjusted prices; each adjusted comparison includes its own nominal model on identical IDs. FHFA and CPI measure different regional concepts; no missing index price removes an observation from the primary nominal sample. The reviewed October listing contains a completed carryover despite its pre-auction provenance; source classification uncertainty, observational selection, stale assessment values, omitted location/time/condition factors and small sample limit generalization. Historic archive publication timing is not established for every assessment.\n""",
        encoding="utf-8",
    )
    plt.rcParams.update({"figure.dpi": 120, "savefig.dpi": 300, "font.size": 10})
    for field, label in (
        ("historical_finished_area", "Finished living area (square feet)"),
        ("nominal", "Nominal sale price ($)"),
    ):
        fig, ax = plt.subplots(figsize=(7, 4.5))
        ax.hist(primary[field], bins="auto", edgecolor="white", color="#245c87")
        ax.set(
            xlabel=label,
            ylabel="Properties",
            title=f"Distribution of {label.lower()} (n=59)",
        )
        fig.tight_layout()
        fig.savefig(output / f"histogram-{field}.png", metadata={"Software": "D610"})
        plt.close(fig)
        fig, ax = plt.subplots(figsize=(7, 2.8))
        ax.boxplot(primary[field], orientation="horizontal")
        ax.set(xlabel=label, title=f"Potential outliers: {label.lower()}")
        fig.tight_layout()
        fig.savefig(output / f"boxplot-{field}.png", metadata={"Software": "D610"})
        plt.close(fig)
    fig, ax = plt.subplots(figsize=(7, 4.5))
    primary.sale_year.value_counts().sort_index().plot.bar(ax=ax, color="#245c87")
    ax.set(
        xlabel="Sale year",
        ylabel="Properties",
        title="Distribution of sale years (n=59)",
    )
    fig.tight_layout()
    fig.savefig(output / "sale-year.png", metadata={"Software": "D610"})
    plt.close(fig)
    grid = np.linspace(x.min(), x.max(), 200)
    predict = model.get_prediction(sm.add_constant(grid)).summary_frame(alpha=0.05)
    fig, ax = plt.subplots(figsize=(7, 5))
    ax.scatter(x, y, alpha=0.65, s=22)
    ax.plot(grid, predict["mean"], color="#a32929", label="OLS fitted mean")
    ax.fill_between(
        grid,
        predict["mean_ci_lower"].to_numpy(),
        predict["mean_ci_upper"].to_numpy(),
        alpha=0.2,
        color="#a32929",
        label="95% mean confidence band",
    )
    ax.set(
        xlabel="Finished living area (square feet)",
        ylabel="Nominal sale price ($)",
        title="Sale price and living area (n=59)",
    )
    ax.legend()
    fig.tight_layout()
    fig.savefig(output / "regression-scatter.png", metadata={"Software": "D610"})
    plt.close(fig)
    fig, ax = plt.subplots(figsize=(7, 4.5))
    ax.scatter(model.fittedvalues, model.resid, alpha=0.7)
    ax.axhline(0, color="black", linewidth=1)
    ax.set(
        xlabel="Fitted nominal price ($)",
        ylabel="Residual ($)",
        title="OLS residuals versus fitted values",
    )
    fig.tight_layout()
    fig.savefig(output / "residuals.png", metadata={"Software": "D610"})
    plt.close(fig)
    fig = sm.qqplot(model.resid, line="45", fit=True)
    fig.suptitle("Normal Q–Q plot of residuals")
    fig.tight_layout()
    fig.savefig(output / "qq-plot.png", metadata={"Software": "D610"})
    plt.close(fig)
    manifest = {
        "version": VERSION,
        "source_summary_sha256": file_hash(folder / "summary.json"),
        "source_funnel_sha256": file_hash(folder / "funnel.json"),
        "packages": {
            name: version(name)
            for name in ("pandas", "statsmodels", "scipy", "numpy", "matplotlib")
        },
        "outputs": {
            p.name: file_hash(p)
            for p in sorted(output.iterdir())
            if p.is_file() and p.name != "manifest.json"
        },
    }
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return output / "regression.json"
