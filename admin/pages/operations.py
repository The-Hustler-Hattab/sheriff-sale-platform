"""Pipeline execution, monitoring, and read-only database administration."""

import json
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

import streamlit as st

from admin.jobs import (
    OPERATIONS,
    JobRequest,
    JobStatus,
    Operation,
    log_tail,
    memory_bytes,
    shell_reference,
)
from admin.ui import Context, action, introduction, inventory, table
from sheriff_pipeline.discovery import BrowserMode

PIPELINE_STAGES = (
    (
        "Discovery",
        "The county sale page and optional WordPress media listing provide candidate report URLs. Source availability and rendered markup can affect coverage.",
    ),
    (
        "Download",
        "HTTP responses are read as PDF bytes, checked, and hashed. Retries can reuse an already known document version.",
    ),
    (
        "Archive",
        "The PDF is stored locally with a SHA-256 reference. A missing archive or corrupt hash prevents reprocessing.",
    ),
    (
        "Extraction",
        "PDF coordinates identify sale and property fields. Tesseract can read eligible image-only pages when enabled.",
    ),
    (
        "Transformation",
        "Dates, bid amounts and statuses become typed values. Raw statuses and parcel text preserve source meaning.",
    ),
    (
        "Validation",
        "The pipeline checks record boundaries, page counts and evidence of source omissions. Findings hold the original source context.",
    ),
    (
        "Publication",
        "PostgreSQL stores a valid snapshot and updates the current-sale view. A failure leaves an existing valid snapshot visible.",
    ),
    (
        "Reporting",
        "The command returns counters, diagnostics, elapsed time, and peak process memory when provided. Reports can be inspected independently of the UI.",
    ),
)

PIPELINE_DIAGRAM = """
digraph {
  rankdir=LR; graph [bgcolor=transparent];
  node [shape=box, style="rounded,filled", fillcolor="#e9f3fc", fontcolor="#182e49", color="#8ca7bc"];
  edge [color="#7796ae"];
  Discovery -> Download -> Archive -> Extraction -> Transformation -> Validation -> Publication -> Reporting;
  Validation -> Quarantine [label="findings"];
  Quarantine [fillcolor="#fff0d7"];
}
"""


def pipeline_page(context: Context) -> None:
    """Offer the normal CLI operations with an independent execution monitor."""
    introduction(
        context,
        "Pipeline operations",
        "Run the existing ingestion commands and follow their output while continuing to browse the dashboard.",
        "Each button starts a separate local process with fixed, validated CLI arguments. Job state and redacted output live in admin-jobs under the selected data directory. The local lock serializes job starts and ingestion operations also use the PostgreSQL advisory lock.",
    )
    st.graphviz_chart(PIPELINE_DIAGRAM, width="stretch")
    with st.expander("Pipeline stage guide", expanded=False):
        for title, explanation in PIPELINE_STAGES:
            st.markdown(f"**{title}** · {explanation}")
    controls, monitor = st.tabs(["Run a command", "Execution monitor"])
    with controls:
        selected = st.selectbox(
            "Operation",
            list(Operation)[:8]
            + [op for op in Operation if OPERATIONS[op].command[0] == "valuations"],
            help="Select an existing pipeline operation to see its effects and required options.",
        )
        _controls(context, selected)
    with monitor:
        monitor_jobs(context)


def _controls(context: Context, operation: Operation) -> None:
    if OPERATIONS[operation].command[0] == "valuations":
        st.caption(
            "Reads the separately configured development publication. The execution monitor shows the command output, completion time and failures."
        )
        identity = None
        if operation in {
            Operation.VAL_VALIDATE,
            Operation.VAL_PUBLISH,
            Operation.VAL_ROLLBACK,
        }:
            raw = st.text_input(
                "Valuation run ID",
                help="Copy the UUID from View valuation version history. Activation requires a technically checked full-scope run.",
            )
            try:
                identity = UUID(raw)
            except ValueError:
                st.info("Enter a complete valuation run UUID.")
                return
        action(
            context,
            JobRequest(
                operation=operation, data_dir=context.data_dir, valuation_run=identity
            ),
            key=f"benchmark-{operation.name}",
        )
        return
    browser = context.settings.browser
    ocr = context.settings.ocr
    archive = context.settings.include_archive
    st.caption(f"Local data directory · {context.data_dir}")
    if operation in {
        Operation.DISCOVER,
        Operation.DOWNLOAD,
        Operation.INGEST,
        Operation.BACKFILL,
    }:
        values = list(BrowserMode)
        browser = st.selectbox(
            "Browser mode",
            values,
            index=values.index(browser),
            help="Auto uses Chromium only when the static page does not provide links.",
        )
        archive = st.toggle(
            "Include historical archive",
            value=archive or operation == Operation.BACKFILL,
            disabled=operation == Operation.BACKFILL,
            help="Include the county WordPress media archive when the operation supports it.",
        )
    if operation in {
        Operation.INGEST,
        Operation.PARSE,
        Operation.BACKFILL,
        Operation.REPROCESS,
    }:
        ocr = st.toggle(
            "Allow OCR", value=ocr, help="Use Tesseract for eligible image-only pages."
        )
    year = None
    document = None
    pdf = None
    if operation == Operation.BACKFILL:
        year = int(
            st.number_input(
                "Auction year",
                min_value=1900,
                max_value=2199,
                value=datetime.now().year,
                help="Process results whose printed auction date is in this year.",
            )
        )
    if operation == Operation.REPROCESS:
        document = int(
            st.number_input(
                "Source document ID",
                min_value=1,
                max_value=2**53 - 1,
                step=1,
                help="Find this identifier in Document Explorer. The archived bytes must be available locally.",
            )
        )
    if operation == Operation.PARSE:
        pdf_input = st.text_input(
            "Local PDF path",
            placeholder="raw/sheriff-sales/…/original.pdf",
            help="A path relative to the configured data directory, or an absolute path inside it.",
        )
        if not pdf_input.strip():
            st.info(OPERATIONS[operation].details)
            return
        pdf = Path(pdf_input)
    action(
        context,
        JobRequest(
            operation=operation,
            data_dir=context.data_dir,
            browser=browser,
            ocr=ocr,
            archive=archive,
            year=year,
            document_id=document,
            pdf_path=pdf,
        ),
        key=f"pipeline-{operation.name}",
    )


@st.fragment(run_every="2s")
def monitor_jobs(context: Context) -> None:
    """Poll a small local state/log window independently of the main page."""
    states = context.jobs.recent()
    if not states:
        st.info("No local executions yet. Select a command to start one.")
        return
    jobs = {str(job.id): job for job in states}
    chosen = st.selectbox(
        "Execution",
        list(jobs),
        format_func=lambda item: (
            f"{jobs[item].request.operation} · {jobs[item].status} · {item[:8]}"
        ),
        help="Shows the most recent 15 locally recorded executions.",
    )
    job = jobs[chosen]
    directory = context.jobs.directory(job.id)
    log = log_tail(directory)
    stage = next(
        (
            line.removeprefix("[stage] ")
            for line in reversed(log.splitlines())
            if line.startswith("[stage] ")
        ),
        "Running the selected CLI command",
    )
    st.caption(f"Execution ID · {job.id} | Target · {job.target}")
    start = job.started_at.astimezone()
    if job.status == JobStatus.RUNNING:
        st.status(stage, state="running")
    elif job.status == JobStatus.SUCCEEDED:
        st.success("Succeeded")
    elif job.status == JobStatus.INTERRUPTED:
        st.warning(
            "Interrupted · the worker is no longer running and no completion result was recorded."
        )
    else:
        st.error(
            f"Failed · exit code {job.exit_code if job.exit_code is not None else 'unavailable'}. Review the log and final report."
        )
    reference = job.finished_at or (
        datetime.now(UTC) if job.status == JobStatus.RUNNING else None
    )
    elapsed = (
        f"{(reference - job.started_at).total_seconds():.1f} s"
        if reference is not None
        else "Unavailable"
    )
    rss = memory_bytes(job)
    for column, title, value, help_text in zip(
        st.columns(3),
        ("Started", "Elapsed", "Live memory"),
        (
            start.strftime("%Y-%m-%d %H:%M:%S %Z"),
            elapsed,
            f"{rss / 1024**2:,.1f} MiB" if rss is not None else "Unavailable",
        ),
        (
            "Local time recorded when the worker was launched.",
            "Wall-clock duration from launch to completion or the current poll.",
            "Sampled resident memory of the worker and its children while running.",
        ),
        strict=True,
    ):
        column.metric(title, value, help=help_text)
    st.markdown("**Execution log**")
    if log:
        st.code(log[-6000:], language=None)
    else:
        st.caption(
            "Waiting for CLI output. Some commands only emit their final result."
        )
    artifact = directory / "result.json"
    if artifact.is_file():
        result = json.loads(artifact.read_text(encoding="utf-8"))
        if isinstance(result, dict):
            summary = (
                ("documents_processed", "Documents processed"),
                ("records_successfully_extracted", "Records extracted"),
                ("records_inserted", "Records inserted"),
                ("records_updated", "Records updated"),
                ("documents_failed", "Document failures"),
            )
            available = [
                (key, title) for key, title in summary if type(result.get(key)) is int
            ]
            if available:
                for column, (key, title) in zip(
                    st.columns(len(available)), available, strict=True
                ):
                    column.metric(
                        title,
                        result[key],
                        help="Actual total reported by the completed CLI execution.",
                    )
            with st.expander("Final execution report"):
                st.json(result, expanded=False)
                st.download_button(
                    "Download final JSON",
                    artifact.read_bytes(),
                    file_name=f"{job.id}.json",
                    mime="application/json",
                )


def database_page(context: Context) -> None:
    """Display schema facts and expose only read-only administrative commands."""
    introduction(
        context,
        "Database administration",
        "Inspect the connected PostgreSQL schema, release state, tables, views and indexes.",
        "The PostgreSQL catalog reports schema ownership, privileges, indexes and foreign keys. Counts are exact at query time. Table sizes include indexes and auxiliary storage. Views have no standalone storage size. Alembic controls structure through the CLI.",
    )
    source, relations, structure = inventory(context)
    from admin.pages.transaction_database import overview as transaction_overview

    transaction_overview(context)
    st.success("PostgreSQL connected")
    keys = (
        "database",
        "version",
        "schema",
        "owner",
        "can_use",
        "can_create",
        "revision",
        "latest",
        "pending",
    )
    table(
        context,
        [{key: source.get(key) for key in keys}],
        source="PostgreSQL catalog · Alembic",
        key="db-meta",
        filters="Connected database and configured schema only.",
    )
    st.subheader("Assessment database overview")
    counts = {str(row["relation"]): row["rows"] for row in relations}
    if "properties" not in counts:
        st.info("Assessment tables become available after the Phase 2.2 CLI upgrade.")
    else:
        if not counts["properties"]:
            st.info(
                "The assessment schema is ready. Phase 2.3 will populate county parcels and assessments."
            )
        overview = [
            {"Measure": label, "Value": str(value), "Meaning": meaning}
            for label, value, meaning in (
                (
                    "Canonical properties",
                    counts["properties"],
                    "Known county parcel identities, including inactive parcels.",
                ),
                (
                    "Current assessments",
                    counts["current_property_assessments"],
                    "Active parcels present in the published county file.",
                ),
                (
                    "Historical versions",
                    counts["property_assessments"],
                    "All stored change intervals, including open intervals.",
                ),
                (
                    "Assessment sources",
                    counts["assessment_source_documents"],
                    "Distinct archived resource versions.",
                ),
                (
                    "Approved matches",
                    source.get("approved"),
                    "Attached sheriff occurrences with an approved parcel.",
                ),
                (
                    "Unmatched",
                    source.get("unmatched"),
                    "Identifier occurrences evaluated without a match.",
                ),
                (
                    "Ambiguous",
                    source.get("ambiguous"),
                    "Occurrences with competing candidates.",
                ),
                (
                    "Pending review",
                    counts["parcel_matches_requiring_review"],
                    "All occurrences included by the review queue.",
                ),
                (
                    "Published source",
                    source.get("publication") or "None published",
                    "Filename selected for current county observations.",
                ),
            )
        ]
        st.dataframe(
            overview,
            hide_index=True,
            alt="Assessment counts, publication and the meaning of each measure",
        )
    st.subheader("Application objects")
    table(
        context,
        relations,
        source="PostgreSQL catalog · application relations",
        key="db-objects",
        filters="Lists owned application tables and the published view when present. Bytes include PostgreSQL indexes.",
    )
    table(
        context,
        structure,
        source="PostgreSQL catalog · indexes and foreign keys",
        key="db-structure",
    )
    st.subheader("Read-only operations")
    selected = st.selectbox(
        "Database operation",
        [
            Operation.CHECK,
            Operation.STATUS,
            Operation.DB_VALIDATE,
            Operation.SQLITE_PREVIEW,
        ],
        help="Choose a structural check or compare a legacy SQLite file without writing database rows.",
    )
    action(
        context,
        JobRequest(operation=selected, data_dir=context.data_dir),
        key=f"db-{selected.name}",
    )
    with st.expander("Structural CLI reference", expanded=context.learning):
        st.code(shell_reference(("db", "upgrade")), language="powershell")
        st.caption(
            "The CLI applies schema migrations when explicitly invoked. Review revision and database target first."
        )
