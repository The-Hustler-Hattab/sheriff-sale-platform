"""Local diagnostics from the locked candidate and final populations."""

import csv
import json
from pathlib import Path

import numpy as np
from matplotlib.figure import Figure

from .comparables import DATA
from .engine import GROUPS, SEED, Table
from .provider import infer, load_bundle
from .study import commit, log


def canvas(title: str) -> Figure:
    """Create a consistent research figure."""
    f = Figure(figsize=(10, 5.8), layout="constrained")
    f.suptitle(title, fontsize=15, color="#13354C", weight="bold")
    return f


def save(fig: Figure, path: Path) -> None:
    """Save local high-resolution output with readable axes."""
    for axis in fig.axes:
        axis.spines[["right", "top"]].set_visible(False)
        axis.grid(True, alpha=0.15)
    fig.savefig(path, dpi=170)


def shap_plots(run: Path, plots: Path) -> None:
    """Native TreeSHAP contributions are additive on log nominal price."""
    b = load_bundle(run)
    t = Table.read(DATA / "features.parquet")
    rows = np.flatnonzero(t.is_group("test"))
    rng = np.random.default_rng(SEED)
    mask = np.zeros(len(t["era"]), dtype=bool)
    mask[rng.choice(rows, min(1500, len(rows)), replace=False)] = True
    data = infer(run, t, mask, explain=True, all_intervals=False)
    values = data.shap[:, :-1]
    importance = np.mean(abs(values), axis=0)
    ranked = np.argsort(importance)
    with (plots / "importance.csv").open("w", newline="") as stream:
        w = csv.writer(stream)
        w.writerow(["feature", "mean_absolute_log_contribution"])
        for i in ranked[::-1]:
            w.writerow([b.features[i], importance[i]])
    f = canvas("What moves the model’s estimate?")
    ax = f.subplots()
    for j, i in enumerate(ranked[-15:]):
        ax.scatter(
            values[:, i],
            j + rng.normal(0, 0.1, len(values)),
            s=4,
            alpha=0.3,
            color="#167A82",
        )
    ax.set_yticks(range(15), [b.features[i] for i in ranked[-15:]])
    ax.axvline(0, color="#264055", lw=0.8)
    ax.set_xlabel(
        f"Tree SHAP contribution to log nominal price   •   {len(values):,} county observations"
    )
    save(f, plots / "shap.png")
    f = canvas("Model dependence on physical and location inputs")
    for ax, k, unit in zip(
        f.subplots(2, 2).flat,
        ["area", "comp_ppsf", "built", "downtown"],
        [
            "Living area (sq ft)",
            "Comparable median ($/sq ft)",
            "Year built",
            "Distance to downtown (miles)",
        ],
        strict=True,
    ):
        i = b.features.index(k)
        ax.scatter(data.matrix[:, i], values[:, i], s=6, alpha=0.3, color="#195A76")
        ax.set(xlabel=unit, ylabel="Log contribution")
    save(f, plots / "dependence.png")


def errors(run: Path, plots: Path) -> None:
    """Plot all county errors including extreme observations."""
    with np.load(run / "held.npz", allow_pickle=False) as a:
        county = a["county"]
        y = a["actual"][county] / 1000
        p = a["point"][county] / 1000
        f = canvas("County test   •   nominal dollars in thousands")
        ax, dx = f.subplots(1, 2)
        ax.scatter(y, p, s=6, alpha=0.25, color="#176979")
        ax.plot([0, max(y)], [0, max(y)], "--", color="#A55228")
        ax.set(xlabel="Observed", ylabel="Estimated")
        dx.scatter(p, p - y, s=6, alpha=0.25, color="#176979")
        dx.axhline(0, color="#A55228")
        dx.set(xlabel="Estimated", ylabel="Estimate less observed")
        save(f, plots / "actual-residual.png")
        f = canvas("Error distribution and geography   •   county test")
        ax, dx = f.subplots(1, 2)
        ax.hist(p - y, bins=100, color="#167A82")
        ax.set(xlabel="Signed error ($000)", ylabel="Sales", yscale="log")
        geo = dx.hexbin(
            a["longitude"][county],
            a["latitude"][county],
            C=abs(p - y),
            gridsize=22,
            mincnt=5,
            cmap="viridis",
        )
        f.colorbar(geo, ax=dx, label="MAE ($000), ≥5 sales")
        dx.set(xlabel="Longitude", ylabel="Latitude")
        save(f, plots / "geography.png")


def explain(run: Path) -> None:
    """Read only frozen predictions and never retune the candidate."""
    plots = run / "plots"
    plots.mkdir(exist_ok=True)
    if (plots / "completed.json").exists():
        return
    scores = json.loads((run / "evaluation.json").read_bytes())["results"]
    validation = json.loads((run / "validation.json").read_bytes())
    shap_plots(run, plots)
    errors(run, plots)
    f = canvas("Out-of-time MAE   •   nominal dollars")
    for ax, title, source in zip(
        f.subplots(1, 2),
        ["County test, FHFA-matched", "Development ablation"],
        [scores["county"]["paired"], {k: validation["scores"][k] for k in GROUPS}],
        strict=True,
    ):
        bars = ax.barh(
            list(source), [v["mae"] for v in source.values()], color="#19657C"
        )
        ax.bar_label(bars, fmt="{:,.0f}", padding=3, fontsize=9)
        ax.set_xlim(0, max(v["mae"] for v in source.values()) * 1.24)
        ax.set_title(title)
    save(f, plots / "comparison.png")
    f = canvas("How often did the interval include the sale price?")
    ax = f.subplots()
    keys = list(scores["county"]["intervals"])
    for j, (name, label) in enumerate(
        [
            ("county", "County"),
            ("external", "Sheriff, all years"),
            ("future_external", "Sheriff, 2026"),
            ("spatial", "Western block"),
        ]
    ):
        info = scores[name]["intervals"]
        ax.bar(
            np.arange(6) + j * 0.2,
            [v["coverage"] for v in info.values()],
            width=0.18,
            label=label,
        )
    ax.set_xticks(np.arange(6) + 0.3, keys)
    ax.hlines([0.8, 0.9], [-0.1, 2.9], [2.7, 5.7], color="black", linestyle="--")
    ax.set_ylim(0, 1)
    ax.legend(ncols=4, loc="lower center")
    save(f, plots / "coverage.png")
    trial = json.loads((run / "winner.json").read_bytes())["trial"]
    folds = json.loads((run / f"trial-{trial:03}.json").read_bytes())["folds"]
    f = canvas("Winning trial   •   stopping curves by origin")
    ax = f.subplots()
    for fold in folds:
        for part in ("fit", "stop"):
            ax.plot(fold["curve"][part]["mae"], label=f"Fold {fold['fold']} {part}")
    ax.legend()
    ax.set(xlabel="Boosting round", ylabel="Mean absolute log error")
    save(f, plots / "learning.png")
    commit(
        plots / "completed.json", dict(seed=SEED, trial=trial, scale="log nominal USD")
    )
    log("explain", location=str(plots))
