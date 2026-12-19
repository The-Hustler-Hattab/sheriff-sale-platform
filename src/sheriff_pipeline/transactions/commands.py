"""Transaction CLI registration with optional analytics imports."""

import argparse
import logging
from datetime import date
from pathlib import Path

import httpx

from sheriff_pipeline.settings import Settings
from sheriff_pipeline.transactions.source import inputs


class Options(argparse.Namespace):
    """Transaction options assigned by argparse."""

    tx_command: str
    tx_year: int | None
    tx_file: Path | None
    skip_db: bool
    evidence: Path | None
    dry_run: bool
    expected_records: int | None
    batch_size: int
    source_id: int | None
    indexes: Path | None
    listing_evidence: Path | None
    reference_quarter: str | None
    as_of: date | None
    baseline: Path
    inventory: Path
    assessments: Path
    listings: Path
    output: Path
    verified_documents: Path
    research_baseline: Path
    capstone: Path
    original: Path
    previous: Path
    source_manifest: Path
    projection: Path
    key: Path
    valuation_date: date
    split_date: date


def register(parser: argparse.ArgumentParser) -> None:
    """Register the local historical analysis commands."""
    subs = parser.add_subparsers(dest="tx_command", required=True)
    comparison = subs.add_parser(
        "comparative-regression",
        help="Compare retrospective countywide and documented pre-listing sheriff sales",
    )
    for flag in ("evidence", "previous", "capstone", "original", "output"):
        comparison.add_argument(f"--{flag}", type=Path, required=True)
    county_model = subs.add_parser(
        "countywide-regression",
        help="Fit and evaluate the fixed retrospective countywide OLS",
    )
    for flag in (
        "evidence",
        "baseline",
        "inventory",
        "assessments",
        "listings",
        "output",
    ):
        county_model.add_argument(f"--{flag}", type=Path, required=True)
    county = subs.add_parser(
        "countywide-dataset",
        help="Build countywide residential datasets with parcel-disjoint holdouts",
    )
    for flag in (
        "evidence",
        "baseline",
        "inventory",
        "listings",
        "projection",
        "key",
        "output",
    ):
        county.add_argument(f"--{flag}", type=Path, required=True)
    county.add_argument("--valuation-date", type=date.fromisoformat, required=True)
    county.add_argument("--split-date", type=date.fromisoformat, required=True)
    county_projection = subs.add_parser(
        "county-assessments",
        help="Project archived assessment snapshots onto countywide eligible parcels",
    )
    for flag in ("evidence", "baseline", "inventory", "source-manifest", "output"):
        county_projection.add_argument(f"--{flag}", type=Path, required=True)
    expansion = subs.add_parser(
        "research-expansion",
        help="Compare documented and results-supported candidate research cohorts offline",
    )
    for flag in (
        "baseline",
        "inventory",
        "assessments",
        "listings",
        "research-baseline",
        "output",
    ):
        expansion.add_argument(f"--{flag}", type=Path, required=True)
    research = subs.add_parser(
        "research-analysis",
        help="Run the frozen D610 five-year OLS research analysis offline",
    )
    research.add_argument("--evidence", type=Path, required=True)
    research.add_argument("--output", type=Path, required=True)
    capstone = subs.add_parser(
        "capstone-backfill",
        help="Compare dated assessment and listing backfills on frozen Phase 3.5 prices",
    )
    for flag in ("baseline", "inventory", "assessments", "listings"):
        capstone.add_argument(f"--{flag}", type=Path, required=True)
    inventory = subs.add_parser(
        "capstone-inventory",
        help="Export approved sheriff evidence in a read-only snapshot",
    )
    inventory.add_argument("--output", type=Path, required=True)
    projection = subs.add_parser(
        "capstone-project-assessments",
        help="Project archived historical assessment members locally",
    )
    projection.add_argument("--inventory", type=Path, required=True)
    projection.add_argument("--output", type=Path, required=True)
    linking = subs.add_parser(
        "capstone-link-listings",
        help="Project reviewed listing PDFs through existing approved parcel links",
    )
    linking.add_argument("--inventory", type=Path, required=True)
    linking.add_argument("--verified-documents", type=Path, required=True)
    linking.add_argument("--output", type=Path, required=True)
    ingest_parser = subs.add_parser(
        "ingest",
        help="Stage, reconcile and atomically publish a complete transaction source",
    )
    selection = ingest_parser.add_mutually_exclusive_group()
    selection.add_argument("--file", dest="tx_file", type=Path)
    selection.add_argument("--year", dest="tx_year", type=int)
    selection.add_argument(
        "--source-id", type=int, help="Retry a previously registered immutable source"
    )
    ingest_parser.add_argument("--dry-run", action="store_true")
    ingest_parser.add_argument(
        "--expected-records",
        type=int,
        help="Independent completeness count; required for local publication",
    )
    ingest_parser.add_argument("--batch-size", type=int, default=5000)
    for operation in ("status", "validate", "ingestion-report"):
        subs.add_parser(operation)
    market = subs.add_parser(
        "market-preview",
        help="Audit a read-only snapshot and propose market eligibility without publishing changes",
    )
    market.add_argument(
        "--evidence",
        type=Path,
        help="Replay a completed market report directory offline after verifying its evidence hashes",
    )
    prices = subs.add_parser(
        "adjust-prices",
        help="Adjust frozen eligible parcel prices with official FHFA and CPI snapshots",
    )
    prices.add_argument(
        "--evidence",
        type=Path,
        required=True,
        help="Completed Phase 3.4 market-validation report directory",
    )
    prices.add_argument(
        "--indexes",
        type=Path,
        help="Archived official index bundle; omitted downloads a new provider snapshot",
    )
    prices.add_argument(
        "--listing-evidence",
        type=Path,
        help="Archived listing-date supplement for offline D610 analysis",
    )
    prices.add_argument(
        "--skip-db",
        action="store_true",
        help="Do not fetch a listing supplement; D610 requires --listing-evidence",
    )
    prices.add_argument(
        "--reference-quarter",
        help="Explicit YYYYQn; default latest complete FHFA/Northeast CPI common quarter",
    )
    prices.add_argument(
        "--as-of",
        type=date.fromisoformat,
        help="Historical cutoff YYYY-MM-DD; unverified vintage availability withholds adjustments",
    )
    for name, help_text in {
        "discover": "Refresh the official sales catalog",
        "download": "Archive an official CSV",
        "inspect": "Inspect fields and missingness",
        "profile": "Profile transaction years and codes",
        "analyze-validity": "Measure exclusions and deed bundles",
        "match-preview": "Preview approved links in a read-only snapshot",
        "report": "Locate the latest complete combined report",
        "analyze": "Run the full historical transaction analysis",
    }.items():
        sub = subs.add_parser(name, help=help_text)
        if name not in ("report", "discover"):
            sub.add_argument(
                "--year",
                dest="tx_year",
                type=int,
                help="Select the official annual release",
            )
        if name not in ("report", "discover", "download"):
            sub.add_argument(
                "--file",
                dest="tx_file",
                type=Path,
                help="Analyze this local CSV offline",
            )
            group = sub.add_mutually_exclusive_group()
            group.add_argument(
                "--skip-db", action="store_true", help="Omit PostgreSQL comparisons"
            )
            group.add_argument(
                "--evidence", type=Path, help="Replay a frozen local snapshot directory"
            )


def execute(settings: Settings, root: Path, args: Options) -> Path:
    """Report actionable public-source failures without leaking local connection details."""
    try:
        return _execute(settings, root, args)
    except httpx.HTTPError as exc:
        raise ValueError(
            "WPRDC could not complete the request. Retry the download or use --file with an archived sales CSV."
        ) from exc


def _execute(settings: Settings, root: Path, args: Options) -> Path:
    """Execute one transaction operation and return its output location."""
    cmd = args.tx_command
    if cmd == "comparative-regression":
        from sheriff_pipeline.transactions.comparative import run as comparative_run

        if args.evidence is None:
            raise ValueError("Frozen countywide evidence is required")
        return comparative_run(
            args.evidence, args.previous, args.capstone, args.original, args.output
        )
    if cmd == "countywide-regression":
        from sheriff_pipeline.transactions.county_regression import (
            run as county_regression_run,
        )

        if args.evidence is None:
            raise ValueError("Frozen countywide evidence is required")
        return county_regression_run(
            args.evidence,
            args.baseline,
            args.inventory,
            args.assessments,
            args.listings,
            args.output,
        )
    if cmd == "countywide-dataset":
        from sheriff_pipeline.transactions.countywide import build

        if args.evidence is None:
            raise ValueError("Frozen market evidence is required")
        return build(
            args.evidence,
            args.baseline,
            args.inventory,
            args.listings,
            args.projection,
            args.key,
            args.output,
            args.valuation_date,
            args.split_date,
        )
    if cmd == "county-assessments":
        from sheriff_pipeline.transactions.county_projection import project

        if args.evidence is None:
            raise ValueError("Frozen market evidence is required")
        return project(
            args.evidence,
            args.baseline,
            args.inventory,
            args.source_manifest,
            args.output,
        )
    if cmd == "research-expansion":
        from sheriff_pipeline.transactions.expansion import analyze as expansion_analyze

        return expansion_analyze(
            args.baseline,
            args.inventory,
            args.assessments,
            args.listings,
            args.research_baseline,
            args.output,
        )
    if cmd == "research-analysis":
        from sheriff_pipeline.transactions.research import run

        if args.evidence is None:
            raise ValueError("Frozen research evidence is required.")
        return run(args.evidence, args.output)
    if cmd == "capstone-link-listings":
        from pydantic import TypeAdapter

        from sheriff_pipeline.transactions.capstone_listings import (
            VerifiedListing,
            link_listings,
        )

        documents = TypeAdapter(list[VerifiedListing]).validate_json(
            args.verified_documents.read_bytes()
        )
        return link_listings(args.inventory, documents, args.output)
    if cmd == "capstone-backfill":
        from sheriff_pipeline.transactions.capstone import analyze as capstone_analyze

        return capstone_analyze(
            args.baseline, args.inventory, args.assessments, args.listings, root
        )
    if cmd == "capstone-project-assessments":
        from sheriff_pipeline.transactions.capstone_sources import project_assessments

        return project_assessments(root, args.inventory, args.output)
    if cmd == "capstone-inventory":
        from sheriff_pipeline.postgres import create_database_engine
        from sheriff_pipeline.transactions.capstone_sources import inventory_snapshot

        engine = create_database_engine(
            settings.database_url(), settings.database_schema()
        )
        try:
            return inventory_snapshot(engine, args.output)
        finally:
            engine.dispose()
    if cmd == "adjust-prices":
        return _adjust_prices(settings, root, args)
    if cmd == "market-preview":
        from sheriff_pipeline.postgres import create_database_engine
        from sheriff_pipeline.transactions.market_report import audit, replay

        if args.evidence:
            return replay(args.evidence, root)

        engine = create_database_engine(
            settings.database_url(), settings.database_schema()
        )
        try:
            return audit(engine, root)
        finally:
            engine.dispose()
    if cmd in ("ingest", "status", "validate", "ingestion-report"):
        return _production(settings, root, args)
    if cmd == "report":
        folder = root / "reports/transactions"
        pointer = folder / "latest"
        if not pointer.exists():
            runs = sorted(folder.glob("*/summary.json"))
            if runs:
                return runs[-1]
            raise ValueError(
                "No complete transaction report. Run transactions analyze first."
            )
        return folder / pointer.read_text().strip() / "summary.json"
    if cmd in ("discover", "download"):
        return inputs(
            settings,
            root,
            getattr(args, "tx_year", None),
            refresh=True,
            catalog_only=cmd == "discover",
        )
    from sheriff_pipeline.transactions.workflow import analyze

    if args.tx_file and args.tx_year:
        raise ValueError("Select either an offline CSV or an official annual release.")
    path = args.tx_file or inputs(settings, root, args.tx_year, refresh=False)
    scope = "offline" if args.tx_file else str(args.tx_year or "combined")
    annual = []
    if scope == "combined" and cmd == "analyze":
        from sheriff_pipeline.assessments.source import Catalog

        catalog = Catalog.model_validate_json(
            (root / "raw/transactions/catalog.json").read_bytes()
        )
        years = sorted({r.year for r in catalog.resources if r.year})
        if len(years) > 1:
            annual = [
                inputs(settings, root, y, refresh=False)
                for y in sorted({years[0], years[-2]})
            ]
    folder = analyze(
        settings,
        root,
        path,
        skip_db=args.skip_db or cmd not in ("match-preview", "analyze"),
        evidence=args.evidence,
        annual=annual,
        scope=scope,
        comprehensive=cmd == "analyze",
    )
    return folder / {
        "inspect": "fields.csv",
        "profile": "years.csv",
        "analyze-validity": "codes.csv",
    }.get(cmd, "summary.json")


def _adjust_prices(settings: Settings, root: Path, args: Options) -> Path:
    """Fetch only public indexes and an optional read-only listing-date supplement."""
    from sheriff_pipeline.postgres import create_database_engine
    from sheriff_pipeline.transactions.price_evidence import (
        listing_snapshot,
        verify_market,
    )
    from sheriff_pipeline.transactions.price_indexes import download_indexes
    from sheriff_pipeline.transactions.price_workflow import run_adjustment

    if args.evidence is None:
        raise ValueError("Select a frozen market-validation report with --evidence.")
    verify_market(args.evidence)
    try:
        indexes = args.indexes or download_indexes(root)
    except httpx.HTTPError as exc:
        raise ValueError(
            "Official FHFA/BLS index download failed; use --indexes with a verified archive or retry."
        ) from exc
    listings = args.listing_evidence
    if listings is None and not args.skip_db:
        engine = create_database_engine(
            settings.database_url(), settings.database_schema()
        )
        try:
            listings = listing_snapshot(engine, root, args.evidence)
        finally:
            engine.dispose()
    return run_adjustment(
        root, args.evidence, indexes, listings, args.reference_quarter, args.as_of
    )


def _production(settings: Settings, root: Path, args: Options) -> Path:
    """Dispatch production services without importing dashboard or DuckDB dependencies."""
    from sqlalchemy import text
    from sqlalchemy.exc import SQLAlchemyError

    from sheriff_pipeline.postgres import (
        DatabaseError,
        application_relation,
        create_database_engine,
        database_error,
    )
    from sheriff_pipeline.transactions.ingestion import ingest
    from sheriff_pipeline.transactions.operations import save_report, status

    progress = logging.getLogger("sheriff_pipeline.transactions.ingestion")
    if not progress.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        progress.addHandler(handler)
    progress.setLevel(logging.INFO)
    progress.propagate = False

    if args.tx_command == "ingestion-report":
        reports = sorted(
            (root / "reports/transactions/ingestion").glob("*-ingest.json")
        )
        if not reports:
            raise ValueError(
                "No ingestion report exists. Run transactions ingest --dry-run first."
            )
        return reports[-1]
    engine = create_database_engine(settings.database_url(), settings.database_schema())
    try:
        if args.tx_command == "ingest":
            path = args.tx_file
            expected = args.expected_records
            if args.source_id is not None:
                with engine.connect() as c:
                    c.execute(text("SET TRANSACTION READ ONLY"))
                    source = c.execute(
                        text(
                            f"SELECT storage_path,content_hash,processed_rows FROM {application_relation(c, 'transaction_sources')} WHERE id=:id"
                        ),
                        {"id": args.source_id},
                    ).first()
                    if source is None:
                        raise ValueError("Unknown transaction source ID.")
                    path = Path(source[0])
                    from sheriff_pipeline.assessments.csv_layout import file_hash

                    if file_hash(path) != source[1]:
                        raise ValueError("Registered transaction source hash mismatch.")
                    expected = expected or int(source[2]) or None
            path = path or inputs(settings, root, args.tx_year, refresh=False)
            report = ingest(
                engine,
                root,
                path,
                dry_run=args.dry_run,
                expected=expected,
                batch_size=args.batch_size,
            )
        else:
            report = status(engine, validate=args.tx_command == "validate")
        result = save_report(root, args.tx_command, report)
        failures = report.get("integrity_failures")
        if isinstance(failures, dict) and any(failures.values()):
            raise ValueError(f"Transaction integrity validation failed; see {result}")
        return result
    except (SQLAlchemyError, DatabaseError, OSError, ValueError) as exc:
        if args.tx_command == "ingest":
            save_report(
                root,
                "failed-ingest",
                {
                    "status": "FAILED",
                    "error_type": type(exc).__name__,
                    "dry_run": args.dry_run,
                    "diagnostic": "Operation failed; inspect stage logs and registered source status. No partial business publication is committed.",
                },
            )
        if isinstance(exc, SQLAlchemyError):
            raise database_error("Transaction operation failed", exc) from None
        raise
    finally:
        engine.dispose()
