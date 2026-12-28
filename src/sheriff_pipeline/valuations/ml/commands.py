"""Private model commands. Never route an ML run through publication."""

import argparse
import json
import re

from .archive import ROOT, project, verify
from .comparables import DATA, engineer
from .dataset import PROJECTION, SNAPSHOT, build
from .evaluation import evaluate
from .shadow import score
from .snapshot import capture
from .study import BUDGET, log, tune
from .training import freeze


def main(argv: list[str]) -> int:
    """Select one immutable run and execute only local modeling phases."""
    parser = argparse.ArgumentParser(prog="sheriff-pipeline valuations ml")
    parser.add_argument(
        "phase",
        choices=[
            "audit",
            "snapshot",
            "build-dataset",
            "tune",
            "train",
            "calibrate",
            "evaluate",
            "compare",
            "score",
            "explain",
            "verify",
            "run-all",
        ],
    )
    parser.add_argument("--mode", choices=BUDGET, default="thorough")
    parser.add_argument(
        "--run-id", help="Unique directory below data/avm. Defaults to <mode>-v2"
    )
    parser.add_argument("--device", choices=["cpu", "cuda"], default="cpu")
    parser.add_argument("--scope", choices=["sheriff-sales"], default="sheriff-sales")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Scoring always produces only private local files",
    )
    args = parser.parse_args(argv)
    name = args.run_id or f"{args.mode}-v2"
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,70}", name):
        parser.error("Invalid run identifier")
    run = ROOT / name
    action = args.phase
    log(action, location=str(run))
    if run.resolve().parent != ROOT.resolve():
        parser.error("Expected a private directory directly below data/avm")
    if action == "snapshot":
        capture(ROOT / (args.run_id or SNAPSHOT.name))
        return 0
    if action in ("build-dataset", "run-all"):
        if not PROJECTION.exists():
            project(PROJECTION)
        if not DATA.exists():
            build(DATA)
        if not (DATA / "hashes.json").exists():
            engineer()
    hashes = json.loads((DATA / "hashes.json").read_bytes())
    for file, sha in hashes.items():
        verify(DATA / file, sha)
    if action in ("audit", "build-dataset"):
        from .checks import audit_dataset

        audit_dataset()
        print((DATA / "audit.json").read_text())
        return 0
    if run.exists() and any(run.iterdir()) and not (run / "manifest.json").exists():
        parser.error("This directory is not a model run. Choose another --run-id")
    if (run / "registry.json").exists():
        for name, sha in json.loads((run / "registry.json").read_bytes()).items():
            verify(run / name, sha)
    if (run / "manifest.json").exists() and json.loads(
        (run / "manifest.json").read_bytes()
    )["inputs"] != hashes:
        raise ValueError("Different dataset for this run")
    if action in ("tune", "train", "calibrate", "run-all"):
        tune(run, args.mode, args.device)
        if action == "tune" or args.mode == "smoke":
            return 0
        freeze(run, args.mode, args.device)
    if (
        action in ("evaluate", "compare", "score", "explain", "verify", "run-all")
        and not (run / "frozen.json").exists()
    ):
        parser.error("Train and calibrate this run before reading final outcomes")
    if action in ("evaluate", "run-all"):
        evaluate(run)
    if (
        action in ("compare", "score", "explain", "verify")
        and not (run / "evaluation.json").exists()
    ):
        parser.error("Evaluate the frozen run before reviewing or scoring it")
    if action in ("score", "run-all"):
        score(run)
    if action in ("explain", "verify") and not (run / "coverage.json").exists():
        parser.error("Run offline score first to include shadow coverage")
    if action in ("explain", "run-all"):
        from .card import card
        from .dictionary import dictionary
        from .explain import explain

        dictionary(run)
        explain(run)
        card(run)
    if action in ("verify", "run-all"):
        from .checks import check_reload

        check_reload(run)
    if action == "compare":
        results = json.loads((run / "evaluation.json").read_bytes())["results"]
        print(json.dumps({k: v["paired"] for k, v in results.items()}, indent=2))
    log("complete", location=str(run))
    return 0
