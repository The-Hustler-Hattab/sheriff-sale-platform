"""Architecture, glossary, walkthrough, and local diagnostics."""

import importlib.metadata
import shutil
import sys
from pathlib import Path

import streamlit as st
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright

from admin.jobs import OPERATIONS, shell_reference
from admin.pages.explorers import sale_details
from admin.pages.operations import PIPELINE_DIAGRAM
from admin.queries import Entity, Filters, Scope
from admin.ui import (
    REPO,
    Context,
    introduction,
    list_page,
    related,
    select_record,
    table,
)
from sheriff_pipeline.parsing import PARSER_VERSION

STYLE = """rankdir=LR; graph [bgcolor=transparent];
  node [shape=box, style="rounded,filled", fillcolor="#e9f3fc", fontcolor="#182e49", color="#8ca7bc"];
  edge [color="#7796ae"];"""
ARCHITECTURE = (
    "digraph {"
    + STYLE
    + """
  "County PDF source" -> "Ingestion CLI";
  "Local Streamlit" -> "Ingestion CLI" [label="explicit local job"];
  "Kubernetes CronJob" -> "Ingestion CLI" [label="scheduled batch"];
  "Ingestion CLI" -> "Archived PDFs and reports";
  "Ingestion CLI" -> "PostgreSQL";
  "PostgreSQL" -> "Local Streamlit" [label="read-only queries"];
}"""
)
RELATIONSHIPS = (
    "digraph {"
    + STYLE
    + """
  source_documents -> sale_records [label="source_document_id"];
  source_documents -> quarantine_records [label="source_document_id"];
  sale_records -> sale_properties [label="sale_record_id"];
  sale_records -> current_sale_records [label="current publication"];
  sale_properties -> sale_property_parcels -> parcel_match_history;
  properties -> sale_property_parcels;
  assessment_source_documents -> assessment_observations;
  properties -> assessment_observations;
  assessment_source_documents -> property_assessments;
  properties -> property_assessments -> current_property_assessments;
  quarantine_records [fillcolor="#fff0d7"];
}"""
)
VERSIONING = (
    "digraph {"
    + STYLE
    + """
  "Source URL" -> "SHA-256 comparison";
  "SHA-256 comparison" -> "Reuse known version" [label="same bytes"];
  "SHA-256 comparison" -> "Validate new version" [label="different bytes"];
  "Validate new version" -> "Publish new snapshot" [label="passes"];
  "Validate new version" -> "Keep previous publication" [label="blocking finding"];
  "Keep previous publication" -> "Quarantine evidence";
  "Publish new snapshot" -> "Retain earlier snapshots";
}"""
)

GLOSSARY = {
    "ETL": "Extract fields from the county PDF, transform them into predictable types, and load valid rows into PostgreSQL.",
    "Data ingestion": "Acquiring and recording source data. This pipeline downloads files and registers their versions.",
    "Data pipeline": "A sequence of stages from county report discovery through publication and reporting.",
    "Source document": "One archived version of a report at an official source URL.",
    "PDF parsing": "Reading text and positions inside a PDF to recover fields, sale blocks, and page references.",
    "OCR": "Optical character recognition. Tesseract reads text from eligible image-only pages.",
    "SHA-256": "A byte fingerprint used to identify archived PDF versions and verify their integrity.",
    "Deduplication": "Avoiding repeated storage of the same logical item. One source URL and content hash identify a document version.",
    "Idempotency": "Repeating an operation against the same input converges on the same stored result instead of creating duplicates.",
    "Historical snapshot": "Sale and property rows recorded under one preserved source version.",
    "Current snapshot": "The selected published version for a report group. Sales can be from older auctions.",
    "Data lineage": "The path from a sale row to its document ID, archived PDF, and original page.",
    "Quarantine": "Recorded evidence of a parser, validation, source omission, or document issue.",
    "Blocking finding": "An issue that prevents that attempted snapshot from publishing.",
    "Nonblocking finding": "A warning that can accompany a published snapshot, such as confirmed blank property cells.",
    "Foreign key": "A database reference to another row, such as a property's sale record ID.",
    "Primary key": "A stable unique row ID in a database table.",
    "Database schema": "A namespace grouping application tables and views inside PostgreSQL.",
    "Alembic migration": "A version-controlled database structure change recorded by a revision.",
    "Parcel ID": "A raw tax parcel identifier as printed. A property row can contain several.",
    "Sale number": "The sheriff's printed identifier. It can predate the reported auction.",
    "Court case number": "The docket identifier printed in the sale record.",
    "Cost and tax bid": "A bid amount printed by the sheriff, separate from sale price and valuation.",
    "Sale price": "The reported sale amount when the source supplies an outcome.",
    "Postponement": "A sale deferred from one auction. The report may identify a new date.",
    "Sheriff sale status": "The reported outcome or state, normalized to a known label while preserving original text.",
}


def architecture_page(context: Context) -> None:
    """Explain components, versioning, and the lineage of an actual sale."""
    introduction(
        context,
        "Architecture & lineage",
        "Follow the path from the county PDF to its published PostgreSQL record.",
        "The local dashboard and scheduled batch jobs share the same CLI. PostgreSQL stores versions and extracted rows. Original bytes stay on the storage selected for each execution. Page references connect a sale to its source evidence.",
        database=False,
    )
    tabs = st.tabs(
        ["System", "Ingestion", "Relationships", "Versioning", "Trace a sale"]
    )
    notes = (
        "The local UI reads PostgreSQL and can launch a separate CLI worker. Kubernetes invokes the CLI on schedule.",
        "The pipeline discovers and archives originals before parsing. Blocking findings prevent invalid publication.",
        "Sales and findings reference a source document. Properties reference an exact sale row. The view selects sales from published reports.",
        "SHA-256 distinguishes preserved versions. A qualifying valid snapshot publishes and earlier snapshots remain available.",
    )
    for tab, diagram, description in zip(
        tabs[:4],
        (ARCHITECTURE, PIPELINE_DIAGRAM, RELATIONSHIPS, VERSIONING),
        notes,
        strict=True,
    ):
        with tab:
            st.caption(description)
            st.graphviz_chart(diagram, width="stretch")
    with (
        tabs[2],
        st.expander(
            "How parcels and assessment history work", expanded=context.learning
        ),
    ):
        st.markdown(
            "A sheriff property is a location printed in one sale. A single sale can include several county parcels. Each canonical property identifies a county parcel by its complete text ID, preserving leading zeros and letters. Ambiguous candidates need a reviewer before their characteristics can appear on a sale."
        )
        st.markdown(
            "Slowly changing dimension Type 2 keeps a dated version when reported attributes change. For example, three bedrooms in January and February share a fingerprint and one version. Four in March opens a new version. Each file keeps its own membership evidence."
        )
        st.markdown(
            "Every matching decision records the earlier and later disposition, actor and evidence. County assessments describe tax or base-year values. Estimating a market price requires separate transaction evidence."
        )
    with tabs[4]:
        st.caption(f"Database target · {context.target()}")
        search = st.text_input(
            "Find a sale to trace",
            help="Partial search on printed sale or court case number, up to 25 matches.",
        )
        if not search.strip():
            st.info(
                "Enter a sale number or court case to follow the stored document and page references."
            )
            return
        page = list_page(
            context, Entity.SALES, Filters(scope=Scope.HISTORY, search=search)
        )
        table(
            context,
            page.rows,
            source="sale_records · source_documents",
            key="lineage-search",
            total=page.total,
            columns=(
                "id",
                "sale_number",
                "case_number",
                "sale_date",
                "source_document_id",
                "source_page_number",
                "is_current",
            ),
            filters="All stored sale snapshots matching the printed identifiers.",
        )
        picked = select_record(
            context, page.rows, "Choose the sale row to trace", key="lineage-sale"
        )
        if picked:
            if sources := related(context, "document", picked):
                table(
                    context,
                    sources,
                    source="source_documents",
                    key="lineage-document",
                    columns=(
                        "id",
                        "source_url",
                        "content_hash",
                        "storage_path",
                        "document_type",
                        "parser_version",
                        "is_current",
                    ),
                )
            sale_details(context, picked)


WALKTHROUGH = (
    (
        "Verify the connection",
        "Open Database and check the schema name, Alembic revision and permissions before processing.",
        "/database",
    ),
    (
        "Discover reports",
        "In Pipeline choose Discover documents. Read the discovered URLs in the monitor.",
        "/pipeline",
    ),
    (
        "Download documents",
        "In Pipeline choose Download documents. Review the target and confirm the changes.",
        "/pipeline",
    ),
    (
        "Run ingestion",
        "Run ingestion and wait for the final report. Investigate failed documents in Quarantine.",
        "/pipeline",
    ),
    (
        "Inspect extracted records",
        "Choose an archived PDF and compare the original page with its extracted rows.",
        "/documents",
    ),
    (
        "Review quality",
        "Compare completeness within published and historical snapshots.",
        "/data-quality",
    ),
    (
        "Investigate quarantine",
        "Filter open findings and inspect the payload and original page.",
        "/quarantine",
    ),
    (
        "Validate",
        "In Pipeline choose Validate data to audit published originals and integrity.",
        "/pipeline",
    ),
)
GUIDES = {
    "readme": "README.md",
    "schema": "docs/database-schema.md",
    "assessment architecture": "docs/assessment-database-architecture.md",
    "assessment history": "docs/assessment-history-strategy.md",
    "parcel decisions": "docs/parcel-matching-data-model.md",
    "dashboard": "docs/admin-dashboard.md",
}


def documentation_page(context: Context) -> None:
    """Provide a read-only walkthrough, glossary, and repository references."""
    introduction(
        context,
        "Documentation",
        "Learn the platform with a guided first ingestion, command references and a searchable glossary.",
        "The walkthrough links to the pages that perform each step. Opening instructions leaves execution up to you. The reference guides are read from their maintained local source files.",
        database=False,
    )
    guide = st.query_params.get("guide")
    tab_walk, tab_glossary, tab_ref, tab_help = st.tabs(
        ["My First Ingestion", "Glossary", "Reference", "Troubleshooting"],
        default="Reference" if guide in GUIDES else "My First Ingestion",
    )
    with tab_walk:
        steps = [title for title, _, _ in WALKTHROUGH]
        selected = st.selectbox(
            "Walkthrough step",
            steps,
            help="Select a step to see instructions and the relevant page.",
        )
        for index, (title, task, path) in enumerate(WALKTHROUGH, start=1):
            if selected == title:
                st.subheader(f"Step {index} · {title}")
                st.markdown(task)
                st.link_button(f"Open {title.lower()}", path)
                break
    with tab_glossary:
        query = (
            st.text_input(
                "Search terminology", help="Match glossary terms or their definitions."
            )
            .strip()
            .casefold()
        )
        entries = [
            (term, definition)
            for term, definition in GLOSSARY.items()
            if query in f"{term} {definition}".casefold()
        ]
        if not entries:
            st.info("No glossary terms match this search.")
        for term, definition in entries:
            st.markdown(f"**{term}** · {definition}")
    with tab_ref:
        guide_keys = list(GUIDES)
        selected_guide = st.selectbox(
            "Repository guide",
            guide_keys,
            index=guide_keys.index(guide) if guide in GUIDES else 0,
            format_func=GUIDES.__getitem__,
            help="Read the maintained project, dashboard or database documentation.",
        )
        content = (REPO / GUIDES[selected_guide]).read_text(encoding="utf-8")
        for slug, file in GUIDES.items():
            content = content.replace(f"]({file})", f"](/documentation?guide={slug})")
        st.markdown(content)
        with st.expander("Command reference"):
            for operation, info in OPERATIONS.items():
                st.caption(f"{operation.value} · {info.details}")
                st.code(shell_reference(info.command), language="powershell")
    with tab_help:
        for question, answer in (
            (
                "The overview cannot connect",
                "Check the local configuration and inspect the database revision and privilege results in Database.",
            ),
            (
                "The archived PDF is unavailable",
                "Kubernetes may have stored it on a different volume. Use the data directory containing the archive or open the official source URL.",
            ),
            (
                "A job returned a nonzero exit",
                "Inspect its final report and blocking findings. Validation can return nonzero after finding an existing data issue.",
            ),
            (
                "Why are there repeated sale numbers?",
                "Stored snapshots preserve revisions. Search both sale number and court case to compare appearances.",
            ),
            (
                "How do I apply a database migration?",
                "Use the structural CLI command after checking the target database. Dashboard database checks are read-only.",
            ),
            (
                "Can I compare market values here?",
                "The dashboard displays printed bids and outcomes. Use these as source values. Property enrichment and valuation are outside this dashboard.",
            ),
        ):
            with st.expander(question):
                st.markdown(answer)


@st.cache_data(ttl=60, show_spinner=False)
def _browser_ready() -> bool:
    try:
        with sync_playwright() as playwright:
            path = Path(playwright.chromium.executable_path)
            return path.is_file() or any(
                path.parents[2].glob("chromium_headless_shell*")
            )
    except (OSError, PlaywrightError):
        return False


def settings_page(context: Context) -> None:
    """Show configuration and local tool capability without credentials."""
    introduction(
        context,
        "Settings & diagnostics",
        "Check the local data directory, parser tools and configured execution target.",
        "Settings come from the project environment and .env using the pipeline's normal precedence. Browser and OCR checks are local. Disk usage describes the filesystem containing the data directory.",
        database=False,
    )
    local = context.data_dir
    disk = next((parent for parent in (local, *local.parents) if parent.exists()), REPO)
    usage = shutil.disk_usage(disk)
    try:
        version = importlib.metadata.version("sheriff-sale-pipeline")
    except importlib.metadata.PackageNotFoundError:
        version = "Unavailable"
    values = {
        "Database target": context.target(),
        "Data directory": str(local),
        "Browser mode": context.settings.browser.value,
        "OCR configuration": "Enabled" if context.settings.ocr else "Disabled",
        "Archive discovery": "Enabled"
        if context.settings.include_archive
        else "Disabled",
        "Python version": sys.version.split()[0],
        "Application version": version,
        "Parser version": PARSER_VERSION,
        "Playwright Chromium": "Available" if _browser_ready() else "Unavailable",
        "Tesseract": "Available" if shutil.which("tesseract") else "Unavailable",
        "Local filesystem space": f"{usage.free / 1024**3:,.1f} GiB free of {usage.total / 1024**3:,.1f} GiB",
    }
    table(
        context,
        [
            {"setting": name, "configured_value": value}
            for name, value in values.items()
        ],
        source="Local environment · installed package metadata",
        key="settings",
        filters="Sanitized runtime configuration.",
    )
    st.caption(
        "Install Chromium with uv run playwright install chromium when needed. Tesseract must be on PATH for OCR."
    )
