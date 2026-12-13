"""Overview charts and explainable quality metrics from PostgreSQL."""

from datetime import date
from pathlib import Path
from urllib.parse import urlencode

import streamlit as st

from admin.jobs import JobStatus, Operation
from admin.queries import Filters, Record, Scope
from admin.ui import (
    STATUS_COLORS,
    Context,
    current_revision,
    dashboard_facts,
    dates,
    introduction,
    option,
    options,
    shown,
    table,
)
from sheriff_pipeline.profile import ProfileReport


def _chart(rows: list[Record], x: str, title: str, note: str) -> None:
    st.markdown(f"**{title}**")
    st.caption(note)
    if not rows:
        st.info("No matching data for this chart.")
        return
    xs = [str(row[x]) for row in rows]
    st.plotly_chart(
        {
            "data": [
                {
                    "type": "bar",
                    "x": xs,
                    "y": [row["records"] for row in rows],
                    "marker": {
                        "color": [STATUS_COLORS.get(value, "#3584be") for value in xs]
                    },
                    "hovertemplate": "%{x}<br>%{y:,} records<extra></extra>",
                }
            ],
            "layout": {
                "height": 280,
                "margin": {"l": 20, "r": 14, "t": 8, "b": 20},
                "yaxis": {"rangemode": "tozero"},
            },
        },
        width="stretch",
        key=f"chart-{title}",
    )


def _saved_profiles(root: Path) -> list[ProfileReport]:
    profiles: list[ProfileReport] = []
    for path in sorted((root / "reports").glob("profile-*.json"), reverse=True)[:60]:
        resolved = path.resolve()
        if not resolved.is_relative_to(root) or resolved.stat().st_size > 2_000_000:
            continue
        try:
            profiles.append(ProfileReport.model_validate_json(resolved.read_bytes()))
        except (OSError, ValueError):
            continue
    return sorted(profiles, key=lambda report: report.generated_at)


def overview_page(context: Context) -> None:
    """Show platform health and chart the selected snapshot scope."""
    introduction(
        context,
        "Operations overview",
        "Track document processing, published sales, and the issues that need attention.",
        "The headline totals reuse the CLI profile. Historical totals include all stored revisions, including published ones. Published data includes previous auctions. Chart filters apply to the matching sale rows and their attached property or document records.",
    )
    found = options(context)
    with st.expander("Activity filters", expanded=False):
        scope = st.radio(
            "Chart scope",
            list(Scope),
            horizontal=True,
            help="Choose the sale projection feeding the charts.",
        )
        start, end = dates("overview")
        cols = st.columns(4)
        with cols[0]:
            auction = option(found["Auction date"], "Auction date", "ov-auction")
        with cols[1]:
            muni = option(found["Municipality"], "Municipality", "ov-muni")
        with cols[2]:
            document_type = option(
                found["Document type"], "Document type", "ov-document"
            )
        with cols[3]:
            status = option(found["Sale status"], "Sale status", "ov-status")
    profile, details, charts = dashboard_facts(
        context,
        Filters(
            scope=scope,
            start=start,
            end=end,
            auction=date.fromisoformat(auction) if auction else None,
            municipality=muni,
            document_type=document_type,
            status=status,
        ),
    )
    status_metadata = current_revision(context)
    recent = next(
        (
            job
            for job in context.jobs.recent(limit=None)
            if job.status == JobStatus.SUCCEEDED
            and job.request.operation == Operation.INGEST
            and job.target == context.target()
        ),
        None,
    )
    state = st.columns(3)
    state[0].success("PostgreSQL connected")
    state[1].caption(
        f"Schema · {profile.schema_name}\n\nAlembic · {status_metadata or 'Unknown'}"
    )
    state[2].caption(
        f"Last successful ingestion · {shown(context, recent.finished_at) if recent else 'Unavailable in local job history'}"
    )
    st.subheader(
        "Dataset at a glance",
        help="These headline totals are unfiltered. The charts below honor the selected filters.",
    )
    metrics = (
        (
            "Source documents",
            profile.documents.total_source_documents,
            "Stored URL and hash versions, including failed and downloaded documents. Useful for tracking source coverage.",
        ),
        (
            "Historical sales",
            profile.historical.sale_records,
            "All extracted sale rows across stored versions, including published ones. A sale can appear in several revisions.",
        ),
        (
            "Published sales",
            profile.current.sale_records,
            "Rows in current_sale_records. Includes completed and older auction dates selected as current.",
        ),
        (
            "Published properties",
            profile.current.property_records,
            "Property rows attached to published sales. One sale may have zero or several properties.",
        ),
        (
            "Unique raw parcels",
            profile.current.distinct_raw_parcel_identifiers,
            "Distinct nonblank raw identifiers across published property rows. The count does not establish unique physical properties.",
        ),
        (
            "Open findings",
            profile.findings.open_blocking_findings
            + profile.findings.open_nonblocking_findings,
            "Unresolved quarantine rows across stored documents, including warnings.",
        ),
        (
            "Blocking findings",
            profile.findings.open_blocking_findings,
            "Unresolved findings marked blocking. A previously published valid snapshot can remain visible.",
        ),
        (
            "Failed documents",
            profile.documents.failed_documents,
            "Source documents whose latest processing attempt failed. A current snapshot can still exist for an earlier successful attempt.",
        ),
    )
    for offset in (0, 4):
        for column, (title, value, help_text) in zip(
            st.columns(4), metrics[offset : offset + 4], strict=True
        ):
            column.metric(title, f"{value:,}", help=help_text)
    st.caption(
        f"Latest published auction · {shown(context, details['latest_auction'])} | Last download · {shown(context, details['last_download'])} | Upcoming active sale rows · {shown(context, details['upcoming_sales'])}"
    )
    st.caption(
        "Upcoming counts active sales in published listing reports dated today or later in Allegheny County."
    )
    st.subheader("What needs attention?")
    if profile.findings.open_blocking_findings:
        st.warning(
            f"{profile.findings.open_blocking_findings:,} open blocking findings"
        )
        st.link_button("Investigate quarantine", "/quarantine?severity=Blocking")
    if profile.documents.failed_documents:
        st.link_button("Review failed documents", "/documents?status=FAILED")
    if not (
        profile.findings.open_blocking_findings or profile.documents.failed_documents
    ):
        st.success("No failed documents or open blocking findings in this profile.")
    st.subheader("Filtered activity")
    notes = {
        "Auction activity": (
            "sale_date",
            "Counts matching sales by printed auction date from the selected sale projection.",
        ),
        "Sale outcomes": (
            "category",
            "Counts matching sales by normalized status. UNKNOWN stands for missing status.",
        ),
        "Municipalities": (
            "category",
            "Top 12 municipality groups by linked property rows. One sale may contribute several properties.",
        ),
        "Document outcomes": (
            "category",
            "Source versions grouped by latest processing status. Sale-specific filters limit the chart to versions with a matching sale.",
        ),
        "Completeness": (
            "category",
            "Missing property fields count property rows. Sales without properties count sale rows. The measures can overlap.",
        ),
    }
    for index, (title, values) in enumerate(charts.items()):
        if index % 2 == 0:
            chart_cols = st.columns(2)
        with chart_cols[index % 2]:
            x, description = notes[title]
            _chart(values, x, title, description)
    st.subheader("Quality over time")
    trends = [
        report
        for report in _saved_profiles(context.data_dir)
        if report.schema_name == profile.schema_name
    ]
    if len(trends) < 2:
        st.info(
            "Generate at least two profiles from Pipeline to compare saved quality measurements over time."
        )
    else:
        st.caption(
            "Local CLI profile reports with this schema name. Files do not store the database endpoint, so keep one database per report directory when comparing trends."
        )
        st.plotly_chart(
            {
                "data": [
                    {
                        "type": "scatter",
                        "mode": "lines+markers",
                        "name": "Open blocking",
                        "x": [p.generated_at.isoformat() for p in trends],
                        "y": [p.findings.open_blocking_findings for p in trends],
                    },
                    {
                        "type": "scatter",
                        "mode": "lines+markers",
                        "name": "Open nonblocking",
                        "x": [p.generated_at.isoformat() for p in trends],
                        "y": [p.findings.open_nonblocking_findings for p in trends],
                    },
                ],
                "layout": {"height": 285, "yaxis": {"rangemode": "tozero"}},
            },
            width="stretch",
            key="quality-trends",
        )


def _rate(numerator: int, denominator: int) -> str:
    return (
        f"{numerator:,} / {denominator:,} ({numerator / denominator:.1%})"
        if denominator
        else f"{numerator:,} / 0 (unavailable)"
    )


def quality_page(context: Context) -> None:
    """Explain quality calculations and link to their underlying records."""
    introduction(
        context,
        "Data quality",
        "Measure completeness, uniqueness, validity, consistency and freshness with auditable counts.",
        "Completeness uses the selected snapshot scope. Property metrics use property rows as the denominator. Finding counts describe recorded open validations across documents. A record repeated in a different snapshot is history, while repetition within one source version is a duplicate. No accuracy score is inferred.",
    )
    scope = st.radio(
        "Snapshot scope",
        list(Scope),
        horizontal=True,
        help="Choose the population for sale and property metrics.",
    )
    profile, details, _ = dashboard_facts(context, Filters(scope=scope))
    counts = profile.current if scope == Scope.CURRENT else profile.historical
    st.subheader("Completeness")
    for title, count, total, criterion, route, query in (
        (
            "Missing street address",
            counts.properties_missing_addresses,
            counts.property_records,
            "Null or blank street address in sale_properties.",
            "properties",
            {"missing": "Missing address"},
        ),
        (
            "Missing parcel identifier",
            counts.properties_missing_parcel_identifiers,
            counts.property_records,
            "No nonblank raw parcel ID in sale_properties.parcel_ids.",
            "properties",
            {"missing": "Missing parcel"},
        ),
        (
            "Missing municipality",
            int(str(details["missing_municipality"])),
            counts.property_records,
            "Null or blank municipality in sale_properties.",
            "properties",
            {"missing": "Missing municipality"},
        ),
        (
            "Missing ZIP code",
            int(str(details["missing_zip"])),
            counts.property_records,
            "Null or blank ZIP code in sale_properties.",
            "properties",
            {"missing": "Missing ZIP"},
        ),
        (
            "Sales without property rows",
            counts.sales_without_property_records,
            counts.sale_records,
            "Selected sale rows with no sale_properties child. A verified blank source is valid.",
            "sales",
            {"missing": "properties"},
        ),
    ):
        left, right = st.columns([2, 1])
        left.metric(title, _rate(count, total), help=criterion)
        right.link_button(
            "Browse affected records",
            f"/{route}?{urlencode(query | {'scope': 'history' if scope == Scope.HISTORY else 'current'})}",
        )
    st.subheader("Uniqueness")
    cols = st.columns(4)
    for col, title, value, help_text in zip(
        cols,
        (
            "Distinct raw parcels",
            "Distinct sale/case pairs",
            "Within-snapshot duplicates",
            "Repeated snapshot appearances",
        ),
        (
            counts.distinct_raw_parcel_identifiers,
            counts.distinct_sale_case_combinations,
            details["duplicates"],
            counts.sale_records - counts.distinct_sale_case_combinations,
        ),
        (
            "Distinct nonblank strings in the selected sale_properties JSONB arrays.",
            "Distinct exact sale number and court case pairs in the selected sale projection.",
            "Surplus rows grouped by source document ID, sale number and court case. The application unique constraint normally prevents them.",
            "Sale rows minus distinct sale and court case pairs. Revisions and appearances can be legitimate.",
        ),
        strict=True,
    ):
        col.metric(title, shown(context, value), help=help_text)
    st.link_button("Inspect exact sale histories", "/sales?scope=history")
    st.subheader("Validity and source omissions")
    table(
        context,
        [
            {"measure": title, "open_findings": details[key], "basis": description}
            for title, key, description in (
                (
                    "Unrecognized sale statuses",
                    "invalid_status",
                    "Open reason contains the parser's unrecognized sale status message.",
                ),
                (
                    "Invalid monetary values",
                    "invalid_money",
                    "Open reason contains the parser's invalid monetary message.",
                ),
                (
                    "Auction date findings",
                    "invalid_dates",
                    "Open reasons about invalid input dates or auction date inconsistencies.",
                ),
                (
                    "Verified source omissions",
                    "source_omissions",
                    "Open findings classified SOURCE_OMISSION after evaluating the original PDF.",
                ),
            )
        ],
        source="quarantine_records",
        key="validity",
        filters="Open finding rows across stored documents. The total number of evaluated source fields is unavailable.",
    )
    for title, search in (
        ("Status findings", "unrecognized sale status"),
        ("Money findings", "invalid monetary"),
        ("Date findings", "auction date"),
        ("Source omissions", "SOURCE_OMISSION"),
    ):
        st.link_button(
            title, "/quarantine?" + urlencode({"reason": search, "state": "Open"})
        )
    st.caption(
        "Parcel format validation is unavailable because the pipeline preserves raw parcel identifiers without a verified format rule."
    )
    st.subheader("Consistency")
    c1, c2 = st.columns(2)
    c1.metric(
        "Missing source documents",
        _rate(int(str(details["missing_sources"])), counts.sale_records),
        help="Selected sales without a matching source_documents row. Normally prevented by foreign keys.",
    )
    c2.metric(
        "Published count discrepancies",
        shown(context, details["count_mismatches"]),
        help="Published source_documents whose recorded extracted count differs from their current_sale_records rows.",
    )
    st.link_button("Inspect database checks and view consistency", "/database")
    st.subheader("Timeliness")
    st.caption(
        f"Last download · {shown(context, details['last_download'])} | Last successful processing metadata · {shown(context, details['last_processing'])} | Latest published auction · {shown(context, details['latest_auction'])}"
    )
    st.caption(
        "Downloads use source_documents.downloaded_at. Successful processing uses updated_at for PROCESSED rows. The latest auction comes from current_sale_records. Discovery time is unavailable because discovering links alone does not persist an observation timestamp."
    )
