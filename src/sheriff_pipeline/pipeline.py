"""Orchestrate discovery, original storage, processing and quality reporting."""

import os
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from threading import Event, Thread
from time import perf_counter

import httpx
import psutil

from sheriff_pipeline.database import Database, SourceDocument
from sheriff_pipeline.discovery import SALE_PAGE, BrowserMode, discover
from sheriff_pipeline.domain import (
    Candidate,
    Finding,
    FindingCategory,
    ParseResult,
    ProcessingStatus,
    RunReport,
)
from sheriff_pipeline.parsing import PARSER_VERSION, inspect_pdf, parse_pdf
from sheriff_pipeline.storage import (
    Original,
    archive,
    archive_location,
    content_hash,
    download_pdf,
    restore,
    stage_original,
)


@dataclass(frozen=True)
class Config:
    """Runtime settings resolved from CLI options and environment."""

    data_dir: Path
    page_url: str = SALE_PAGE
    browser: BrowserMode = BrowserMode.AUTO
    include_archive: bool = False
    ocr: bool = True


class Pipeline:
    """Sequential ingestion runner with resumable document operations."""

    def __init__(
        self,
        config: Config,
        client: httpx.Client,
        database: Database,
        *,
        progress: Callable[[str], None] | None = None,
    ) -> None:
        """Bind the database repository and HTTP client."""
        self.config: Config = config
        self.client: httpx.Client = client
        self.db: Database = database
        self.report: RunReport = RunReport()
        self.progress: Callable[[str], None] | None = progress
        self._failed_downloads: set[int] = set()

    def refresh(self) -> None:
        """Discover and archive official downloads without parsing sale records."""
        if self.progress:
            self.progress("Discovery · Reading the configured county sources")
        result = discover(
            self.client,
            self.config.page_url,
            browser=self.config.browser,
            historical=self.config.include_archive,
        )
        self.report.documents_discovered = len(result.candidates)
        self.report.archive_available = result.archive_available
        self.report.diagnostics.extend(result.diagnostics)
        if self.progress:
            self.progress(
                f"Download and archive · {len(result.candidates)} source URLs discovered"
            )
        for candidate in result.candidates.values():
            try:
                self._download(candidate)
            except (httpx.HTTPError, OSError, ValueError) as exc:
                self.report.documents_failed += 1
                self.report.diagnostics.append(f"{candidate.url}: {exc}")

    def _download(self, candidate: Candidate) -> None:
        url = str(candidate.url)
        data = download_pdf(self.client, url, self.config.page_url)
        self.report.documents_downloaded += 1
        self.accept_download(candidate, data)

    def accept_download(
        self, candidate: Candidate, data: bytes, *, incremental: bool = False
    ) -> SourceDocument:
        """Archive a revision, reusing accepted bytes and preserving snapshot order."""
        url = str(candidate.url)
        observed_at = datetime.now(UTC)
        digest = content_hash(data)
        existing = self.db.find(url, digest)
        if existing and incremental:
            if not self.original_is_intact(existing):
                with stage_original(self.config.data_dir, data) as staged:
                    restore(self.config.data_dir, staged, Path(existing.storage_path))
            return existing
        if existing and self.original_is_intact(existing):
            document = self.db.register(
                candidate,
                digest,
                len(data),
                Path(existing.storage_path),
                observed_at,
            )
            if document.processing_status == ProcessingStatus.PROCESSED:
                self.db.activate_cached(document.id)
                self.report.documents_skipped += 1
            return document
        with stage_original(self.config.data_dir, data) as staged:
            metadata = inspect_pdf(staged.path, candidate.kind)
            if existing:
                path = Path(existing.storage_path)
                restore(self.config.data_dir, staged, path)
            else:
                path = archive(
                    self.config.data_dir, staged, metadata.kind, metadata.sale_date
                )
        document = self.db.register(
            candidate, digest, len(data), path, observed_at, metadata
        )
        if metadata.error:
            parsed = ParseResult(
                metadata.kind,
                metadata.sale_date,
                findings=[
                    Finding(metadata.error, category=FindingCategory.DOCUMENT_FAILURE)
                ],
            )
            self.db.save_attempt(document.id, parsed, path, PARSER_VERSION)
            self._failed_downloads.add(document.id)
            self.report.documents_failed += 1
            self.report.quality_findings += 1
            self.report.diagnostics.append(f"{url}: {metadata.error}")

        return document

    def original_is_intact(self, document: SourceDocument) -> bool:
        """Verify the archived length and digest before reusing a source."""
        try:
            self._read_original(document)
        except (OSError, ValueError):
            return False
        return True

    def _read_original(self, document: SourceDocument) -> bytes:
        path = archive_location(self.config.data_dir, Path(document.storage_path))
        data = path.read_bytes()
        if (
            len(data) != document.file_size_bytes
            or content_hash(data) != document.content_hash
        ):
            raise ValueError(
                f"Stored PDF size or SHA-256 mismatch for document {document.id}"
            )
        return data

    def process_pending(self, *, year: int | None = None) -> None:
        """Process unfinished versions, optionally restricting publication to an auction year."""
        for document in self.db.pending(include_failures=True):
            if document.id in self._failed_downloads:
                continue
            if (
                year is not None
                and document.sale_date
                and document.sale_date.year != year
            ):
                self.report.documents_skipped += 1
                continue
            self.process(document, year=year)

    def process(
        self, document: SourceDocument, *, year: int | None = None, force: bool = False
    ) -> None:
        """Reparse stored bytes and publish only when validation succeeds."""
        if self.progress:
            self.progress(f"Extraction · Reading archived document {document.id}")
        relative = Path(document.storage_path)
        try:
            data = self._read_original(document)
            parsed = parse_pdf(data, document.document_type, ocr=self.config.ocr)
            original = Original(
                archive_location(self.config.data_dir, relative),
                document.content_hash,
                len(data),
            )
            relative = archive(
                self.config.data_dir, original, parsed.kind, parsed.sale_date
            )
        except (OSError, ValueError) as exc:
            parsed = ParseResult(
                document.document_type,
                document.sale_date,
                findings=[Finding(str(exc), category=FindingCategory.DOCUMENT_FAILURE)],
            )
        if (
            year is not None
            and parsed.sale_date is not None
            and parsed.sale_date.year != year
        ):
            self.db.store_metadata(document.id, parsed, relative)
            self.report.documents_skipped += 1
            return
        if self.progress:
            self.progress(
                f"Validation and publication · Document {document.id}, {len(parsed.records)} sale records extracted"
            )
        publication = self.db.save_attempt(
            document.id, parsed, relative, PARSER_VERSION, force=force
        )
        if not publication.applied:
            self.report.documents_skipped += 1
            return
        self.report.documents_processed += 1
        self.report.pages_processed += parsed.pages_processed
        self.report.records_detected += parsed.records_detected
        self.report.records_successfully_extracted += len(parsed.records)
        self.report.records_quarantined += len(
            {
                f.record_index
                for f in parsed.findings
                if f.record_index is not None and f.blocking
            }
        )
        self.report.quality_findings += sum(f.blocking for f in parsed.findings)
        self.report.quality_warnings += sum(not f.blocking for f in parsed.findings)
        self.report.records_inserted += publication.inserted
        self.report.records_updated += publication.updated
        if parsed.has_errors:
            self.report.documents_failed += 1
        if parsed.findings:
            self.report.diagnostics.append(
                f"Document {document.id} ({document.source_url}): {len(parsed.findings)} finding(s)"
            )

    def validate(self) -> None:
        """Verify published files, snapshot counts, foreign keys and unresolved quarantines."""
        if self.progress:
            self.progress(
                "Validation · Checking archived originals and database integrity"
            )
        for document in self.db.current_documents():
            try:
                self._read_original(document)
            except (OSError, ValueError) as exc:
                self.report.diagnostics.append(f"Document {document.id}: {exc}")
                self.report.quality_findings += 1
        findings = self.db.open_findings()
        self.report.quality_findings += sum(item.blocking for item in findings)
        self.report.quality_warnings += sum(not item.blocking for item in findings)
        self.report.records_quarantined += len(
            {
                (item.source_document_id, item.record_index)
                for item in findings
                if item.record_index is not None and item.blocking
            }
        )
        for item in findings:
            self.report.diagnostics.append(
                f"Document {item.source_document_id}, page {item.source_page_number}: {item.reason}"
            )
        for issue in self.db.integrity_issues():
            self.report.diagnostics.append(issue)
            self.report.quality_findings += 1


class RunMetrics:
    """Track elapsed time and sampled peak RSS of the job and its subprocesses."""

    def __init__(self) -> None:
        """Start a lightweight memory sampler for this invocation."""
        self.started: float = perf_counter()
        self.stopped: Event = Event()
        self.peak_bytes: int = 0
        self.process: psutil.Process = psutil.Process(os.getpid())
        self.thread: Thread = Thread(target=self._measure, daemon=True)
        self.thread.start()

    def _measure(self) -> None:
        while True:
            try:
                size = self.process.memory_info().rss
                for child in self.process.children(recursive=True):
                    try:
                        size += child.memory_info().rss
                    except psutil.Error:
                        continue
                self.peak_bytes = max(self.peak_bytes, size)
            except psutil.Error:
                pass
            if self.stopped.wait(0.1):
                return

    def finish(self, report: RunReport) -> None:
        """Complete JSON report metrics and stop the sampler."""
        self.stopped.set()
        self.thread.join()
        report.peak_memory_bytes = self.peak_bytes
        report.execution_duration_seconds = round(perf_counter() - self.started, 3)
        if report.records_detected:
            report.extraction_success_percentage = round(
                100 * report.records_successfully_extracted / report.records_detected, 2
            )
