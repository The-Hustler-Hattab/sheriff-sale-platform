"""Command-line entry point for the Allegheny County sale pipeline."""

import argparse
import json
import os
import sys
from dataclasses import asdict, replace
from datetime import datetime
from pathlib import Path
from uuid import UUID
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError

from sheriff_pipeline.assessments.commands import Options as AssessmentOptions
from sheriff_pipeline.assessments.commands import execute as execute_assessments
from sheriff_pipeline.assessments.commands import register as register_assessments
from sheriff_pipeline.database import Database
from sheriff_pipeline.db_cli import run_database_command
from sheriff_pipeline.discovery import BrowserMode, discover
from sheriff_pipeline.domain import DocumentType, RunReport
from sheriff_pipeline.parsing import parse_pdf
from sheriff_pipeline.pipeline import Config, Pipeline, RunMetrics
from sheriff_pipeline.postgres import (
    DatabaseError,
    checked_connection,
    create_database_engine,
    database_error,
    exclusive_run,
    require_schema,
)
from sheriff_pipeline.profile import publish_profile
from sheriff_pipeline.reports import publish_report
from sheriff_pipeline.settings import ArchiveBackend, Settings, load_settings
from sheriff_pipeline.transactions import commands as transactions


class Arguments(AssessmentOptions, transactions.Options):
    """Typed values assigned by the CLI argument parser."""

    data_dir: Path | None
    browser: BrowserMode | None
    archive: bool | None
    ocr: bool | None
    command: str
    execution_id: UUID
    digest: str
    size: int
    key: Path
    from_blob: bool
    imports: Path | None
    sync_command: str
    auction_day: bool
    year: int
    file: Path
    type: DocumentType
    document_id: int
    db_command: str
    source: Path | None
    from_schema: str | None
    dry_run: bool


def _argument_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="sheriff-pipeline", description=__doc__)
    parser.add_argument("--data-dir", type=Path)
    parser.add_argument("--browser", type=BrowserMode, choices=list(BrowserMode))
    parser.add_argument(
        "--archive", action=argparse.BooleanOptionalAction, default=None
    )
    parser.add_argument("--ocr", action=argparse.BooleanOptionalAction, default=None)
    commands = parser.add_subparsers(dest="command", required=True)
    sync = commands.add_parser(
        "sync", help="Synchronize and publish current official documents"
    )
    sync_commands = sync.add_subparsers(dest="sync_command", required=True)
    sync_commands.add_parser(
        "audit-archives",
        help="Verify the selected PDF archive against PostgreSQL sizes and hashes",
    )
    sync_commands.add_parser("archive-inventory")
    sync_commands.add_parser("credential-health")
    read = sync_commands.add_parser("check-object")
    read.add_argument("key", type=Path)
    read.add_argument("digest")
    read.add_argument("size", type=int)
    retry = sync_commands.add_parser("retry-report")
    retry.add_argument("execution_id", type=UUID)
    migrate = sync_commands.add_parser("migrate-archives")
    migrate.add_argument("--from-dir", type=Path, required=True, dest="imports")
    modes = migrate.add_mutually_exclusive_group(required=True)
    modes.add_argument("--dry-run", action="store_true")
    modes.add_argument("--apply", action="store_true")
    restore = sync_commands.add_parser(
        "restore-archives",
        help="Restore verified, database-tracked originals into the selected archive",
    )
    sources = restore.add_mutually_exclusive_group(required=True)
    sources.add_argument("--from-dir", type=Path, dest="imports")
    sources.add_argument(
        "--from-blob",
        action="store_true",
        help="Restore the local PVC archive from Azure",
    )
    sales = sync_commands.add_parser("sheriff-sales")
    sales.add_argument("--dry-run", action="store_true")
    sales.add_argument("--auction-day", action="store_true")
    commands.add_parser("discover", help="List official source links")
    commands.add_parser("download", help="Preserve source PDFs for later processing")
    ingest = commands.add_parser(
        "ingest", help="Refresh sources, process documents and emit a quality report"
    )
    ingest.add_argument(
        "--auction-day",
        action="store_true",
        help="Run only on dates in SHERIFF_AUCTION_DATES",
    )
    backfill = commands.add_parser(
        "backfill", help="Process historical auction documents"
    )
    backfill.add_argument(
        "--year", type=int, required=True, choices=range(1900, 2200), metavar="YYYY"
    )
    parse = commands.add_parser(
        "parse", help="Inspect a local PDF and print its records and findings"
    )
    parse.add_argument("--file", required=True, type=Path)
    parse.add_argument(
        "--type",
        type=DocumentType,
        choices=list(DocumentType),
        default=DocumentType.UNKNOWN,
    )
    reprocess = commands.add_parser(
        "reprocess", help="Retry a source using its preserved original"
    )
    reprocess.add_argument("--document-id", type=int, required=True)
    commands.add_parser("validate", help="Audit published originals and quarantine")
    commands.add_parser(
        "profile", help="Report quality metrics for historical and published snapshots"
    )
    transactions.register(
        commands.add_parser(
            "transactions", help="Analyze historical market transfers locally"
        )
    )
    register_assessments(
        commands.add_parser(
            "assessments", help="Research and profile county assessments"
        )
    )
    db = commands.add_parser("db", help="Manage the configured PostgreSQL schema")
    db.set_defaults(source=None, dry_run=False, from_schema=None)
    db_commands = db.add_subparsers(dest="db_command", required=True)
    db_commands.add_parser(
        "check", help="Check PostgreSQL connectivity, schema and permissions"
    )
    db_commands.add_parser("upgrade", help="Apply Alembic migrations")
    db_commands.add_parser(
        "status", help="Show installed schema revisions and record counts"
    )
    db_commands.add_parser(
        "validate", help="Check database relationships and snapshot consistency"
    )
    migrate = db_commands.add_parser(
        "migrate-sqlite", help="Compare and import the original SQLite database"
    )
    migrate.add_argument(
        "--source", type=Path, help="Override the original SQLite database path"
    )
    migrate.add_argument(
        "--dry-run",
        action="store_true",
        help="Compare both databases without writing any rows",
    )
    move = db_commands.add_parser(
        "migrate-schema", help="Move the application from a legacy PostgreSQL schema"
    )
    move.add_argument("--from-schema", required=True)
    move.add_argument(
        "--dry-run",
        action="store_true",
        help="Inspect objects and conflicts without moving them",
    )
    return parser


def _parse_file(path: Path, kind: DocumentType, *, ocr: bool) -> int:
    result = parse_pdf(path.read_bytes(), kind, ocr=ocr)
    print(
        json.dumps(
            {
                "document_type": result.kind,
                "sale_date": str(result.sale_date) if result.sale_date else None,
                "page_count": result.page_count,
                "records_detected": result.records_detected,
                "records": [
                    record.model_dump(mode="json") for record in result.records
                ],
                "findings": [asdict(finding) for finding in result.findings],
            },
            indent=2,
        )
    )
    return int(result.has_errors)


def _auction_day(settings: Settings) -> bool:
    today = datetime.now(ZoneInfo("America/New_York")).date().isoformat()
    return today in {value.strip() for value in settings.auction_dates.split(",")}


def _execute_pipeline(args: Arguments, pipeline: Pipeline) -> bool:
    report = pipeline.report
    stop = False
    if args.command in {"download", "ingest", "backfill"}:
        pipeline.refresh()
        stop = not report.documents_discovered or (
            args.command == "backfill" and report.archive_available is False
        )
    if args.command in {"ingest", "backfill"}:
        pipeline.process_pending(year=args.year if args.command == "backfill" else None)
    elif args.command == "reprocess":
        document = pipeline.db.get(args.document_id)
        if document is None:
            report.diagnostics.append(f"Unknown source document {args.document_id}")
            stop = True
        else:
            pipeline.process(document, force=True)
    elif args.command == "validate":
        pipeline.validate()
    return stop


def _print_progress(message: str) -> None:
    print(f"[stage] {message}", file=sys.stderr, flush=True)


def _run_pipeline(
    args: Arguments, settings: Settings, config: Config, client: httpx.Client
) -> int:
    metrics = RunMetrics()
    report = RunReport()
    engine: Engine | None = None
    stop = False
    try:
        if args.command == "ingest" and args.auction_day and not _auction_day(settings):
            report.diagnostics.append(
                "No auction is scheduled for today in SHERIFF_AUCTION_DATES."
            )
        else:
            engine = create_database_engine(
                settings.database_url(), settings.database_schema()
            )
            with checked_connection(engine) as connection, exclusive_run(connection):
                require_schema(connection)
                connection.commit()
                progress = (
                    _print_progress
                    if os.getenv("SHERIFF_ADMIN_PROGRESS") == "1"
                    else None
                )
                config = replace(
                    config, originals=settings.pdf_archive(config.data_dir)
                )
                pipeline = Pipeline(config, client, Database(engine), progress=progress)
                report = pipeline.report
                stop = _execute_pipeline(args, pipeline)
    except (OSError, DatabaseError, ValueError) as exc:
        report.diagnostics.append(str(exc))
        stop = True
    except SQLAlchemyError as exc:
        report.diagnostics.append(
            str(database_error("PostgreSQL ingestion operation failed", exc))
        )
        stop = True
    finally:
        if engine is not None:
            engine.dispose()
        metrics.finish(report)
    publish_report(config.data_dir, report)
    return int(stop or bool(report.documents_failed or report.quality_findings))


def main(argv: list[str] | None = None) -> int:
    """Run the requested sheriff sale command and return its exit code."""
    arguments = sys.argv[1:] if argv is None else argv
    if arguments[:1] == ["neighborhood"]:
        from sheriff_pipeline import neighborhood

        return neighborhood.main(arguments[1:])
    if arguments[:1] == ["research-links"]:
        from sheriff_pipeline import research_links

        try:
            return research_links.main(arguments[1:])
        except (ValueError, OSError, SQLAlchemyError) as exc:
            print(
                str(exc)
                if not isinstance(exc, SQLAlchemyError)
                else "Research publication database operation failed",
                file=sys.stderr,
            )
            return 1
    if arguments[:1] == ["valuations"]:
        if arguments[1:2] == ["ml"]:
            from sheriff_pipeline.valuations.ml.commands import main as ml_main

            return ml_main(arguments[2:])
        from sheriff_pipeline.valuations import commands as valuation_commands

        try:
            return valuation_commands.main(arguments[1:])
        except (ValueError, OSError, SQLAlchemyError) as exc:
            print(
                str(exc)
                if not isinstance(exc, SQLAlchemyError)
                else "Valuation database operation failed",
                file=sys.stderr,
            )
            return 1
    args = Arguments()
    _argument_parser().parse_args(argv, namespace=args)
    try:
        settings = load_settings()
        root = (args.data_dir or settings.data_dir).resolve()
        config = Config(
            data_dir=root,
            browser=args.browser or settings.browser,
            include_archive=args.command == "backfill"
            or (settings.include_archive if args.archive is None else args.archive),
            ocr=settings.ocr if args.ocr is None else args.ocr,
        )
        if args.command == "sync" and args.sync_command == "credential-health":
            from sheriff_pipeline.blob_sas import credential_health
            from sheriff_pipeline.settings import BlobAuthMode

            if settings.blob_auth == BlobAuthMode.SAS_CONNECTION_STRING:
                print(json.dumps(credential_health(settings.blob_account, 3300)))
            else:
                print(json.dumps({"auth_mode": settings.blob_auth}))
            return 0
        if args.command == "sync" and args.sync_command == "check-object":
            settings.blob_archive().read(args.key, args.digest, args.size)
            print(json.dumps({"verified": True}))
            return 0
        if args.command == "sync" and args.sync_command in {
            "archive-inventory",
            "migrate-archives",
            "retry-report",
            "audit-archives",
            "restore-archives",
        }:
            from sheriff_pipeline.archive_audit import archive_inventory, audit_archives

            engine = create_database_engine(
                settings.database_url(), settings.database_schema()
            )
            try:
                with (
                    checked_connection(engine) as connection,
                    exclusive_run(connection),
                ):
                    if args.sync_command == "retry-report":
                        from sheriff_pipeline.sync import deliver_report

                        deliver_report(
                            engine, settings.blob_archive(), args.execution_id
                        )
                        print(
                            json.dumps(
                                {
                                    "execution_id": str(args.execution_id),
                                    "report_upload_status": "delivered",
                                }
                            )
                        )
                        return 0
                    if args.sync_command == "archive-inventory":
                        print(json.dumps(archive_inventory(connection)))
                        return 0
                    if (
                        args.sync_command == "migrate-archives"
                        and settings.archive_backend != ArchiveBackend.AZURE
                    ):
                        raise ValueError("Archive migration requires the Azure backend")
                    source = None
                    if getattr(args, "from_blob", False):
                        if settings.archive_backend != ArchiveBackend.LOCAL:
                            raise ValueError("--from-blob requires a local destination")
                        source = settings.blob_archive()
                    audit = audit_archives(
                        connection,
                        root,
                        getattr(args, "imports", None),
                        originals=settings.pdf_archive(root),
                        source_archive=source,
                        dry_run=getattr(args, "dry_run", False),
                    )
                    print(audit.model_dump_json())
                    return int(
                        audit.verified + audit.ready_to_upload != audit.registered
                    )
            finally:
                engine.dispose()
        if args.command == "sync":
            from sheriff_pipeline.sync import synchronize

            return synchronize(
                settings, config, dry_run=args.dry_run, auction_day=args.auction_day
            )
        if args.command == "db":
            return run_database_command(
                settings,
                args.db_command,
                root,
                source=args.source,
                from_schema=args.from_schema,
                dry_run=args.dry_run,
            )
        if args.command == "parse":
            return _parse_file(args.file, args.type, ocr=config.ocr)
        if args.command == "profile":
            publish_profile(settings, root)
            return 0
        if args.command == "transactions":
            try:
                print(transactions.execute(settings, root, args))
            except ModuleNotFoundError as exc:
                if exc.name != "duckdb":
                    raise
                raise ValueError(
                    "Install analytics with uv sync --group assessments."
                ) from None
            return 0
        if args.command == "assessments":
            try:
                report = execute_assessments(settings, root, args)
            except ModuleNotFoundError as exc:
                if exc.name != "duckdb":
                    raise
                raise ValueError(
                    "Install the assessment dependency group with uv sync --group assessments."
                ) from None
            print(json.dumps(report, indent=2, default=str))
            failed = bool(report.get("failures"))
            if (
                not failed
                and args.assessment_command in {"ingest", "match"}
                and not getattr(args, "dry_run", False)
                and os.getenv("VALUATION_AUTO_REFRESH") == "1"
            ):
                from sheriff_pipeline.valuations.commands import after_ingest

                after_ingest(settings.database_url())
            return int(failed)
        with httpx.Client(
            timeout=httpx.Timeout(45, connect=15),
            headers={"User-Agent": "AlleghenySheriffSalePipeline/0.1"},
        ) as client:
            if args.command == "discover":
                found = discover(
                    client,
                    config.page_url,
                    browser=config.browser,
                    historical=config.include_archive,
                )
                print(
                    json.dumps(
                        {
                            "documents": [
                                item.model_dump(mode="json")
                                for item in found.candidates.values()
                            ],
                            "archive_available": found.archive_available,
                            "diagnostics": found.diagnostics,
                        },
                        indent=2,
                    )
                )
                return int(not found.candidates)
            status = _run_pipeline(args, settings, config, client)
            if (
                not status
                and args.command in {"ingest", "backfill", "reprocess"}
                and os.getenv("VALUATION_AUTO_REFRESH") == "1"
            ):
                from sheriff_pipeline.valuations.commands import after_ingest

                after_ingest(settings.database_url())
            return status
    except (OSError, DatabaseError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
