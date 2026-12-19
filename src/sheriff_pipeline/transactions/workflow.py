"""Versioned local reports from archived transactions and optional frozen evidence."""

import json
import shutil
import sys
import tempfile
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import duckdb
from sqlalchemy.exc import SQLAlchemyError

from sheriff_pipeline.assessments.analysis import _limits, identifier, measured, rows
from sheriff_pipeline.assessments.csv_layout import file_hash
from sheriff_pipeline.assessments.source import Resource, atomic_text, newest
from sheriff_pipeline.postgres import DatabaseError
from sheriff_pipeline.settings import ConfigurationError, Settings
from sheriff_pipeline.transactions.analysis import export, import_csv, prepare, profile
from sheriff_pipeline.transactions.history import historical_trial
from sheriff_pipeline.transactions.linkage import link
from sheriff_pipeline.transactions.snapshot import snapshot


def analyze(
    settings: Settings,
    root: Path,
    path: Path,
    *,
    skip_db: bool,
    evidence: Path | None,
    annual: list[Path],
    scope: str,
    comprehensive: bool = True,
) -> Path:
    """Publish only completed runs, preserving the last fully linked report."""
    run = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid4().hex[:8]
    derived = root / "derived/transactions" / run
    reports = root / "reports/transactions"
    derived.mkdir(parents=True)
    reports.mkdir(parents=True, exist_ok=True)
    summary: dict[str, object] = {
        "version": 1,
        "rules": "transaction-preview-v1",
        "scope": scope,
        "at": datetime.now(UTC).isoformat(),
        "sha256": file_hash(path),
        "source_bytes": path.stat().st_size,
    }
    with tempfile.TemporaryDirectory(dir=reports) as temp:
        folder = Path(temp) / "completed"
        folder.mkdir()
        with (
            measured(derived / "spill") as metrics,
            duckdb.connect(str(derived / "transactions.duckdb")) as c,
        ):
            _limits(
                c,
                settings.assessment_memory_mb,
                settings.assessment_threads,
                derived / "spill",
            )
            print(
                "Reading and reconciling transaction records",
                file=sys.stderr,
                flush=True,
            )
            columns = import_csv(c, path, "raw")
            summary["headers"] = columns
            prepare(c, columns)
            summary.update(profile(c, columns, folder))
            for index, other in enumerate(annual):
                name = f"annual_{index}"
                cols = import_csv(c, other, name)
                if set(cols) != set(columns):
                    raise ValueError(
                        "Annual and combined releases have different schemas."
                    )

                shared = ",".join(identifier(col) for col in columns if col != "_id")
                overlap = rows(
                    c,
                    f"""SELECT count(*) annual_rows,count(*)-(select count(*) from (select {shared} from {name} except all select {shared} from raw)) identical_business_rows,min(SALEDATE) earliest,max(SALEDATE) latest FROM {name}""",
                )[0]
                contrast = "PARID,SALEDATE,RECORDDATE,try_cast(PRICE AS decimal(18,2)),DEEDBOOK,DEEDPAGE,SALECODE,SALEDESC,INSTRTYP"
                overlap.update(
                    rows(
                        c,
                        f"""SELECT count(*)-(select count(*) from (select {contrast} from {name} except all select {contrast} from raw)) matched_transfer_rows FROM {name}""",
                    )[0]
                )
                export(
                    c,
                    folder,
                    name + "-codes",
                    f"""WITH codes AS (SELECT DISTINCT PARID,SALEDATE,DEEDBOOK,DEEDPAGE,SALECODE,SALEDESC FROM raw) SELECT a.SALECODE annual_code,b.SALECODE combined_code,count(*) candidate_pairs FROM {name} a JOIN codes b USING(PARID,SALEDATE,DEEDBOOK,DEEDPAGE) WHERE a.SALECODE IS DISTINCT FROM b.SALECODE OR a.SALEDESC IS DISTINCT FROM b.SALEDESC GROUP BY ALL""",
                )
                summary[name] = {**overlap, "sha256": file_hash(other)}
            if evidence is None and not skip_db:
                print(
                    "Reading a repeatable, read-only database snapshot",
                    file=sys.stderr,
                    flush=True,
                )
                destination = derived / "evidence"
                destination.mkdir()
                try:
                    snapshot(settings, destination)
                    evidence = destination
                except (SQLAlchemyError, DatabaseError, ConfigurationError) as exc:
                    summary["database_status"] = (
                        f"Unavailable ({type(exc).__name__}). Check configured database connectivity and schema."
                    )
            if evidence is not None:
                summary["snapshot"] = json.loads(
                    (evidence / "snapshot.json").read_bytes()
                )
                summary["evidence_hashes"] = {
                    p.name: file_hash(p) for p in evidence.glob("*.csv")
                }
                if (evidence / "cohort_totals.csv").exists():
                    shutil.copyfile(
                        evidence / "cohort_totals.csv", folder / "cohort-totals.csv"
                    )
                summary.update(link(c, evidence, folder))
                if scope == "combined":
                    history = root / "raw/assessments/historical/2017"
                    pointer_2017 = (
                        history / "2514a4e4-5842-4dca-aff6-099bcd68482c.latest"
                    )
                    if pointer_2017.exists():
                        old_resource = Resource(
                            id="2514a4e4-5842-4dca-aff6-099bcd68482c",
                            name="SEP-2017 Property Assessment Parcel Data",
                            url="",
                        )
                        historical = newest(root, old_resource)
                        if historical:
                            old_path, old_manifest = historical
                            trial = historical_trial(c, old_path)
                            if trial["sha256"] != old_manifest.sha256:
                                raise ValueError(
                                    "Historical assessment archive failed its checksum."
                                )
                            summary["historical_trial"] = trial
                summary["database_status"] = "compared"
            else:
                summary.setdefault("database_status", "skipped")
            summary["warehouse"] = str((derived / "transactions.duckdb").resolve())
        summary["measurements"] = {
            **asdict(metrics),
            "warehouse_bytes": (derived / "transactions.duckdb").stat().st_size,
        }
        atomic_text(folder / "summary.json", json.dumps(summary, default=str, indent=2))
        destination = reports / run
        folder.rename(destination)
        pointer = (
            "latest"
            if scope == "combined" and evidence is not None and comprehensive
            else "latest-" + scope + ("-county" if evidence is None else "")
        )
        atomic_text(reports / pointer, run)
        return destination
