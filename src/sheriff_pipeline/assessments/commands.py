"""CLI and reproducible assessment analysis orchestration."""

import argparse
import csv
import json
import logging
import tempfile
from dataclasses import asdict
from datetime import UTC, date, datetime
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING
from uuid import uuid4
from zoneinfo import ZoneInfo

from sheriff_pipeline.assessments.source import (
    DATASET,
    Archive,
    AssessmentError,
    Kind,
    atomic_text,
    discover,
    download,
    http_client,
    newest,
)
from sheriff_pipeline.postgres import DatabaseError
from sheriff_pipeline.settings import ConfigurationError, Settings

if TYPE_CHECKING:
    from duckdb import DuckDBPyConnection

LOG = logging.getLogger(__name__)


class Command(StrEnum):
    """Public assessment operations."""

    DISCOVER = "discover"
    DOWNLOAD = "download"
    INSPECT = "inspect"
    PROFILE = "profile"
    PARCELS = "analyze-parcels"
    MATCH = "match-preview"
    REPORT = "report"
    ANALYZE = "analyze"
    INGEST = "ingest"
    STATUS = "status"
    VALIDATE = "validate"
    PERSIST_MATCHES = "match"
    MATCH_STATUS = "match-status"
    ENRICHMENT_REPORT = "enrichment-report"


HELP = {
    Command.DISCOVER: "Read official CKAN resource metadata",
    Command.DOWNLOAD: "Stream and preserve the selected official resource",
    Command.INSPECT: "Inspect CSV layout and compare columns with the official dictionary",
    Command.PROFILE: "Profile the selected snapshot locally without PostgreSQL",
    Command.PARCELS: "Analyze county and read-only sheriff parcel formats",
    Command.MATCH: "Compare parcel and address candidates without writing PostgreSQL",
    Command.REPORT: "Consolidate completed local reports for the current snapshot",
    Command.ANALYZE: "Download, inspect, profile, compare and report on a snapshot",
}


class Options(argparse.Namespace):
    """Typed assessment fields filled by the parent CLI parser."""

    dry_run: bool
    latest: bool
    source_id: int | None
    expected_records: int | None
    batch_size: int
    unmatched_only: bool
    reevaluate: bool
    assessment_command: Command
    resource_id: str | None
    assessment_file: Path | None
    assessment_year: int | None
    sample_size: int | None
    limit: int | None
    force_download: bool
    output_dir: Path | None


def register(parser: argparse.ArgumentParser) -> None:
    """Add assessment subcommands and existing-position-compatible flags."""
    parser.set_defaults(
        resource_id=None,
        assessment_file=None,
        assessment_year=None,
        sample_size=None,
        limit=None,
        force_download=False,
        output_dir=None,
    )
    subcommands = parser.add_subparsers(dest="assessment_command", required=True)
    for operation in (
        "ingest",
        "status",
        "validate",
        "match",
        "match-status",
        "compare-rules",
        "enrichment-report",
    ):
        handler = subcommands.add_parser(operation)
        if operation in {"match", "ingest"}:
            handler.add_argument("--dry-run", action="store_true")
        if operation == "ingest":
            inputs = handler.add_mutually_exclusive_group()
            inputs.add_argument("--file", type=Path, dest="assessment_file")
            inputs.add_argument("--source-id", type=_positive)
            inputs.add_argument("--latest", action="store_true")
            handler.add_argument("--expected-records", type=_positive)
            handler.add_argument("--batch-size", type=_positive, default=4000)
        if operation == "match":
            mode = handler.add_mutually_exclusive_group()
            mode.add_argument("--reevaluate", action="store_true")
            mode.add_argument("--unmatched-only", action="store_true")
    for command, description in HELP.items():
        sub = subcommands.add_parser(command, help=description, description=description)
        sub.add_argument(
            "--output-dir", type=Path, help="Root for versioned analytical reports"
        )
        if command == Command.DISCOVER:
            sub.add_argument(
                "--limit",
                type=_positive,
                help="Limit the number of catalog resources printed",
            )
        if command not in {Command.DISCOVER, Command.REPORT}:
            sub.add_argument("--resource-id", help="Explicit CKAN file resource ID")
            sub.add_argument(
                "--year",
                dest="assessment_year",
                type=int,
                choices=range(1900, 2200),
                metavar="YYYY",
                help="Select a single advertised annual resource",
            )
            sub.add_argument(
                "--force-download",
                action="store_true",
                help="Fetch without conditional validators",
            )
        if command not in {Command.DISCOVER, Command.DOWNLOAD}:
            sub.add_argument(
                "--file",
                dest="assessment_file",
                type=Path,
                help="Existing local CSV, gzip or single-CSV ZIP",
            )
        if command in {Command.PROFILE, Command.ANALYZE}:
            sub.add_argument(
                "--sample-size",
                type=_positive,
                help="Profile the first N rows for the column report",
            )


def _positive(value: str) -> int:
    parsed = int(value)
    if parsed < 1:
        raise argparse.ArgumentTypeError("Use a positive integer.")
    return parsed


def reports_root(root: Path) -> Path:
    """Return the configured assessment report directory."""
    return root / "reports" / "assessments"


def save_json(path: Path, value: object) -> None:
    """Write JSON atomically and preserve decimal source metrics as strings."""
    atomic_text(
        path, json.dumps(value, indent=2, default=str, ensure_ascii=False) + "\n"
    )


def local_catalog(root: Path) -> dict[str, object] | None:
    """Read the last catalog discovery without contacting a remote service."""
    file = reports_root(root) / "catalog.json"
    return dict(json.loads(file.read_bytes())) if file.is_file() else None


def source_paths(
    root: Path, settings: Settings, options: Options
) -> tuple[Path, Archive | None, Path | None]:
    """Select a local file or use CKAN discovery to locate and retrieve originals."""
    command = options.assessment_command
    default_dictionary = reports_root(root) / "official_dictionary.csv"
    if options.assessment_file:
        if command == Command.DOWNLOAD:
            raise AssessmentError(
                "The download operation requires an official resource, not --file."
            )
        return options.assessment_file.resolve(), None, default_dictionary
    resource_id = options.resource_id or settings.assessment_resource_id
    prefer_local = not getattr(options, "latest", False) and command not in {
        Command.DOWNLOAD,
        Command.ANALYZE,
    }
    cached = (
        newest(root)
        if prefer_local
        and not resource_id
        and options.assessment_year is None
        and not options.force_download
        else None
    )
    if cached:
        return *cached, default_dictionary
    with http_client(settings.assessment_timeout) as client:
        catalog = discover(client)
        save_json(reports_root(root) / "catalog.json", catalog.report())
        resource = catalog.resource(resource_id, options.assessment_year)
        selected = download(
            client,
            root,
            catalog,
            resource,
            force=options.force_download,
            retries=settings.assessment_retries,
        )
        if (
            command
            in {Command.PROFILE, Command.INSPECT, Command.ANALYZE, Command.DOWNLOAD}
            and resource.kind == Kind.BULK
            and not default_dictionary.exists()
        ):
            dictionary = next(
                (item for item in catalog.resources if item.kind == Kind.DICTIONARY),
                None,
            )
            if dictionary:
                try:
                    file, _ = download(
                        client,
                        root,
                        catalog,
                        dictionary,
                        retries=settings.assessment_retries,
                    )
                    contents = file.read_bytes()
                    try:
                        text = contents.decode("utf-8-sig")
                    except UnicodeDecodeError:
                        text = contents.decode("cp1252")
                    atomic_text(default_dictionary, text)
                except AssessmentError:
                    LOG.warning(
                        "Official assessment dictionary was unavailable; coverage will be marked."
                    )
        return *selected, default_dictionary


def latest_report(
    directory: Path, name: str, *, digest: str | None = None
) -> Path | None:
    """Find the newest completed run that produced the requested report."""
    if not directory.is_dir():
        return None
    for run_dir in sorted(directory.iterdir(), reverse=True):
        file = run_dir / name
        if not (run_dir / "completed.json").is_file() or not file.is_file():
            continue
        if digest is not None:
            marker = json.loads((run_dir / "completed.json").read_bytes())
            if marker.get("sha256") != digest:
                continue
        return file
    return None


def _column_csv(path: Path, columns: list[dict[str, object]]) -> None:
    fieldnames = list(dict.fromkeys(name for column in columns for name in column))
    with path.open("w", encoding="utf-8", newline="") as output:
        writer = csv.DictWriter(output, fieldnames)
        writer.writeheader()
        for column in columns:
            writer.writerow(
                {
                    key: json.dumps(value, ensure_ascii=False, default=str)
                    if isinstance(value, (dict, list))
                    else value
                    for key, value in column.items()
                }
            )


def schema_changes(directory: Path, columns: list[str]) -> dict[str, object]:
    """Compare the header with the last completed local inspection, when available."""
    last = latest_report(directory, "dataset_inspection.json")
    previous = json.loads(last.read_bytes()) if last else {}
    names = previous.get("columns", [])
    if not isinstance(names, list) or not names:
        return {"comparative_header_available": False}
    return {
        "comparative_header_available": True,
        "previous_sha256": previous.get("sha256"),
        "added_columns": sorted(set(columns) - set(names)),
        "removed_columns": sorted(set(names) - set(columns)),
        "column_order_changed": names != columns,
    }


def _consolidate(
    directory: Path, output: Path, digest: str | None
) -> dict[str, object]:
    names = (
        "dataset_metadata",
        "dataset_inspection",
        "dataset_profile",
        "data_quality",
        "parcel_patterns",
        "parcel_match_summary",
        "performance_metrics",
    )
    included: dict[str, object] = {}
    missing = []
    for name in names:
        current = output / f"{name}.json"
        candidate = (
            current
            if current.is_file()
            else latest_report(directory, f"{name}.json", digest=digest)
        )
        if candidate:
            included[name] = {
                "path": str(candidate),
                "report": json.loads(candidate.read_bytes()),
            }
        else:
            missing.append(name)
    return {
        "source": DATASET,
        "sha256": digest,
        "generated_at": datetime.now(UTC),
        "scope": "Completed local analysis reports for one content hash",
        "included": included,
        "missing": missing,
        "complete": not missing,
        "limitations": [
            "One county snapshot does not establish property identity across time or market value.",
            "Check the sampling and eligibility scope of each included report.",
        ],
        "next_steps": [
            "Retain versioned county exports.",
            "Review parcel ambiguity and address discrepancies before any enrichment.",
            "Use validated market transactions and point-in-time features for future valuation.",
        ],
    }


def _announcement(stage: str) -> None:
    import os
    import sys

    if os.getenv("SHERIFF_ADMIN_PROGRESS") == "1":
        print(f"[stage] {stage}", file=sys.stderr, flush=True)


def execute(settings: Settings, root: Path, options: Options) -> dict[str, object]:
    """Run one assessment command, returning short structured stdout output."""
    command = options.assessment_command
    if command not in HELP:
        from sheriff_pipeline.assessments.operations import execute_database

        return execute_database(settings, root, options)
    out_root = (options.output_dir or reports_root(root)).resolve()
    output = out_root / f"{datetime.now(UTC):%Y%m%dT%H%M%S%fZ}-{uuid4().hex[:8]}"
    output.mkdir(parents=True)
    if command == Command.DISCOVER:
        with http_client(settings.assessment_timeout) as client:
            catalog = discover(client)
        report = catalog.report()
        save_json(reports_root(root) / "catalog.json", report)
        save_json(output / "catalog.json", report)
        save_json(output / "completed.json", {"command": command})
        if options.limit:
            report["resources"] = [
                item.documented() for item in catalog.resources[: options.limit]
            ]
        return report
    if command == Command.REPORT:
        local = newest(root)
        digest = local[1].sha256 if local else None
        if options.assessment_file:
            from sheriff_pipeline.assessments.analysis import file_hash

            digest = file_hash(options.assessment_file)
        if digest is None:
            marker = latest_report(out_root, "completed.json")
            if marker:
                digest = json.loads(marker.read_bytes()).get("sha256")
        report = _consolidate(out_root, output, digest)
        save_json(output / "consolidated.json", report)
        save_json(output / "completed.json", {"sha256": digest, "command": command})
        return {
            "report": str(output / "consolidated.json"),
            "missing": report["missing"],
            "sha256": digest,
        }

    from sheriff_pipeline.assessments.analysis import (
        build,
        csv_payload,
        file_hash,
        inspect_layout,
        load_dictionary,
        measured,
        open_warehouse,
        profile,
        quality,
        scalar,
    )

    _announcement("Locating assessment snapshot")
    file, archive, dictionary = source_paths(root, settings, options)
    digest = file_hash(file)
    if archive and archive.sha256 != digest:
        raise AssessmentError(
            "The archived original does not match its recorded SHA-256."
        )
    provenance = {
        "source": DATASET if archive else str(file),
        "sha256": digest,
        "generated_at": datetime.now(UTC),
        "scope": "first N rows for column profiling only"
        if options.sample_size
        else "complete local snapshot",
        "sample_size": options.sample_size,
        "limitations": [
            "Missing fields remain missing. Text is preserved in the analytical copy."
        ],
    }
    save_json(
        output / "dataset_metadata.json",
        {
            **provenance,
            "archive": archive.model_dump(mode="json") if archive else None,
            "bytes": file.stat().st_size,
        },
    )
    if command == Command.DOWNLOAD:
        save_json(output / "completed.json", {"sha256": digest, "command": command})
        return {
            "report_directory": str(output),
            "file": str(file),
            "sha256": digest,
            "bytes": file.stat().st_size,
        }
    definitions = load_dictionary(dictionary)
    failures: list[str] = []
    with measured(root / "derived" / "assessments" / digest) as usage:
        if command == Command.INSPECT:
            _announcement("Inspecting CSV header and layout")
            with tempfile.TemporaryDirectory() as tmp:
                with csv_payload(file, Path(tmp)) as (payload, compression):
                    layout = inspect_layout(payload, compression)
            save_json(
                output / "dataset_inspection.json",
                {
                    **provenance,
                    **asdict(layout),
                    "column_count": len(layout.columns),
                    "schema_change": schema_changes(out_root, layout.columns),
                    "missing_dictionary_fields": sorted(
                        set(definitions) - set(layout.columns)
                    ),
                    "undocumented_columns": sorted(
                        set(layout.columns) - set(definitions)
                    ),
                    "null_policy": "Empty and whitespace-only CSV values are counted as missing. Literal text remains available.",
                },
            )
        else:
            _announcement("Preparing disk-backed analytical snapshot")
            warehouse = build(
                file,
                root / "derived" / "assessments",
                settings.assessment_memory_mb,
                settings.assessment_threads,
                digest,
            )
            layout = warehouse.layout
            save_json(
                output / "dataset_inspection.json",
                {
                    **provenance,
                    **asdict(layout),
                    "column_count": len(layout.columns),
                    "schema_change": schema_changes(out_root, layout.columns),
                    "invalid_rows_skipped": warehouse.rejected_rows,
                    "missing_dictionary_fields": sorted(
                        set(definitions) - set(layout.columns)
                    ),
                    "undocumented_columns": sorted(
                        set(layout.columns) - set(definitions)
                    ),
                },
            )
            if warehouse.rejected_rows:
                failures.append(
                    f"{warehouse.rejected_rows} malformed CSV rows were rejected."
                )
            with open_warehouse(
                warehouse.path,
                settings.assessment_memory_mb,
                settings.assessment_threads,
            ) as connection:
                if command in {Command.PROFILE, Command.ANALYZE}:
                    _announcement(
                        "Calculating exact columns, numeric statistics and data quality"
                    )
                    columns = profile(
                        connection, layout.columns, definitions, options.sample_size
                    )
                    _column_csv(output / "column_profile.csv", columns)
                    save_json(
                        output / "dataset_profile.json",
                        {
                            **provenance,
                            "records": scalar(
                                connection, "SELECT count(*) FROM assessment"
                            ),
                            "columns": columns,
                        },
                    )
                    today = datetime.now(ZoneInfo("America/New_York")).date()
                    save_json(
                        output / "data_quality.json",
                        {
                            **provenance,
                            "sample_size": None,
                            "scope": "All valid parsed rows by class and explicit vacant-use description",
                            **quality(connection, layout.columns, today.year),
                        },
                    )
                if command in {Command.PARCELS, Command.MATCH, Command.ANALYZE}:
                    failure = _comparison(
                        settings,
                        connection,
                        layout.columns,
                        output,
                        provenance,
                        command,
                    )
                    if failure:
                        failures.append(failure)
            provenance["derived_bytes"] = warehouse.path.stat().st_size
            provenance["warehouse_build_seconds"] = warehouse.build_seconds
    save_json(
        output / "performance_metrics.json",
        {
            **provenance,
            **asdict(usage),
            "source_bytes": file.stat().st_size,
            "memory_definition": "Peak sampled analysis process RSS before report serialization, excluding PostgreSQL and earlier downloads.",
            "download_seconds": archive.duration_seconds if archive else None,
        },
    )
    if command == Command.ANALYZE:
        save_json(
            output / "consolidated.json",
            {**_consolidate(out_root, output, digest), "failures": failures},
        )
    save_json(
        output / "completed.json",
        {"sha256": digest, "command": command, "failures": failures},
    )
    return {"report_directory": str(output), "sha256": digest, "failures": failures}


def _comparison(
    settings: Settings,
    connection: "DuckDBPyConnection",
    columns: list[str],
    output: Path,
    provenance: dict[str, object],
    command: Command,
) -> str | None:
    from sheriff_pipeline.assessments.matching import (
        export_sheriff,
        load_sheriff,
        match,
        patterns,
    )

    _announcement("Reading sheriff property snapshots in PostgreSQL read-only mode")
    today: date = datetime.now(ZoneInfo("America/New_York")).date()
    details = {
        **provenance,
        "sample_size": None,
        "scope": "All valid county rows and three sheriff snapshot scopes",
        "upcoming_as_of_allegheny_date": today,
        "sheriff_schema": settings.postgres_schema,
    }
    with tempfile.TemporaryDirectory(dir=output) as temporary:
        snapshot = Path(temporary) / "sheriff.jsonl"
        try:
            count = export_sheriff(settings, snapshot, today)
        except (DatabaseError, ConfigurationError) as exc:
            save_json(
                output / "parcel_patterns.json",
                {
                    **details,
                    "sheriff_available": False,
                    "reason": str(exc),
                    **patterns(connection, columns, sheriff=False),
                },
            )
            return str(exc)
        load_sheriff(connection, snapshot, count)
    save_json(
        output / "parcel_patterns.json",
        {
            **details,
            "sheriff_available": True,
            "sheriff_rows": count,
            **patterns(connection, columns, sheriff=True),
        },
    )
    if command in {Command.MATCH, Command.ANALYZE}:
        _announcement("Comparing identifier candidates and property-level outcomes")
        save_json(
            output / "parcel_match_summary.json",
            {**details, **match(connection, columns, output)},
        )
    return None
