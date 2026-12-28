"""Write the private run registry and review file with paired denominators."""

import json
from datetime import UTC, datetime
from pathlib import Path

from sheriff_pipeline.valuations.estimator import digest

from .provider import load_bundle
from .study import commit


def card(run: Path) -> None:
    """Summarize locked comparisons without conflating adjusted and nominal dollars."""
    if (run / "registry.json").exists():
        return
    bundle = load_bundle(run)
    f = json.loads((run / "frozen.json").read_bytes())
    e = json.loads((run / "evaluation.json").read_bytes())
    c = json.loads((run / "coverage.json").read_bytes())
    w = json.loads((run / "winner.json").read_bytes())
    trained = datetime.fromtimestamp((run / "point.ubj").stat().st_mtime, UTC)
    lines = [
        f"# {bundle.version}",
        "",
        "Research only. Allegheny County ordinary residential market transactions, nominal USD. Do not use for auction bidding or an individual appraisal. No promotion.",
        "",
        f"Fit on {f['training_count']:,} development observations through June 2025. Independent calibration has {f['calibration_count']:,} parcels. The selected method is {f['method']}.",
        "",
        f"Trial {w['trial']} had mean validation MAE of ${w['mae']:,.0f}. The model exponentiates native log predictions and multiplies by {w['smear']:.6f}.",
        "",
        f"Local artifact timestamp {trained.isoformat()}. Tree SHA-256 `{f['files']['point.ubj']}`. The full version includes the bundle hash prefix to isolate separate calibrations.",
        "",
        "## Held-out error and coverage",
        "",
        "| Population | Sales | XGBoost MAE | CatBoost MAE | R² | Bias | MdAPE | Within 20% | 80% coverage | Width |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    pairs = [
        "| Population | Matched sales | OLS MAE | XGBoost MAE | Reduction | 95% parcel bootstrap |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for name, results in e["results"].items():
        a = results["models"]["xgboost"]
        b = results["models"]["catboost"]
        span = results["intervals"][f["method"] + "80"]
        lines.append(
            f"| {name} | {a['n']} | ${a['mae']:,.0f} | ${b['mae']:,.0f} | {a['r2']:.3f} | ${a['bias']:+,.0f} | {a['mdape']:.1%} | {a['within_20']:.1%} | {span['coverage']:.1%} | ${span['median_width']:,.0f} |"
        )
        obs = results["paired"]["ols"]
        x = results["paired"]["xgboost"]
        lower, upper = results["ols_ci"]["improvement"]
        pairs.append(
            f"| {name} | {obs['n']} | ${obs['mae']:,.0f} | ${x['mae']:,.0f} | ${obs['mae'] - x['mae']:,.0f} | ${lower:,.0f} to ${upper:,.0f} |"
        )
    lines.extend(
        [
            "",
            "## Paired reduction relative to frozen OLS",
            "",
            "For comparison only, reverse the archived 2026Q3 FHFA factor at the transaction quarter. Missing quarters stay in the full evaluation. The prior OLS training and holdout design differed. Earlier sheriff sales measure retrospective transport, since the model learned from later county observations. The future_external subset is the 2026 sheriff comparison. Treat external evidence as previously inspected.",
            "",
            *pairs,
            "",
            "## Support and coverage",
            "",
            f"Shadow property counts {c['properties']}. Evidence {c['evidence']}. See occurrences.csv for bundles and unverified identities.",
            "The ranges describe retrospective errors under shift. Publication dates of historical assessments were unverified. No guaranteed coverage. December shadow uses updated eligible recorded transactions only after testing, while the county test uses July 2025 fixed context. December nominal and Q3 real dollars cannot support a paired current OLS difference.",
            "",
            "## Inputs",
            "",
            ", ".join(f["features"]),
            "",
            "All category mappings, tree parameters and residual corrections are in frozen.json. The assessed-value and prior-sale experiments remain excluded due to timing risk. Public statistics, personal characteristics, debt, liens, bid amounts and auction outcomes are excluded.",
            "",
            "## Reproduction and rollback",
            "",
            "Run from the repository root with the frozen private files and uv.lock. Replace replay01 with a fresh directory name.",
            "",
            "~~~powershell",
            f"uv run --group ml sheriff-pipeline valuations ml run-all --mode {json.loads((run / 'manifest.json').read_bytes())['mode']} --run-id replay01",
            "~~~",
            "",
            "Keep this version offline. Compare later ordinary market recordings to earlier locked shadow dates, deduplicate parcels and review subgroup bias before any deployment. A future approved release should precompute batches, validate source and model hashes and atomically switch a reader pointer. Rollback restores the previous immutable run. No training libraries in API workers.",
        ]
    )
    if not (run / "model-card.md").exists():
        with (run / "model-card.md").open("x", encoding="utf8") as out:
            out.write("\n".join(lines) + "\n")
    commit(
        run / "registry.json",
        {
            p.relative_to(run).as_posix(): digest(p)
            for p in sorted(run.rglob("*"))
            if p.is_file()
        },
    )
