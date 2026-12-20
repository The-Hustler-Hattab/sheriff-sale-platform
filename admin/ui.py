"""Shared rendering, bounded caching, and document previews for Streamlit pages."""

import os
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from io import BytesIO
from pathlib import Path
from urllib.parse import urlsplit

import pandas as pd
import pdfplumber
import streamlit as st
from pdfminer.pdfexceptions import PDFException
from pdfminer.psparser import PSException
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError

from admin.jobs import (
    OPERATIONS,
    JobError,
    JobManager,
    JobRequest,
    contained_file,
    database_target,
    redact,
)
from admin.queries import (
    Entity,
    Filters,
    Page,
    Record,
    Scope,
    audit_integrity,
    choices,
    database_inventory,
    list_records,
    overview,
    quality_details,
    related_records,
)
from sheriff_pipeline.postgres import (
    DatabaseError,
    checked_connection,
    create_database_engine,
    revision_status,
)
from sheriff_pipeline.profile import ProfileReport, collect_profile
from sheriff_pipeline.settings import Settings, postgres_url

REPO = Path(__file__).resolve().parents[1]
STATUS_COLORS = {
    "PROCESSED": "#16825d",
    "SUCCESS": "#16825d",
    "COMPLETED": "#16825d",
    "ACTIVE": "#2675b8",
    "DOWNLOADED": "#2675b8",
    "POSTPONED": "#a96b14",
    "FAILED": "#bb3f45",
    "BLOCKING": "#bb3f45",
    "CANCELED": "#64748b",
    "UNKNOWN": "#64748b",
}


def _cache_seconds() -> int:
    value = os.getenv("SHERIFF_ADMIN_CACHE_TTL", "30")
    return (
        min(300, max(1, int(value)))
        if value.isascii() and value.isdigit() and len(value) <= 4
        else 30
    )


@st.cache_resource(show_spinner=False)
def _engine(url: str, schema: str) -> Engine:
    return create_database_engine(postgres_url(url), schema)


@dataclass(frozen=True)
class Context:
    """Shared session settings available to each page."""

    settings: Settings
    learning: bool

    @property
    def data_dir(self) -> Path:
        """Return the absolute local storage root."""
        return self.settings.data_dir.resolve()

    @property
    def jobs(self) -> JobManager:
        """Return the manager for the configured local workspace."""
        return JobManager(self.data_dir)

    def engine(self) -> Engine:
        """Reuse the configured small application pool across reruns."""
        return _engine(
            self.settings.database_url().render_as_string(hide_password=False),
            self.settings.database_schema(),
        )

    def target(self) -> str:
        """Display the database and schema without credentials."""
        try:
            return database_target(self.settings)
        except ValueError:
            return "Database configuration unavailable"


def show_page(context: Context, render: Callable[[Context], None]) -> None:
    """Keep navigation available when configuration, files or queries fail."""
    try:
        render(context)
    except SQLAlchemyError:
        st.error(
            "The database could not complete this query. Check Database for connectivity, schema revision and read permissions."
        )
    except (DatabaseError, JobError, OSError, ValueError) as exc:
        st.error(redact(str(exc), context.settings))


def introduction(
    context: Context, title: str, summary: str, details: str, *, database: bool = True
) -> None:
    """Explain a page and its data provenance before presenting controls."""
    st.title(title)
    st.markdown(summary)
    if database:
        st.caption(f"Database target · {context.target()}")
    with st.expander("How this works", expanded=context.learning):
        st.markdown(details)


@st.cache_data(
    ttl=_cache_seconds(), show_spinner="Querying PostgreSQL…", max_entries=256
)
def browse(url: str, schema: str, entity: Entity, filters_json: str) -> Page:
    """Cache a bounded database projection by its validated filter values."""
    with checked_connection(_engine(url, schema)) as connection:
        return list_records(
            connection, entity, Filters.model_validate_json(filters_json)
        )


def list_page(context: Context, entity: Entity, filters: Filters) -> Page:
    """Return a cached projection for the selected application target."""
    engine = context.engine()
    return browse(
        engine.url.render_as_string(hide_password=False),
        context.settings.database_schema(),
        entity,
        filters.model_dump_json(),
    )


@st.cache_data(
    ttl=_cache_seconds(), show_spinner="Calculating snapshot metrics…", max_entries=32
)
def facts(
    url: str, schema: str, scope: Scope, filters_json: str
) -> tuple[ProfileReport, Record, dict[str, list[Record]]]:
    """Reuse the pipeline profile and add focused PostgreSQL chart aggregations."""
    with checked_connection(_engine(url, schema)) as connection:
        profile = collect_profile(connection)
        return (
            profile,
            quality_details(connection, scope),
            overview(connection, Filters.model_validate_json(filters_json)),
        )


@st.cache_data(ttl=_cache_seconds(), show_spinner=False, max_entries=16)
def filter_choices(url: str, schema: str) -> dict[str, list[str]]:
    """Reuse indexed or bounded filter candidates across multiple pages."""
    with checked_connection(_engine(url, schema)) as connection:
        return choices(connection)


def _credentials(context: Context) -> tuple[str, str]:
    return context.engine().url.render_as_string(
        hide_password=False
    ), context.settings.database_schema()


def dashboard_facts(
    context: Context, filters: Filters
) -> tuple[ProfileReport, Record, dict[str, list[Record]]]:
    """Load global metrics and chart filters for the current target."""
    return facts(*_credentials(context), filters.scope, filters.model_dump_json())


def options(context: Context) -> dict[str, list[str]]:
    """Return the current target's filter choices."""
    return filter_choices(*_credentials(context))


def related(context: Context, relation: str, record: Record) -> list[Record]:
    """Follow a current selection with a bounded lookup."""
    with checked_connection(context.engine()) as connection:
        return related_records(connection, relation, record)


@st.cache_data(ttl=_cache_seconds(), show_spinner=False, max_entries=16)
def _read_revision(url: str, schema: str) -> str:
    with checked_connection(_engine(url, schema)) as connection:
        return ", ".join(revision_status(connection).current)


def current_revision(context: Context) -> str:
    """Obtain Alembic state without counting every application relation."""
    return _read_revision(*_credentials(context))


def inventory(context: Context) -> tuple[Record, list[Record], list[Record]]:
    """Read schema and connection metadata, including an uninitialized schema."""
    with checked_connection(context.engine()) as connection:
        return database_inventory(connection)


def integrity(context: Context) -> list[str]:
    """Run the pipeline's read-only structural checks."""
    with checked_connection(context.engine()) as connection:
        return audit_integrity(connection)


@st.cache_data(ttl=300, show_spinner=False)
def dictionary() -> dict[str, dict[str, tuple[str, str]]]:
    """Read column documentation directly from the repository data dictionary."""
    result: dict[str, dict[str, tuple[str, str]]] = {}
    current = ""
    for line in (
        (REPO / "docs/database-schema.md").read_text(encoding="utf-8").splitlines()
    ):
        if line.startswith("## "):
            current = line[3:]
            result[current] = {}
        if current and line.startswith("| \x60"):
            parts = line.split("|")
            if len(parts) >= 5:
                result[current][parts[1].strip().strip("\x60")] = (
                    parts[2].strip(),
                    parts[3].strip(),
                )
    return result


def label(name: str) -> str:
    """Render stable human-readable field names."""
    return {
        "id": "Record ID",
        "source_document_id": "Source document ID",
        "source_page_number": "PDF page",
        "case_number": "Court case",
        "is_current": "Published snapshot",
        "content_hash": "SHA-256",
        "zip_code": "ZIP code",
        "parcel_ids": "Parcel identifiers",
        "processing_status": "Processing status",
    }.get(name, name.replace("_", " ").capitalize())


def shown(context: Context, value: object) -> str:
    """Render values safely and preserve ZIP codes, IDs, and decimal text."""
    if value is None:
        return "—"
    if isinstance(value, list):
        return ", ".join(redact(str(item), context.settings) for item in value) or "—"
    if isinstance(value, bool):
        return "Yes" if value else "No"
    return redact(str(value), context.settings)


def table(
    context: Context,
    rows: list[Record],
    *,
    source: str,
    key: str,
    columns: tuple[str, ...] = (),
    total: int | None = None,
    filters: str = "Linked to the current selection.",
) -> None:
    """Render friendly columns and an optional database dictionary."""
    count = len(rows) if total is None else total
    st.caption(f"{source} · {len(rows):,} shown of {count:,} matching")
    st.caption(filters)
    if not rows:
        st.info(
            "No matching records. Change the filters or check whether ingestion has published data."
        )
        return
    names = columns or tuple(rows[0])
    technical = st.toggle(
        "Technical column names",
        key=f"{key}-technical",
        help="Show database identifiers in the table. Types and definitions appear below.",
    )
    fields = dictionary()
    docs = {
        name: next(
            (
                fields[relation][name]
                for relation in fields
                if relation in source and name in fields[relation]
            ),
            ("Derived", label(name)),
        )
        for name in names
    }
    frame = pd.DataFrame(
        [
            {
                (name if technical else label(name)): shown(context, row.get(name))
                for name in names
            }
            for row in rows
        ]
    )
    help_columns = {
        (name if technical else label(name)): st.column_config.TextColumn(
            help=f"{docs[name][0]} · {docs[name][1]}"
        )
        for name in names
    }
    st.dataframe(frame, hide_index=True, width="stretch", column_config=help_columns)
    with st.expander("Column dictionary", expanded=False):
        st.dataframe(
            pd.DataFrame(
                [
                    {
                        "Column": label(name),
                        "Database field": name,
                        "Type": docs[name][0],
                        "Meaning": docs[name][1],
                    }
                    for name in names
                ]
            ),
            hide_index=True,
            width="stretch",
        )


def integer(record: Record, name: str) -> int | None:
    """Read a real integer identifier or missing value from a projected row."""
    value = record.get(name)
    return value if type(value) is int else None


def select_record(
    context: Context,
    rows: list[Record],
    name: str,
    *,
    key: str,
    preferred: int | None = None,
) -> Record | None:
    """Use stable database IDs to select and label records in the current page."""
    indexed = {id_: row for row in rows if (id_ := integer(row, "id")) is not None}
    values = list(indexed)
    if not values:
        return None
    choice = st.selectbox(
        name,
        values,
        index=values.index(preferred) if preferred in values else None,
        key=key,
        format_func=lambda id_: (
            f"#{id_} · "
            + shown(
                context,
                indexed[id_].get("sale_number")
                or indexed[id_].get("original_filename")
                or indexed[id_].get("property_address")
                or indexed[id_].get("reason")
                or name,
            )[:120]
        ),
    )
    return indexed.get(choice) if choice is not None else None


def query_id(name: str) -> int | None:
    """Read a positive optional numeric deep link."""
    value = st.query_params.get(name, "")
    return (
        int(value)
        if value.isascii()
        and value.isdigit()
        and 0 < len(value) < 19
        and int(value) > 0
        else None
    )


def dates(key: str) -> tuple[date | None, date | None]:
    """Read an inclusive date range from independent optional date inputs."""
    left, right = st.columns(2)
    start = left.date_input(
        "From auction date",
        value=None,
        key=f"{key}-start",
        help="Include records dated on or after this day.",
    )
    end = right.date_input(
        "Through auction date",
        value=None,
        key=f"{key}-end",
        help="Include records dated on or before this day.",
    )
    return start if isinstance(start, date) else None, end if isinstance(
        end, date
    ) else None


def option(values: list[str], title: str, key: str) -> str:
    """Select a scoped exact value or leave the filter unset."""
    return st.selectbox(
        title,
        ["", *values],
        key=key,
        format_func=lambda value: value or "All",
        help=f"Match the stored {title.lower()} exactly.",
    )


def page_offset(key: str, size: int = 25) -> int:
    """Pick a bounded SQL result window."""
    page = st.number_input(
        "Page number",
        min_value=1,
        max_value=100_000,
        step=1,
        value=1,
        key=key,
        help=f"Each SQL page shows up to {size} matching records. Reset to 1 after changing filters.",
    )
    return (int(page) - 1) * size


def describe_filter(filters: Filters) -> str:
    """Describe only active domain filter values."""
    fields = filters.model_dump(
        exclude_defaults=True, exclude_none=True, exclude={"offset", "limit"}
    )
    return "Active filters · " + (
        ", ".join(f"{label(key)} = {value}" for key, value in fields.items())
        or "Default scope and sort"
    )


@st.cache_data(ttl=60, show_spinner="Rendering the selected PDF page…", max_entries=20)
def _render_pdf(path: str, modified_ns: int, page_number: int) -> tuple[bytes, int]:
    with pdfplumber.open(path) as pdf:
        count = len(pdf.pages)
        if not 1 <= page_number <= count:
            raise JobError(
                f"The local PDF has {count} pages. Select a valid one-based page."
            )
        image = pdf.pages[page_number - 1].to_image(resolution=105).original
        result = BytesIO()
        image.save(result, format="PNG")
        return result.getvalue(), count


def local_pdf(context: Context, record: Record) -> Path | None:
    """Check local PDF availability without exposing a path outside storage."""
    path = record.get("storage_path")
    try:
        return (
            contained_file(context.data_dir, Path(path))
            if isinstance(path, str)
            else None
        )
    except (JobError, OSError):
        return None


def pdf_preview(
    context: Context,
    record: Record,
    page_number: int,
    *,
    key: str,
    download: bool = False,
) -> None:
    """Render a single original page with an official-source fallback."""
    source = record.get("source_url")
    if (
        isinstance(source, str)
        and urlsplit(source).scheme == "https"
        and urlsplit(source).hostname
        in {"sheriffalleghenycounty.com", "www.sheriffalleghenycounty.com"}
    ):
        st.link_button(
            "Open official source",
            source,
            help="Open the county's current copy at this source URL.",
        )
    path = local_pdf(context, record)
    if path is None:
        st.warning(
            "The archived PDF is unavailable on this machine. Open the official source or use the data directory containing the archive."
        )
        return
    try:
        png, count = _render_pdf(str(path), path.stat().st_mtime_ns, page_number)
        st.image(
            png,
            caption=f"Archived original · PDF page {page_number} of {count}",
            width="stretch",
        )
    except (OSError, ValueError, JobError, PDFException, PSException) as exc:
        st.warning(f"Could not render this page. {redact(str(exc), context.settings)}")
    if download and st.checkbox("Prepare original PDF download", key=f"{key}-download"):
        st.download_button(
            "Download archived original",
            data=path.read_bytes(),
            file_name=str(record.get("original_filename") or path.name),
            mime="application/pdf",
        )


def action(context: Context, request: JobRequest, *, key: str) -> None:
    """Explain and launch an allowlisted action only after an explicit click."""
    from admin.jobs import valuation_target

    info = OPERATIONS[request.operation]
    valuation = info.command[0] == "valuations"
    st.markdown(info.details)
    st.caption(
        f"Official sources · {'May read' if info.network else 'No requests'} | "
        f"PostgreSQL · {'Reads and writes' if info.writes_database else 'Read only' if info.database or valuation else 'No access'} | "
        f"Local storage · {'Archives or reports and job logs' if info.writes_files else 'Job logs'}"
    )
    st.caption(
        "Repeatable under the pipeline’s existing version and validation rules. A completed run and its output are available in Pipeline."
    )
    try:
        display = request.command_display()
    except JobError as exc:
        st.info(str(exc))
        return
    with st.expander("Equivalent CLI command", expanded=context.learning):
        st.code(display, language="powershell")
    confirmed = True
    if info.writes_database:
        confirmed = st.checkbox(
            f"Confirm database changes in {valuation_target() if valuation else context.target()}",
            key=f"{key}-confirm",
        )
    if st.button(
        request.operation.value,
        key=f"{key}-launch",
        type="primary",
        disabled=not confirmed,
    ):
        try:
            job = context.jobs.start(request, context.settings, confirmed=confirmed)
            st.success(f"Started {job.request.operation.value}.")
            st.link_button("Open execution monitor", "/pipeline")
        except (OSError, RuntimeError, ValueError) as exc:
            st.error(redact(str(exc), context.settings))
