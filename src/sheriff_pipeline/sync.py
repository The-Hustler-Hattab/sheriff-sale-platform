"""Incrementally synchronize current official documents under the ingestion schema lock."""

import os
import shutil
from dataclasses import replace
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from time import sleep
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import httpx
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import select, text
from sqlalchemy.engine import Connection

from sheriff_pipeline.database import Database, SourceDocument
from sheriff_pipeline.discovery import discover
from sheriff_pipeline.domain import Candidate, DocumentType, ProcessingStatus, RunReport
from sheriff_pipeline.parsing import parse_pdf
from sheriff_pipeline.pipeline import Config, Pipeline, RunMetrics
from sheriff_pipeline.postgres import (
    DatabaseError,
    RunBusy,
    application_relation,
    checked_connection,
    create_database_engine,
    exclusive_run,
    qualified_relation,
    require_schema,
)
from sheriff_pipeline.settings import Settings
from sheriff_pipeline.storage import (
    MAX_PDF_BYTES,
    content_hash,
    fetch_pdf,
)
from sheriff_pipeline.sync_publication import (
    PUBLIC,
    SyncError,
    auction_today,
    checkpoint,
    preflight,
    publish,
)

EASTERN = ZoneInfo("America/New_York")


class ExecutionStatus(StrEnum):
    """Terminal outcomes distinguish a verified run from an inexpensive skip."""

    RUNNING = "running"
    SUCCESS = "success"
    FAILED = "failed"
    PREVIEW = "preview"
    NON_AUCTION_DAY = "skipped_non_auction_day"
    BUSY = "skipped_lock_held"


class SyncReport(RunReport):
    """Public-safe counters and lifecycle metadata shared by stdout and the PVC."""

    execution_id: UUID = Field(default_factory=uuid4)
    started_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    completed_at: datetime | None = None
    last_successful_sync: datetime | None = None
    status: ExecutionStatus = ExecutionStatus.RUNNING
    publication_status: str = "pending"
    stage: str = "preflight"
    dry_run: bool
    new_documents: int = 0
    revised_documents: int = 0
    unchanged_documents: int = 0
    parcel_matches: int = 0
    unmatched_properties: int = 0
    review_required_properties: int = 0
    geographic_assignments: int = 0
    listings_inserted: int = 0
    listings_updated: int = 0
    status_changes: int = 0
    new_auction_results: int = 0
    planned_views: list[str] = Field(default_factory=list)
    refreshed_views: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class Validator(BaseModel):
    """HTTP validators are usable only with the same verified archived revision."""

    digest: str
    headers: dict[str, str]


def save(path: Path, payload: str) -> None:
    """Publish a complete JSON file on the same persistent filesystem."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f".{uuid4().hex}.tmp")
    tmp.write_text(payload, encoding="utf-8")
    tmp.replace(path)


def sync_document(
    pipeline: Pipeline, candidate: Candidate, report: SyncReport
) -> int | None:
    """Compare with archived bytes, repair active missing files and parse only pending sources."""
    url = str(candidate.url)
    cache = (
        pipeline.config.data_dir
        / "sync"
        / "validators"
        / (content_hash(url.encode()) + ".json")
    )
    headers: dict[str, str] = {}
    cached: SourceDocument | None = None
    if cache.exists():
        try:
            entry = Validator.model_validate_json(cache.read_bytes())
            cached = pipeline.db.find(url, entry.digest)
            if cached and pipeline.original_is_intact(cached):
                headers = {
                    k: v
                    for k, v in entry.headers.items()
                    if k in ("If-None-Match", "If-Modified-Since")
                }
        except ValidationError:
            pass
    try:
        data, validators = fetch_pdf(
            pipeline.client, url, pipeline.config.page_url, headers
        )
    except (ValueError, httpx.HTTPError):
        report.documents_failed += 1
        raise
    if data is None:
        if cached is None:
            raise SyncError("Server returned an unverified cache hit")
        doc = cached
    else:
        report.documents_downloaded += 1
        digest = content_hash(data)
        existing = pipeline.db.find(url, digest)
        if existing is None:
            with pipeline.db.engine.connect() as c:
                prior = c.scalar(
                    select(SourceDocument.id)
                    .where(SourceDocument.source_url == url)
                    .limit(1)
                )
            if prior is None:
                report.new_documents += 1
            else:
                report.revised_documents += 1
        if report.dry_run:
            if existing and existing.processing_status == ProcessingStatus.PROCESSED:
                report.unchanged_documents += 1
            else:
                parsed = parse_pdf(data, candidate.kind, ocr=pipeline.config.ocr)
                report.records_detected += parsed.records_detected
                report.quality_findings += sum(f.blocking for f in parsed.findings)
                report.documents_failed += int(parsed.has_errors)
            return existing.id if existing else None
        doc = pipeline.accept_download(candidate, data, incremental=True)
        if validators:
            save(cache, Validator(digest=digest, headers=validators).model_dump_json())
        elif cache.exists():
            cache.unlink()
    if doc.processing_status == ProcessingStatus.PROCESSED:
        report.unchanged_documents += 1
    elif report.dry_run:
        parsed = parse_pdf(
            pipeline.read_original(doc),
            doc.document_type,
            ocr=pipeline.config.ocr,
        )
        report.records_detected += parsed.records_detected
        report.quality_findings += sum(f.blocking for f in parsed.findings)
        report.documents_failed += int(parsed.has_errors)
    elif not report.documents_failed:
        pipeline.process(doc)
    return doc.id


class CountyTransport(httpx.HTTPTransport):
    """Pace sequential requests and bound retries on transient county failures."""

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        for attempt in range(3):
            sleep(0.25 if attempt == 0 else 2 ** (attempt - 1))
            try:
                response = super().handle_request(request)
            except httpx.TransportError:
                if attempt == 2:
                    raise
                continue
            if response.status_code not in (429, 500, 502, 503, 504) or attempt == 2:
                return response
            response.close()
        raise SyncError("County request exhausted retries")


def synchronize(
    settings: Settings,
    config: Config,
    *,
    dry_run: bool,
    auction_day: bool,
    client: httpx.Client | None = None,
    public: str = PUBLIC,
) -> int:
    """Run under the shared advisory lock and persist a sanitized report for every outcome."""
    report = SyncReport(dry_run=dry_run)
    metrics = RunMetrics()
    try:
        root = config.data_dir
        target = root / "sync" / "reports" / f"{report.execution_id}.json"
        save(target, report.model_dump_json())
        print(
            report.model_dump_json(
                include={"execution_id", "started_at", "stage", "dry_run"}
            ),
            flush=True,
        )
        url = settings.database_url()
        if os.environ.get("SHERIFF_INTERNAL_DATABASE") == "1" and (
            (url.host, url.port or 5432, url.database)
            != ("postgres-prod-rw.database.svc.cluster.local", 5432, "llc")
            or url.username != "sheriff_sync"
            or set(url.query) - {"sslmode", "sslrootcert", "sslcert", "sslkey"}
            or settings.database_schema() != "sheriff_sale_platform"
        ):
            raise SyncError(
                "Worker Secret must select the internal llc PostgreSQL service and ingestion schema"
            )
        engine = create_database_engine(url, settings.database_schema())
        try:
            with checked_connection(engine) as c, exclusive_run(c):
                require_schema(c)
                last, prior = checkpoint(c)
                report.last_successful_sync = last
                if auction_day and not auction_today(
                    c, public, report.started_at.astimezone(EASTERN).date()
                ):
                    report.status = ExecutionStatus.NON_AUCTION_DAY
                else:
                    order = preflight(c, public)
                    if shutil.disk_usage(root).free < 3 * MAX_PDF_BYTES:
                        raise SyncError(
                            "PVC needs at least 192 MiB free for one bounded download and staging copies"
                        )
                    c.commit()
                    with httpx.Client(
                        timeout=httpx.Timeout(45, connect=10),
                        transport=CountyTransport(),
                        headers={"User-Agent": "AlleghenySheriffSalePipeline/1"},
                    ) as default:
                        if config.originals is None:
                            config = replace(
                                config, originals=settings.pdf_archive(root)
                            )
                        pipe = Pipeline(config, client or default, Database(engine))
                        pipe.report = report
                        run_locked(c, pipe, report, public, order, prior)
        finally:
            engine.dispose()
    except RunBusy:
        report.status = ExecutionStatus.BUSY
    except Exception as exc:
        # Sanitize parser, driver and validation errors at the batch CLI boundary.
        report.status = ExecutionStatus.FAILED
        report.diagnostics.clear()
        report.diagnostics.append(
            str(exc)
            if isinstance(exc, (SyncError, DatabaseError))
            else f"{report.stage} failed ({type(exc).__name__})"
        )
    finally:
        if report.publication_status == "pending":
            report.publication_status = "previous_publication_preserved"
        report.completed_at = datetime.now(UTC)
        metrics.finish(report)
        try:
            save(target, report.model_dump_json())
        except OSError:
            report.status = ExecutionStatus.FAILED
            report.diagnostics.append(
                "Could not persist the execution report to the volume"
            )
        print(report.model_dump_json(), flush=True)
    return int(report.status == ExecutionStatus.FAILED)


def refresh_plan(
    order: list[str],
    kinds: set[DocumentType],
    previous: datetime | None,
    started: datetime,
) -> list[str]:
    """Select only materializations affected by accepted report types or a date rollover."""
    if previous is None:
        return order.copy()
    names: set[str] = set()
    if kinds.intersection({DocumentType.LISTINGS, DocumentType.RESULTS}):
        names.update(("occurrences", "deeds", "sale_notices"))
    if DocumentType.POSTPONEMENTS in kinds:
        names.add("supplemental_postponements")
    if (
        names
        or started.astimezone(EASTERN).date() != previous.astimezone(EASTERN).date()
    ):
        names.update(("rolling_market_current", "dashboard_market_current"))
    return [name for name in order if name in names]


def run_locked(
    c: Connection,
    pipe: Pipeline,
    report: SyncReport,
    public: str,
    order: list[str],
    prior: set[int],
) -> None:
    """Discover current PDFs and publish committed but uncheckpointed source changes."""
    report.stage = "discovery"
    found = discover(
        pipe.client, pipe.config.page_url, browser=pipe.config.browser, historical=False
    )
    report.documents_discovered = len(found.candidates)
    if not found.candidates:
        raise SyncError("No current official documents available")
    if found.diagnostics:
        report.warnings.append("Discovery used a fallback source")
    seen: set[int] = set()
    report.stage = "ingestion"
    for candidate in found.candidates.values():
        doc_id = sync_document(pipe, candidate, report)
        if doc_id is not None:
            seen.add(doc_id)
        if report.documents_failed or report.quality_findings:
            report.diagnostics.clear()
            raise SyncError(
                "Document validation failed. Inspect the ingestion quarantine."
            )
    report.diagnostics.clear()
    current = set(c.scalars(select(SourceDocument.id).where(SourceDocument.is_current)))
    changed = current - prior if report.last_successful_sync else current & seen
    changed_types = set(
        c.scalars(
            select(SourceDocument.document_type).where(
                SourceDocument.id.in_(current ^ prior)
            )
        )
    )
    refresh = refresh_plan(
        order, changed_types, report.last_successful_sync, report.started_at
    )
    report.planned_views = (
        order
        if report.dry_run and (report.new_documents or report.revised_documents)
        else refresh
    )
    if report.dry_run:
        report.status = ExecutionStatus.PREVIEW
        report.publication_status = "dry_run"
        return
    report.stage = "parcel_matching"
    if changed:
        from sheriff_pipeline.assessments.enrichment import match

        available = c.scalar(
            text(
                f"SELECT EXISTS(SELECT FROM {application_relation(c, 'assessment_source_documents')} WHERE is_current)"
            )
        )
        c.commit()
        if available:
            match(
                c,
                dry_run=False,
                unmatched_only=True,
                reevaluate=False,
                document_ids=changed,
            )
        else:
            report.warnings.append("No published assessment snapshot available")
    c.commit()
    report.stage = "publication"
    print(
        report.model_dump_json(include={"execution_id", "stage", "planned_views"}),
        flush=True,
    )
    source_refresh = bool(
        {"occurrences", "supplemental_postponements"}.intersection(refresh)
    )
    with c.begin():
        c.exec_driver_sql("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        c.exec_driver_sql("SET LOCAL lock_timeout='30s'")
        if source_refresh:
            snapshot_outcomes(c, public)
        if refresh:
            publish(c, public, refresh)
        if source_refresh:
            public_counts(c, public, changed, report)
        ledger = application_relation(c, "sheriff_sync_publications")
        publication_status = "published" if refresh else "up_to_date"
        c.execute(
            text(f"""INSERT INTO {ledger}(execution_id,source_ids,report)
            VALUES (:id,:ids,cast(:report AS jsonb))"""),
            {
                "id": report.execution_id,
                "ids": sorted(current),
                "report": report.model_copy(
                    update={
                        "status": ExecutionStatus.SUCCESS,
                        "refreshed_views": refresh,
                        "publication_status": publication_status,
                    }
                ).model_dump_json(),
            },
        )
    report.refreshed_views = refresh
    report.publication_status = publication_status
    report.status = ExecutionStatus.SUCCESS
    report.last_successful_sync = datetime.now(UTC)


def listing_state(c: Connection, public: str) -> str:
    """Project public occurrence IDs and the source fields monitored across refreshes."""
    legal = qualified_relation(c.dialect, public, "legal_listings")
    return f"""SELECT listing_id,auction_date,case_number,sale_number,updated_at,status,continued_to,result_price,
        property_id,(document_type='RESULTS' OR result_page IS NOT NULL) AS result FROM {legal}"""


def snapshot_outcomes(c: Connection, public: str) -> None:
    """Retain a narrow previous-state projection only for the publication transaction."""
    c.exec_driver_sql(
        "CREATE TEMP TABLE sync_prior_listings ON COMMIT DROP AS "
        + listing_state(c, public)
    )


def public_counts(
    c: Connection, public: str, changed: set[int], report: SyncReport
) -> None:
    """Compare printed identities across revisions and count newly linked properties."""
    grouped = "SELECT auction_date,case_number,sale_number,min(status) status,bool_or(result) result"
    row = c.execute(
        text(f"""WITH current_rows AS MATERIALIZED ({listing_state(c, public)}),
        old_sales AS ({grouped} FROM sync_prior_listings GROUP BY 1,2,3),
        new_sales AS ({grouped} FROM current_rows GROUP BY 1,2,3),
        sales AS (SELECT count(*) FILTER(WHERE p.case_number IS NOT NULL AND p.status IS DISTINCT FROM n.status) changes,
          count(*) FILTER(WHERE n.result AND NOT coalesce(p.result,false)) results
          FROM new_sales n LEFT JOIN old_sales p USING(auction_date,case_number,sale_number)),
        listings AS (SELECT count(*) FILTER(WHERE p.listing_id IS NULL) inserted,
          count(*) FILTER(WHERE p.listing_id IS NOT NULL AND
          (p.updated_at,p.status,p.continued_to,p.result_price,p.property_id,p.result) IS DISTINCT FROM
          (n.updated_at,n.status,n.continued_to,n.result_price,n.property_id,n.result)) updated
          FROM current_rows n LEFT JOIN sync_prior_listings p USING(listing_id))
        SELECT inserted,updated,changes,results FROM listings CROSS JOIN sales""")
    ).one()
    (
        report.listings_inserted,
        report.listings_updated,
        report.status_changes,
        report.new_auction_results,
    ) = row
    props, sales, matches = (
        application_relation(c, name)
        for name in ("sale_properties", "sale_records", "sale_property_parcels")
    )
    areas = qualified_relation(c.dialect, public, "listing_market_areas")
    row = c.execute(
        text(f"""WITH scope AS (
        SELECT p.id FROM {props} p JOIN {sales} s ON s.id=p.sale_record_id WHERE s.source_document_id=ANY(:ids))
        SELECT count(*) FILTER(WHERE m.approved),count(*) FILTER(WHERE NOT m.approved),
        count(*) FILTER(WHERE m.review),count(*) FILTER(WHERE EXISTS(SELECT FROM {areas} a WHERE a.listing_id=s.id))
        FROM scope s CROSS JOIN LATERAL (SELECT count(*) FILTER(WHERE NOT requires_review AND
        match_status IN ('MATCHED','MANUALLY_VERIFIED'))>0 approved,bool_or(requires_review) review
        FROM {matches} WHERE sale_property_id=s.id) m"""),
        {"ids": sorted(changed)},
    ).one()
    (
        report.parcel_matches,
        report.unmatched_properties,
        report.review_required_properties,
        report.geographic_assignments,
    ) = row
