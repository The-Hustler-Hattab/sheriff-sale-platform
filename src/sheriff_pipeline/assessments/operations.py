"""Production operations shared by the CLI and local job runner."""

import csv
import logging
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from sqlalchemy import select, text
from sqlalchemy.engine import Connection
from sqlalchemy.exc import NoResultFound, SQLAlchemyError

from sheriff_pipeline.assessments.commands import (
    Options,
    reports_root,
    save_json,
    source_paths,
)
from sheriff_pipeline.assessments.ingestion import ingest, prepare_file, storage
from sheriff_pipeline.assessments.models import AssessmentSource
from sheriff_pipeline.db_cli import _assessment_issues
from sheriff_pipeline.postgres import (
    application_relation,
    checked_connection,
    create_database_engine,
    database_error,
    require_schema,
)
from sheriff_pipeline.settings import Settings


def status(c: Connection) -> dict[str, object]:
    """Read publication, attempt history, counts and storage for this schema."""
    names = (
        "properties",
        "current_property_assessments",
        "property_assessments",
        "assessment_observations",
    )
    summary: dict[str, object] = {
        k: c.scalar(text(f"SELECT count(*) FROM {application_relation(c, k)}"))
        for k in names
    }
    src = application_relation(c, "assessment_source_documents")
    for key, where in (
        ("current_source", "is_current"),
        ("last_success", "processing_status='PROCESSED'"),
        ("last_failure", "processing_status='FAILED'"),
    ):
        row = (
            c.execute(
                text(
                    f"SELECT id,content_hash,assessment_as_of_date,total_records,processing_completed_at,error_message FROM {src} WHERE {where} ORDER BY processing_completed_at DESC NULLS LAST,id DESC LIMIT 1"
                )
            )
            .mappings()
            .first()
        )
        summary[key] = dict(row) if row else None
    versions = application_relation(c, "property_assessments")
    summary["closed_historical_versions"] = c.scalar(
        text(f"SELECT count(*) FROM {versions} WHERE observed_until IS NOT NULL")
    )
    summary["storage_bytes"] = storage(c)
    return summary


def execute_database(
    settings: Settings, root: Path, options: Options
) -> dict[str, object]:
    """Dispatch only schema-bound production operations and save JSON diagnostics."""
    engine = create_database_engine(settings.database_url(), settings.database_schema())
    command = str(options.assessment_command)
    directory = (
        reports_root(root) / f"{datetime.now(UTC):%Y%m%dT%H%M%S%fZ}-{uuid4().hex[:8]}"
    )
    logging.basicConfig(format="%(asctime)s %(levelname)s %(name)s %(message)s")
    logging.getLogger("sheriff_pipeline.assessments").setLevel(logging.INFO)
    try:
        with checked_connection(engine) as c:
            if command in {"status", "validate"}:
                c.execute(
                    text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
                )
            require_schema(c)
            if command == "ingest":
                prior = None
                if options.source_id:
                    prior = (
                        c.execute(
                            select(AssessmentSource.__table__).where(
                                AssessmentSource.id == options.source_id
                            )
                        )
                        .mappings()
                        .one()
                    )
                    options.assessment_file = Path(prior["storage_path"])
                path, archive, _ = source_paths(root, settings, options)
                src = prepare_file(
                    root,
                    path,
                    archive,
                    options.expected_records
                    or (prior["total_records"] or None if prior else None),
                    dry_run=options.dry_run,
                )
                if prior:
                    if prior["content_hash"] != src.digest:
                        raise ValueError("Registered source hash mismatch.")
                    src = replace(
                        src,
                        resource_id=prior["resource_id"],
                        source_url=prior["source_url"],
                    )
                c.commit()
                report = ingest(
                    c, src, dry_run=options.dry_run, batch_size=options.batch_size
                )
            elif command == "status":
                report = status(c)
            elif command == "validate":
                sources = application_relation(c, "assessment_source_documents")
                members = application_relation(c, "assessment_observations")
                issues = _assessment_issues(c)
                if c.scalar(
                    text(f"""SELECT EXISTS (SELECT 1 FROM {sources} d WHERE processing_status='PROCESSED' AND
                (assessment_as_of_date IS NULL OR total_records=0 OR total_records<>inserted_records+updated_records+unchanged_records
                OR total_records<>(SELECT count(*) FROM {members} m WHERE m.assessment_source_document_id=d.id)))""")
                ):
                    issues.append(
                        "Processed source counters, observation date or membership disagree."
                    )
                versions = application_relation(c, "property_assessments")
                props = application_relation(c, "properties")
                if c.scalar(
                    text(
                        f"SELECT EXISTS(SELECT county_parid FROM {props} GROUP BY county_parid HAVING count(*)>1)"
                    )
                ):
                    issues.append("Duplicate canonical parcel identifiers.")
                if c.scalar(
                    text(f"""SELECT EXISTS(SELECT 1 FROM (SELECT observed_from, observed_until,
                    lag(observed_until,1,'-infinity'::date) OVER(PARTITION BY property_id ORDER BY observed_from,id) prior_end
                    FROM {versions}) periods WHERE prior_end IS NULL OR prior_end>observed_from OR observed_until<=observed_from)""")
                ):
                    issues.append(
                        "Overlapping, multiple open, or invalid assessment intervals."
                    )
                if c.scalar(
                    text(f"""SELECT EXISTS(SELECT 1 FROM {sources} WHERE nullif(btrim(source_url),'') IS NULL
                    OR nullif(btrim(storage_path),'') IS NULL OR content_hash !~ '^[a-f0-9]{{64}}$')""")
                ):
                    issues.append("Missing assessment source provenance.")
                current = application_relation(c, "current_property_assessments")
                nullable = (
                    "bedrooms",
                    "full_bathrooms",
                    "half_bathrooms",
                    "finished_living_area_sqft",
                    "year_built",
                    "county_total_value",
                    "zip_code",
                    "class_code",
                )
                projection = ", ".join(
                    f"count(*) FILTER(WHERE {k} IS NULL) AS {k}" for k in nullable
                )
                missing = (
                    c.execute(text(f"SELECT {projection} FROM {current}"))
                    .mappings()
                    .one()
                )
                report = {
                    "failures": issues,
                    "current_nullable_field_omissions": dict(missing),
                    **status(c),
                }
            else:
                from sheriff_pipeline.assessments.enrichment import run_enrichment

                report = run_enrichment(c, options, directory)
        report["report_directory"] = str(directory)
        save_json(directory / f"{command}.json", report)
        return report
    except (OSError, ValueError, csv.Error, SQLAlchemyError) as exc:
        if isinstance(exc, NoResultFound):
            message = "Registered assessment source not found."
        elif isinstance(exc, SQLAlchemyError):
            message = str(database_error("Assessment database operation failed", exc))
        else:
            message = str(exc)
        failure: dict[str, object] = {
            "failures": [message],
            "report_directory": str(directory),
        }
        save_json(directory / f"{command}.json", failure)
        return failure
    finally:
        engine.dispose()
