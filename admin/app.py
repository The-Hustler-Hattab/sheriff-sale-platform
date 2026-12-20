"""Local entry point and shared administration navigation."""

from collections.abc import Callable
from functools import partial

import streamlit as st

from admin.jobs import JobError, JobStatus
from admin.pages import assessments, enriched, transactions
from admin.pages.analytics import overview_page, quality_page
from admin.pages.explorers import documents, properties, quarantine, sales
from admin.pages.guide import architecture_page, documentation_page, settings_page
from admin.pages.operations import database_page, pipeline_page
from admin.ui import Context, show_page
from sheriff_pipeline.settings import ConfigurationError, load_settings


@st.fragment(run_every="3s")
def _job_indicator(context: Context) -> None:
    try:
        recent = context.jobs.recent()
    except (OSError, JobError):
        return
    completed = next(
        (str(job.id) for job in recent if job.status != JobStatus.RUNNING), None
    )
    completion_key = "last-admin-completion"
    running_key = "admin-was-running"
    running = any(job.status == JobStatus.RUNNING for job in recent)
    was_running = bool(st.session_state.get(running_key, False))
    st.session_state[running_key] = running
    if completed is not None and completed != st.session_state.get(completion_key):
        st.session_state[completion_key] = completed
        st.cache_data.clear()
        if was_running:
            st.rerun()
    if running:
        st.info("A local job is running.")


def main() -> None:
    """Render the localhost administration shell and the selected page."""
    st.set_page_config(page_title="Sheriff Sale Administration", layout="wide")
    if st.get_option("server.address") not in ("127.0.0.1", "::1", "localhost"):
        st.error("Bind the dashboard to 127.0.0.1. See the README startup command.")
        st.stop()
    try:
        settings = load_settings()
    except ConfigurationError as exc:
        st.error(str(exc))
        st.stop()
    st.sidebar.markdown("### Sheriff Sale Administration")
    st.sidebar.caption("Allegheny County · Data operations")
    learning = st.sidebar.toggle(
        "Learning Mode",
        value=True,
        key="learning-mode",
        help="Expand explanations of data sources, terminology, lineage and CLI behavior.",
    )
    context = Context(settings, learning)
    with st.sidebar:
        st.caption(f"Target · {context.target()}")
        if st.button(
            "Refresh data",
            help="Clear cached read results and query the current database state.",
        ):
            st.cache_data.clear()
        _job_indicator(context)

    from admin.pages.research import page as research_page

    groups: dict[str, list[tuple[str, str, Callable[[Context], None]]]] = {
        "Operate": [
            ("Overview", "", overview_page),
            ("Pipeline", "pipeline", pipeline_page),
            ("External property links", "external-property-links", research_page),
        ],
        "Explore": [
            (
                "Historical Transactions",
                "historical-transactions",
                transactions.explorer,
            ),
            ("Documents", "documents", documents),
            ("Sales", "sales", sales),
            ("Properties", "properties", properties),
            ("Quarantine", "quarantine", quarantine),
        ],
        "Inspect": [
            ("Data quality", "data-quality", quality_page),
            ("Database", "database", database_page),
        ],
        "Property Assessments": [
            ("Enriched Sheriff Properties", "enriched-properties", enriched.explorer),
            ("Assessment operations", "assessment-operations", enriched.operations),
            ("Assessment sources", "assessment-sources", assessments.sources),
            ("Assessment data explorer", "assessment-explorer", assessments.explorer),
            (
                "Assessment data dictionary",
                "assessment-dictionary",
                assessments.dictionary,
            ),
            ("Assessment data quality", "assessment-quality", assessments.quality),
            ("Parcel matching analysis", "assessment-matching", assessments.matching),
            ("Assessment profiling report", "assessment-report", assessments.report),
        ],
        "Learn": [
            ("Architecture & lineage", "architecture", architecture_page),
            ("Documentation", "documentation", documentation_page),
            ("Settings", "settings", settings_page),
        ],
    }
    navigation = st.navigation(
        {
            category: [
                st.Page(
                    partial(show_page, context, page),
                    title=title,
                    url_path=path or None,
                    default=not path,
                )
                for title, path, page in pages
            ]
            for category, pages in groups.items()
        },
        expanded=True,
    )
    navigation.run()


if __name__ == "__main__":
    main()
