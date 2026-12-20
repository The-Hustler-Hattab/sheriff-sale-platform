"""Allowlisted local CLI jobs, persisted without storing credentials."""

import os
import re
import shlex
import subprocess
import sys
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from urllib.parse import quote, quote_plus
from uuid import UUID, uuid4

import psutil
from filelock import FileLock
from pydantic import BaseModel, Field, model_validator

from sheriff_pipeline.discovery import BrowserMode
from sheriff_pipeline.settings import Settings


class Operation(StrEnum):
    """CLI entry points available from the dashboard."""

    DISCOVER = "Discover documents"
    DOWNLOAD = "Download documents"
    INGEST = "Run ingestion"
    BACKFILL = "Historical backfill"
    PARSE = "Parse local PDF"
    REPROCESS = "Reprocess document"
    VALIDATE = "Validate data"
    PROFILE = "Generate data profile"
    CHECK = "Database connectivity"
    STATUS = "Database status"
    DB_VALIDATE = "Database validation"
    SQLITE_PREVIEW = "SQLite migration dry run"
    ASSESSMENT_DISCOVER = "Discover assessment sources"
    ASSESSMENT_DOWNLOAD = "Archive assessment dataset"
    ASSESSMENT_PROFILE = "Profile assessment data"
    ASSESSMENT_MATCH = "Preview parcel matching"
    LOAD_PREVIEW = "Preview county ingestion"
    LOAD = "Ingest county assessments"
    LOAD_STATUS = "County database status"
    LOAD_VALIDATE = "Validate county assessments"
    LINK_PREVIEW = "Preview persistent parcel decisions"
    COMPARE_RULES = "Compare persisted and proposed parcel rules"
    LINK = "Match sheriff parcels"
    LINK_UNRESOLVED = "Re-evaluate unresolved parcels"
    LINK_RECHECK = "Re-evaluate all parcel decisions"
    COVERAGE = "Generate enrichment coverage"
    TRANSACTIONS = "Analyze historical transactions"
    TX_PREVIEW = "Preview transaction ingestion"
    TX_INGEST = "Ingest historical transactions"
    TX_STATUS = "Transaction ingestion status"
    TX_VALIDATE = "Validate historical transactions"
    VAL_AUDIT = "Audit valuation coverage"
    VAL_REGISTER = "Register frozen estimator"
    VAL_BUILD_RANGES = "Check historical errors"
    VAL_PREDICT = "Score shadow benchmarks"
    VAL_VALIDATE = "Check valuation run"
    VAL_PUBLISH = "Activate experimental benchmarks"
    VAL_HISTORY = "View valuation version history"
    VAL_ROLLBACK = "Roll back experimental benchmarks"
    VAL_REFRESH = "Refresh active benchmarks"
    TX_ADJUST = "Adjust historical prices"
    ASSESSMENT_ANALYZE = "Run assessment analysis"


class JobStatus(StrEnum):
    """Recoverable local worker state."""

    RUNNING = "Running"
    SUCCEEDED = "Succeeded"
    FAILED = "Failed"
    INTERRUPTED = "Interrupted"


class OperationInfo(BaseModel):
    """Explain the effects and prerequisites of one allowlisted command."""

    command: tuple[str, ...]
    details: str
    network: bool = False
    database: bool = False
    writes_database: bool = False
    writes_files: bool = False


OPERATIONS = {
    Operation.VAL_AUDIT: OperationInfo(
        command=("valuations", "audit"),
        details="Count currently resolved estimates, reasons and stale listings by month using the public development projection.",
        writes_database=False,
    ),
    Operation.VAL_REGISTER: OperationInfo(
        command=("valuations", "register"),
        details="Verify the local research archive and record the immutable version, observed support and digest.",
        writes_database=True,
    ),
    Operation.VAL_BUILD_RANGES: OperationInfo(
        command=("valuations", "build-ranges"),
        details="Backcheck parcel-held-out ranges from the archived sheriff-linked sales. Coverage describes the inspected historical sample.",
        writes_database=False,
    ),
    Operation.VAL_PREDICT: OperationInfo(
        command=("valuations", "predict"),
        details="Score current sheriff-linked parcels in bounded batches. Results stay in a shadow run until explicitly switched.",
        writes_database=True,
    ),
    Operation.VAL_VALIDATE: OperationInfo(
        command=("valuations", "validate"),
        details="Check stored membership and numeric constraints. This technical check applies only to the experimental channel.",
        writes_database=True,
    ),
    Operation.VAL_PUBLISH: OperationInfo(
        command=("valuations", "publish"),
        details="Switch all experimental reads to the selected checked full-scope run in one transaction.",
        writes_database=True,
    ),
    Operation.VAL_HISTORY: OperationInfo(
        command=("valuations", "history"),
        details="List shadow and active runs with timestamps and technical check status from development.",
        writes_database=False,
    ),
    Operation.VAL_ROLLBACK: OperationInfo(
        command=("valuations", "rollback"),
        details="Reactivate a previously published run by ID. Old predictions and dated inputs are preserved.",
        writes_database=True,
    ),
    Operation.VAL_REFRESH: OperationInfo(
        command=("valuations", "refresh"),
        details="Refresh current published inputs and score changed or expired observations for the already active version.",
        writes_database=True,
    ),
    Operation.TX_ADJUST: OperationInfo(
        command=("transactions", "adjust-prices"),
        details="Adjust frozen eligible single-parcel prices using separate FHFA, Northeast CPI and Middle Atlantic CPI snapshots. Fresh runs download official indexes and read approved listing dates; archived inputs allow offline replay. Writes local reports only, preserving nominal prices and production classifications.",
        network=True,
        database=True,
        writes_files=True,
    ),
    Operation.TX_PREVIEW: OperationInfo(
        command=("transactions", "ingest", "--dry-run"),
        details="Validate the complete selected source, COPY to temporary staging and compare identities in a read-only planning transaction. Saves a local report; persistent tables and sequences are unchanged.",
        network=True,
        database=True,
        writes_files=True,
    ),
    Operation.TX_INGEST: OperationInfo(
        command=("transactions", "ingest"),
        details="Verify the complete archive, preserve observations and reconcile deed events under an advisory lock. Publishes atomically; retains earlier evidence. Requires the current database revision and explicit write confirmation.",
        network=True,
        database=True,
        writes_database=True,
        writes_files=True,
    ),
    Operation.TX_STATUS: OperationInfo(
        command=("transactions", "status"),
        details="Read source versions, event and parcel counts, provisional classifications and storage. Saves a timestamped JSON inventory.",
        database=True,
        writes_files=True,
    ),
    Operation.TX_VALIDATE: OperationInfo(
        command=("transactions", "validate"),
        details="Check observation counts, classification lineage, publication and parcel financial integrity. Expected uncertainty is separate from structural failures; no repairs are performed.",
        database=True,
        writes_files=True,
    ),
    Operation.DISCOVER: OperationInfo(
        command=("discover",),
        details="Read the county sale page and optionally WordPress. Returns discovered URLs. Chromium is needed for forced rendering.",
        network=True,
    ),
    Operation.DOWNLOAD: OperationInfo(
        command=("download",),
        details="Discover county PDFs, preserve originals by SHA-256, and register their metadata. Known bytes reuse the existing version.",
        network=True,
        database=True,
        writes_database=True,
        writes_files=True,
    ),
    Operation.INGEST: OperationInfo(
        command=("ingest",),
        details="Discover, archive and parse PDFs. Quality checks govern transactional publication. Failed revisions leave the existing published snapshot intact. Returns counts and diagnostics.",
        network=True,
        database=True,
        writes_database=True,
        writes_files=True,
    ),
    Operation.BACKFILL: OperationInfo(
        command=("backfill",),
        details="Use the county media archive and process reports whose printed auction dates match the selected year. Returns an ingestion report.",
        network=True,
        database=True,
        writes_database=True,
        writes_files=True,
    ),
    Operation.PARSE: OperationInfo(
        command=("parse",),
        details="Read one PDF inside the data directory and return extracted sales and findings. Tesseract is needed for eligible image-only pages.",
        writes_files=False,
    ),
    Operation.REPROCESS: OperationInfo(
        command=("reprocess",),
        details="Verify the archived bytes for a document ID, rerun extraction, then update the snapshot and findings only under the existing pipeline rules. Requires a local copy of the original.",
        database=True,
        writes_database=True,
        writes_files=True,
    ),
    Operation.VALIDATE: OperationInfo(
        command=("validate",),
        details="Check published PDF hashes, inspect open quarantine findings and run database integrity checks. A blocking finding yields a nonzero exit.",
        database=True,
        writes_files=True,
    ),
    Operation.PROFILE: OperationInfo(
        command=("profile",),
        details="Read stored and published snapshots in one read-only transaction and save their aggregate quality metrics as JSON.",
        database=True,
        writes_files=True,
    ),
    Operation.CHECK: OperationInfo(
        command=("db", "check"),
        details="Read PostgreSQL connectivity, schema ownership, privileges and Alembic state.",
        database=True,
    ),
    Operation.STATUS: OperationInfo(
        command=("db", "status"),
        details="Read revision and table or view record counts from the configured schema.",
        database=True,
    ),
    Operation.DB_VALIDATE: OperationInfo(
        command=("db", "validate"),
        details="Read referential integrity and current-view consistency. Reports issues without repairing records.",
        database=True,
    ),
    Operation.SQLITE_PREVIEW: OperationInfo(
        command=("db", "migrate-sqlite", "--dry-run"),
        details="Compare the local sheriff-sales.sqlite3 file with PostgreSQL. Reports conflicts and counts without importing rows. Requires the current schema and the local SQLite file.",
        database=True,
        writes_files=True,
    ),
    Operation.ASSESSMENT_DISCOVER: OperationInfo(
        command=("assessments", "discover"),
        details="Read the official WPRDC catalog and save resource metadata locally. Discovery transfers metadata only.",
        network=True,
        writes_files=True,
    ),
    Operation.ASSESSMENT_DOWNLOAD: OperationInfo(
        command=("assessments", "download"),
        details="Stream the selected WPRDC resource into the local archive, verify its size and reuse identical bytes by hash. The current CSV can require several hundred MB.",
        network=True,
        writes_files=True,
    ),
    Operation.ASSESSMENT_PROFILE: OperationInfo(
        command=("assessments", "profile"),
        details="Profile the latest archived snapshot in a local DuckDB copy and write versioned reports. If the archive is missing, fetch the current WPRDC export.",
        network=True,
        writes_files=True,
    ),
    Operation.ASSESSMENT_MATCH: OperationInfo(
        command=("assessments", "match-preview"),
        details="Compare local assessment rows with one read-only sheriff sale transaction. Save nonbinding candidates and diagnostics locally. Fetch the county CSV if the archive is missing.",
        network=True,
        database=True,
        writes_files=True,
    ),
    Operation.LOAD_PREVIEW: OperationInfo(
        command=("assessments", "ingest", "--dry-run"),
        details="Stream the archive to temporary staging and compare fingerprints with the selected database.",
        network=True,
        database=True,
        writes_database=False,
        writes_files=True,
    ),
    Operation.LOAD: OperationInfo(
        command=("assessments", "ingest"),
        details="Register the source, merge changes and publish the full reconciled county file.",
        network=True,
        database=True,
        writes_database=True,
        writes_files=True,
    ),
    Operation.LOAD_STATUS: OperationInfo(
        command=("assessments", "status"),
        details="Read source identity, counts, failed attempts and relation sizes.",
        network=False,
        database=True,
        writes_database=False,
        writes_files=True,
    ),
    Operation.LOAD_VALIDATE: OperationInfo(
        command=("assessments", "validate"),
        details="Check published membership, interval coverage and audit consistency.",
        network=False,
        database=True,
        writes_database=False,
        writes_files=True,
    ),
    Operation.LINK_PREVIEW: OperationInfo(
        command=("assessments", "match", "--dry-run"),
        details="Compare sheriff occurrences with the current county publication and report proposed decisions.",
        network=False,
        database=True,
        writes_database=False,
        writes_files=True,
    ),
    Operation.COMPARE_RULES: OperationInfo(
        command=("assessments", "compare-rules"),
        details="Compare every original occurrence in a read-only snapshot. Save local CSV and JSON evidence for review.",
        database=True,
        writes_files=True,
    ),
    Operation.LINK: OperationInfo(
        command=("assessments", "match"),
        details="Persist new or changed decisions and append audit evidence.",
        network=False,
        database=True,
        writes_database=True,
        writes_files=True,
    ),
    Operation.LINK_UNRESOLVED: OperationInfo(
        command=("assessments", "match", "--unmatched-only"),
        details="Recheck unresolved identifiers against the published county source.",
        network=False,
        database=True,
        writes_database=True,
        writes_files=True,
    ),
    Operation.LINK_RECHECK: OperationInfo(
        command=("assessments", "match", "--reevaluate"),
        details="Compare existing approvals and manual decisions with current county evidence.",
        network=False,
        database=True,
        writes_database=True,
        writes_files=True,
    ),
    Operation.COVERAGE: OperationInfo(
        command=("assessments", "enrichment-report"),
        details="Write JSON and CSV coverage for active upcoming properties.",
        network=False,
        database=True,
        writes_database=False,
        writes_files=True,
    ),
    Operation.TRANSACTIONS: OperationInfo(
        command=("transactions", "analyze"),
        details="Analyze cached county sales or archive missing releases, compare one read-only PostgreSQL snapshot, and write versioned local reports.",
        network=True,
        database=True,
        writes_files=True,
    ),
    Operation.ASSESSMENT_ANALYZE: OperationInfo(
        command=("assessments", "analyze"),
        details="Refresh the WPRDC archive, profile the snapshot, compare sheriff sale properties in a read-only transaction and save consolidated local results.",
        network=True,
        database=True,
        writes_files=True,
    ),
}


class JobError(RuntimeError):
    """An actionable local job or file validation error."""


def contained_file(root: Path, path: Path, suffix: str = ".pdf") -> Path:
    """Resolve a file and reject traversal, links outside the data root, and wrong types."""
    root = root.resolve()
    resolved = (root / path).resolve()
    if not resolved.is_relative_to(root) or resolved.suffix.lower() != suffix:
        raise JobError(f"Choose a {suffix} file inside the configured data directory.")
    if not resolved.is_file():
        raise JobError("The file is unavailable in the local data directory.")
    return resolved


class JobRequest(BaseModel):
    """Validated operation arguments with a fixed CLI mapping."""

    operation: Operation
    data_dir: Path
    browser: BrowserMode = BrowserMode.AUTO
    ocr: bool = True
    archive: bool = False
    year: int | None = Field(default=None, ge=1900, lt=2200)
    document_id: int | None = Field(default=None, gt=0)
    pdf_path: Path | None = None
    transaction_path: Path | None = None
    expected_records: int | None = Field(default=None, gt=0)
    resource_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_-]{1,80}$")
    market_evidence: Path | None = None
    index_archive: Path | None = None
    listing_evidence: Path | None = None
    reference_quarter: str | None = Field(default=None, pattern=r"^\d{4}Q[1-4]$")
    valuation_run: UUID | None = None
    price_skip_db: bool = False

    @model_validator(mode="after")
    def prerequisites(self) -> "JobRequest":
        """Require arguments only for operations that consume them."""
        if self.operation == Operation.BACKFILL and self.year is None:
            raise ValueError("Select a historical auction year.")
        if self.operation == Operation.REPROCESS and self.document_id is None:
            raise ValueError("Enter the source document ID.")
        if self.operation == Operation.PARSE and self.pdf_path is None:
            raise ValueError("Select a PDF in the data directory.")
        if self.operation == Operation.TX_ADJUST and self.market_evidence is None:
            raise ValueError("Select a frozen Phase 3.4 market report.")
        return self

    def arguments(self) -> list[str]:
        """Build fixed-position CLI arguments without a command shell."""
        tail = list(OPERATIONS[self.operation].command)
        if tail[0] == "valuations":
            if tail[1] in {"rollback", "publish", "validate"}:
                if self.valuation_run is None:
                    raise JobError("Choose a run ID from version history.")
                tail.extend(("--run-id", str(self.valuation_run)))
            return tail
        if self.operation == Operation.TX_ADJUST:
            for flag, path, marker in (
                ("--evidence", self.market_evidence, "summary.json"),
                ("--indexes", self.index_archive, "manifest.json"),
                ("--listing-evidence", self.listing_evidence, "manifest.json"),
            ):
                if path is not None:
                    tail.extend(
                        (
                            flag,
                            str(
                                contained_file(
                                    self.data_dir, path / marker, ".json"
                                ).parent
                            ),
                        )
                    )
            if self.reference_quarter:
                tail.extend(("--reference-quarter", self.reference_quarter))
            if self.price_skip_db:
                tail.append("--skip-db")
        if self.operation == Operation.BACKFILL:
            tail.extend(("--year", str(self.year)))
        if self.operation == Operation.REPROCESS:
            tail.extend(("--document-id", str(self.document_id)))
        if self.operation == Operation.PARSE and self.pdf_path is not None:
            tail.extend(("--file", str(contained_file(self.data_dir, self.pdf_path))))
        if self.operation == Operation.ASSESSMENT_DOWNLOAD and self.resource_id:
            tail.extend(("--resource-id", self.resource_id))
        if self.operation in (Operation.TX_PREVIEW, Operation.TX_INGEST):
            if self.transaction_path is not None:
                suffix = self.transaction_path.suffix.lower()
                if suffix not in (".csv", ".gz", ".zip"):
                    raise JobError("Select a CSV, gzip or ZIP transaction archive.")
                tail.extend(
                    (
                        "--file",
                        str(
                            contained_file(self.data_dir, self.transaction_path, suffix)
                        ),
                    )
                )
            if self.expected_records is not None:
                tail.extend(("--expected-records", str(self.expected_records)))
        return [
            "--data-dir",
            str(self.data_dir.resolve()),
            "--browser",
            self.browser.value,
            "--ocr" if self.ocr else "--no-ocr",
            "--archive" if self.archive else "--no-archive",
            *tail,
        ]

    def command_display(self) -> str:
        """Render a PowerShell-safe reference command for the developer."""
        args = ["uv", "run", "sheriff-pipeline", *self.arguments()]
        return " ".join(
            arg
            if re.fullmatch(r"[\w./:-]+", arg)
            else "'" + arg.replace("'", "''") + "'"
            for arg in args
        )


class JobState(BaseModel):
    """Job metadata recoverable across Streamlit restarts."""

    id: UUID
    request: JobRequest
    target: str
    started_at: datetime
    status: JobStatus = JobStatus.RUNNING
    pid: int | None = None
    process_created: float | None = None
    finished_at: datetime | None = None
    exit_code: int | None = None


def redact(message: str, settings: Settings) -> str:
    """Remove PostgreSQL URLs and configured raw or encoded password strings."""
    message = re.sub(
        r"(?i)postgres(?:ql)?(?:\+[\w-]+)?://[^\s\"'<>]+",
        "[database URL redacted]",
        message,
    )
    try:
        password = settings.database_url().password
    except ValueError:
        password = None
    if password:
        for secret in sorted(
            {password, quote(password, safe=""), quote_plus(password)},
            key=len,
            reverse=True,
        ):
            message = message.replace(secret, "[redacted]")
    return message


def valuation_target() -> str:
    """Identify the operator's separate publication connection without credentials."""
    from sqlalchemy.engine import make_url
    from sqlalchemy.exc import ArgumentError

    try:
        url = make_url(os.environ.get("VALUATION_DATABASE_URL", ""))
    except ArgumentError:
        return "unconfigured development valuation database"
    return f"{url.host}:{url.port or 5432}/{url.database}"


def database_target(settings: Settings) -> str:
    """Name the selected database and schema without endpoint credentials."""
    return f"{settings.database_url().database} / {settings.database_schema()}"


def save_state(directory: Path, state: JobState) -> None:
    """Atomically replace one job state file."""
    temporary = directory / f"{uuid4().hex}.tmp"
    temporary.write_text(state.model_dump_json(indent=2), encoding="utf-8")
    temporary.replace(directory / "state.json")


def read_state(directory: Path) -> JobState:
    """Read one persisted job."""
    return JobState.model_validate_json((directory / "state.json").read_bytes())


def worker_process(state: JobState) -> psutil.Process | None:
    """Verify both PID and birth time before trusting a recovered worker."""
    if state.pid is None or state.process_created is None:
        return None
    try:
        process = psutil.Process(state.pid)
        if (
            abs(process.create_time() - state.process_created) < 0.1
            and process.is_running()
        ):
            return process
    except psutil.Error:
        return None
    return None


def memory_bytes(state: JobState) -> int | None:
    """Sum current worker and child process RSS when available."""
    worker = worker_process(state)
    if worker is None:
        return None
    try:
        return sum(
            process.memory_info().rss
            for process in [worker, *worker.children(recursive=True)]
        )
    except psutil.Error:
        return None


class JobManager:
    """Serialize starts globally per data directory and recover unfinished jobs."""

    def __init__(self, data_dir: Path) -> None:
        """Locate the job store inside the configured local storage."""
        root = data_dir.resolve()
        self.root: Path = (root / "admin-jobs").resolve()
        if not self.root.is_relative_to(root):
            raise JobError(
                "The job directory must stay inside the configured data directory."
            )

    def directory(self, job_id: UUID) -> Path:
        """Return the directory for a validated, non-traversable job identity."""
        return self.root / job_id.hex

    def recent(self, limit: int | None = 15) -> list[JobState]:
        """Read recent persisted jobs and recognize missing or reused worker PIDs."""
        if not self.root.is_dir():
            return []
        states = sorted(
            self.root.glob("*/state.json"),
            key=lambda path: path.stat().st_mtime,
            reverse=True,
        )
        jobs: list[JobState] = []
        for path in states[:limit]:
            try:
                state = read_state(path.parent)
            except (OSError, ValueError):
                continue
            if state.status == JobStatus.RUNNING and worker_process(state) is None:
                # Re-read after checking the PID in case the worker just committed its result.
                state = read_state(path.parent)
                if state.status == JobStatus.RUNNING and worker_process(state) is None:
                    state = state.model_copy(update={"status": JobStatus.INTERRUPTED})
            jobs.append(state)
        return jobs

    def start(
        self, request: JobRequest, settings: Settings, *, confirmed: bool = False
    ) -> JobState:
        """Validate the requested action and start a session-independent worker."""
        if (
            request.data_dir.resolve() != settings.data_dir.resolve()
            or self.root.parent != request.data_dir.resolve()
        ):
            raise JobError("Select the data directory configured for this dashboard.")
        request.arguments()
        info = OPERATIONS[request.operation]
        if info.writes_database and not confirmed:
            raise JobError(
                "Confirm the target database before starting this operation."
            )
        target = database_target(settings) if info.database else "Local pipeline"
        if info.command[0] == "valuations":
            target = valuation_target()
        self.root.mkdir(parents=True, exist_ok=True)
        with FileLock(self.root / "launch.lock", timeout=3):
            if any(
                state.status == JobStatus.RUNNING for state in self.recent(limit=None)
            ):
                raise JobError(
                    "A local job is already running. Open Pipeline to follow it."
                )
            state = JobState(
                id=uuid4(), request=request, target=target, started_at=datetime.now(UTC)
            )
            directory = self.directory(state.id)
            directory.mkdir()
            env = dict(os.environ)
            env["PYTHONUTF8"] = "1"
            env["SHERIFF_ADMIN_PROGRESS"] = "1"
            if info.database:
                if settings.postgres_url is None:
                    raise JobError(
                        "Configure the database connection before running this operation."
                    )
                env["POSTGRES_URL"] = settings.postgres_url.get_secret_value()
                env["POSTGRES_SCHEMA"] = settings.database_schema()
            args = [sys.executable, "-m", "admin.worker", str(directory)]
            try:
                process = subprocess.Popen(
                    args,
                    cwd=Path(__file__).resolve().parents[1],
                    env=env,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
                    start_new_session=os.name != "nt",
                )
                state.pid = process.pid
                state.process_created = psutil.Process(process.pid).create_time()
                save_state(directory, state)
            except (OSError, psutil.Error):
                state.status = JobStatus.FAILED
                state.finished_at = datetime.now(UTC)
                save_state(directory, state)
                raise JobError(
                    "The local worker could not start. Check the Python environment and job directory."
                ) from None
            return state


def log_tail(directory: Path, limit: int = 14_000) -> str:
    """Read a bounded tail of the already-redacted worker log."""
    try:
        with (directory / "job.log").open("rb") as log:
            log.seek(max(0, log.seek(0, os.SEEK_END) - limit))
            return log.read(limit).decode("utf-8", errors="replace")
    except OSError:
        return ""


def shell_reference(command: tuple[str, ...]) -> str:
    """Show a fixed CLI reference in documentation."""
    return shlex.join(("uv", "run", "sheriff-pipeline", *command))
