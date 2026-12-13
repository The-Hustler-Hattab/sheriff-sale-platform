"""Self-documenting assessment exploration and report pages."""

import json
from collections.abc import Sequence
from pathlib import Path

import pandas as pd
import streamlit as st

from admin.assessment_data import (
    PAGE_SIZE,
    ExplorerFilters,
    current_digest,
    current_report,
    detail,
    evidence,
    mapping,
    records,
    search,
    text_value,
    warehouse_path,
)
from admin.jobs import JobRequest, Operation
from admin.ui import Context, action, introduction
from sheriff_pipeline.assessments.commands import local_catalog, reports_root
from sheriff_pipeline.assessments.source import DATASET, Kind, newest

DISTRIBUTIONS = {
    "Property class": "CLASS",
    "Municipality": "MUNIDESC",
    "Bedrooms": "BEDROOMS",
    "Full bathrooms": "FULLBATHS",
    "Half bathrooms": "HALFBATHS",
    "Year built": "YEARBLT",
    "Finished living area · 500 sq ft bins": "FINISHEDLIVINGAREA",
    "County assessed total · $50,000 bins": "COUNTYTOTAL",
}
SCOPE = {
    "Stored snapshots": "historical",
    "Currently published": "published",
    "Upcoming active listings": "upcoming_active",
}


def _intro(
    context: Context, title: str, intro: str, methods: str, command: str
) -> None:
    st.set_page_config(page_title=title)
    introduction(context, title, intro, methods, database=False)
    with st.expander("Equivalent CLI and troubleshooting", expanded=context.learning):
        st.code(f"uv run sheriff-pipeline assessments {command}", language="powershell")
        st.caption(
            "Use the same SHERIFF_DATA_DIR as the dashboard. Refresh data in the sidebar after an external CLI run. Review job output on Pipeline if the operation fails."
        )


def _table(data: list[dict[str, object]], alternative: str, *, key: str) -> None:
    if data:
        st.dataframe(data, hide_index=True, width="stretch", alt=alternative, key=key)
    else:
        st.info("No rows are available for this selection.")


def _artifact(context: Context, name: str) -> tuple[dict[str, object], Path | None]:
    report, path, stale = current_report(context.data_dir, name)
    if path:
        st.caption(
            f"Generated {text_value(report, 'generated_at')} · SHA-256 {text_value(report, 'sha256')}"
        )
        if stale:
            st.warning(
                "This report covers an older archive version. Rerun the analysis for the current download."
            )
        if report.get("sample_size"):
            st.warning(
                "This report contains sampled column statistics. Check the sample size before interpreting counts."
            )
    else:
        st.info(
            "This local report is unavailable. Run the equivalent CLI command or use the related assessment action."
        )
    return report, path


def _launch(
    context: Context, operation: Operation, key: str, resource_id: str | None = None
) -> None:
    action(
        context,
        JobRequest(
            operation=operation, data_dir=context.data_dir, resource_id=resource_id
        ),
        key=key,
    )


def _bars(data: Sequence[tuple[str, int | float]], *, label: str, key: str) -> None:
    if not data:
        st.info("No counts are available for the selected group.")
        return
    frame = pd.DataFrame(data, columns=["Category", "Value"])
    st.echarts_chart(
        {
            "dataset": {"source": frame},
            "tooltip": {"trigger": "axis"},
            "xAxis": {"type": "category", "axisLabel": {"rotate": 28}},
            "yAxis": {"type": "value"},
            "series": [{"type": "bar", "encode": {"x": "Category", "y": "Value"}}],
            "dataZoom": [{"type": "inside"}, {"type": "slider"}],
            "grid": {"bottom": 96},
        },
        alt=label,
        key=key,
        height=350,
    )


def sources(context: Context) -> None:
    """Show the WPRDC catalog, retained version, and allowlisted downloads."""
    _intro(
        context,
        "Assessment sources",
        "Discover official county assessment files and check which version is archived locally.",
        "WPRDC distributes Allegheny County assessments. Bulk CSVs support full analysis. The API supports individual lookups. Historical ZIPs may contain several selected months, and each can use a different layout.",
        "discover",
    )
    st.link_button("Open the official WPRDC catalog", DATASET)
    catalog = local_catalog(context.data_dir) or {}
    if catalog:
        publisher = mapping(catalog.get("organization"))
        st.subheader(text_value(catalog, "title"))
        st.caption(
            f"{text_value(publisher, 'title')} · Catalog updated {text_value(catalog, 'metadata_modified')} · Retrieved {text_value(catalog, 'retrieved_at')} · {text_value(catalog, 'license_title')}"
        )
    active = newest(context.data_dir)
    if active:
        path, archive = active
        st.success("Current archive available")
        st.caption(
            f"{archive.bytes:,} bytes · {archive.original_filename} · Retrieved {archive.retrieved_at.isoformat()}"
        )
        st.code(f"{archive.sha256}\n{path}", language=None)
    else:
        st.warning(
            "No current assessment snapshot is archived in the configured data directory."
        )
    source_rows = records(catalog.get("resources"))
    selected_view = st.segmented_control(
        "Catalog resources",
        ["All", "Historical"],
        default="All",
        required=True,
        help="Historical resources are dated examples from the catalog. Selecting the view does not download them.",
    )
    displayed = [
        row
        for row in source_rows
        if selected_view == "All" or row.get("kind") == Kind.HISTORY
    ]
    _table(
        [
            {
                key: row.get(key)
                for key in (
                    "name",
                    "kind",
                    "format",
                    "size",
                    "record_count",
                    "last_modified",
                    "year",
                    "id",
                )
            }
            for row in displayed
        ],
        "Official resources and historical assessment files from CKAN",
        key="assessment-catalog",
    )
    with st.expander("Refresh and archive"):
        _launch(context, Operation.ASSESSMENT_DISCOVER, "assessment-discover")
        options = {
            str(row["id"]): str(row["name"])
            for row in source_rows
            if row.get("kind") in {Kind.BULK, Kind.HISTORY, Kind.DICTIONARY, Kind.GUIDE}
            and row.get("format") in {"CSV", "ZIP", "GZ", "GZIP", "PDF"}
        }
        resource = st.selectbox(
            "Downloadable resource",
            ["", *options],
            format_func=lambda value: options.get(value, "Configured current bulk CSV"),
            help="Select an individual historical resource to download it explicitly. The default selects the advertised current CSV.",
        )
        _launch(
            context,
            Operation.ASSESSMENT_DOWNLOAD,
            "assessment-download",
            resource or None,
        )


def explorer(context: Context) -> None:
    """Browse original fields through a bounded DuckDB query."""
    _intro(
        context,
        "Assessment data explorer",
        "Search and inspect source records in the current local assessment export.",
        "DuckDB applies filters before pagination. Parcel IDs, ZIP codes and municipal codes remain text with leading zeros. Assessed amounts are county source values. Address search combines separate house number and street fields.",
        "profile",
    )
    path = warehouse_path(context.data_dir)
    digest = current_digest(context.data_dir)
    if path is None:
        st.warning(
            "An analytical copy is required. Run Profile assessment data to prepare it."
        )
        _launch(context, Operation.ASSESSMENT_PROFILE, "assessment-profile-empty")
        return
    st.caption(f"Current snapshot · SHA-256 {digest}")
    with st.form("assessment-explorer-filters", border=False):
        first, second = st.columns(2)
        parcel = first.text_input(
            "Parcel ID contains",
            max_chars=32,
            help="Search the original canonical text. Leading zeros are significant.",
        )
        address = second.text_input(
            "Address contains",
            max_chars=100,
            help="Search the street name alone or with the county house number.",
        )
        left, middle, right = st.columns(3)
        municipality = left.text_input(
            "Municipality designation",
            max_chars=100,
            help="Exact county display name, ignoring case.",
        )
        zip_code = middle.text_input(
            "ZIP code", max_chars=10, help="Exact raw ZIP or ZIP+4."
        )
        classification = right.selectbox(
            "Property class",
            ["", "R", "C", "G", "I", "F", "U", "O"],
            format_func=lambda value: value or "All",
            help="Official codes include R for residential and C for commercial.",
        )
        submitted = st.form_submit_button("Apply assessment filters")
    page_key = "assessment-explorer-page"
    if submitted:
        st.session_state[page_key] = 1
    page = int(
        st.number_input(
            "Results page",
            min_value=1,
            step=1,
            key=page_key,
            help=f"Returns at most {PAGE_SIZE} rows in source order.",
        )
    )
    filters = ExplorerFilters(parcel, address, municipality, zip_code, classification)
    with st.skeleton(height=320):
        total, matches = search(
            path,
            filters,
            page,
            context.settings.assessment_memory_mb,
            context.settings.assessment_threads,
        )
        st.caption(
            f"{total:,} rows match · page {page:,} of {max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE):,}"
        )
        _table(
            matches,
            "Filtered parcel, address and assessment details for one results page",
            key="explorer-page",
        )
    if matches:
        options = {
            int(str(row["_source_row"])): text_value(row, "PARID") for row in matches
        }
        chosen = st.selectbox(
            "Inspect an assessment row",
            list(options),
            index=None,
            format_func=lambda key: f"{options[key]} · row {key:,}",
            help="Show every raw source field of this exact row.",
        )
        if chosen is not None:
            raw = detail(
                path,
                chosen,
                context.settings.assessment_memory_mb,
                context.settings.assessment_threads,
            )
            _table(
                [
                    {"Source column": name, "Raw value": value}
                    for name, value in raw.items()
                ],
                "Original data fields available for the selected assessment row",
                key="assessment-detail",
            )


def _category(name: str) -> str:
    if name.startswith(("PROPERTY", "MUNI", "SCHOOL", "NEIGH", "LEGAL")) or name in {
        "PARID",
        "ALT_ID",
    }:
        return "Identity and geography"
    if name.startswith(
        ("SALE", "PREV", "DEED", "COUNTY", "LOCAL", "FAIRMARKET", "TAX", "CHANGE")
    ):
        return "Financial and tax"
    if name in {
        "CLASS",
        "CLASSDESC",
        "USECODE",
        "USEDESC",
        "OWNERCODE",
        "OWNERDESC",
        "RECORDDATE",
        "ASOFDATE",
    }:
        return "Classification and provenance"
    return "Building, land and exemptions"


def dictionary(context: Context) -> None:
    """Search source definitions and measured field completeness."""
    _intro(
        context,
        "Assessment data dictionary",
        "Look up original field names, official meanings and observed values.",
        "Type inference checks value formats while retaining identifiers as text. Cardinality is the number of distinct nonblank values. Completeness is the share of records with a nonblank value. Model use requires dates and leakage checks.",
        "profile",
    )
    with st.expander("PostgreSQL fields and constraints", expanded=context.learning):
        st.markdown(
            (
                Path(__file__).resolve().parents[2]
                / "docs/assessment-database-architecture.md"
            ).read_text(encoding="utf-8")
        )
    report, _ = _artifact(context, "dataset_profile.json")
    chart = records(report.get("columns"))
    if not chart:
        return
    query = (
        st.text_input("Search field names and definitions", max_chars=120)
        .strip()
        .casefold()
    )
    categories = sorted({_category(str(row["column"])) for row in chart})
    category = st.selectbox(
        "Business category",
        ["All", *categories],
        help="Group fields by how the platform may use them.",
    )
    matches = []
    for row in chart:
        name = str(row["column"])
        group = _category(name)
        if (
            (category != "All" and group != category)
            or query
            not in f"{name} {row.get('label')} {row.get('official_definition')}".casefold()
        ):
            continue
        nulls = row.get("null_percentage")
        examples = row.get("examples")
        matches.append(
            {
                "Source column": name,
                "Label": row.get("label"),
                "Category": group,
                "Official definition": row.get("official_definition"),
                "Inferred type": row.get("inferred_type"),
                "Examples": ", ".join(map(str, examples))
                if isinstance(examples, list)
                else "",
                "Complete (%)": round(100 - nulls, 4)
                if isinstance(nulls, (int, float))
                else None,
                "Distinct values": row.get("distinct"),
                "Application use": "Identity or display"
                if group.startswith("Identity")
                else "Evidence and comparison",
                "Model use": "Review point-in-time availability and encoding"
                if group != "Financial and tax"
                else "Review market validity and leakage",
            }
        )
    _table(
        matches,
        "Official field definitions, inferred types, completeness and potential uses",
        key="assessment-dictionary",
    )


def quality(context: Context) -> None:
    """Summarize assessment completeness, distributions and source anomalies."""
    _intro(
        context,
        "Assessment data quality",
        "Compare missing fields, duplicates and source distributions across county parcels.",
        "The residential view uses the official CLASS=R code. Empty and whitespace-only cells are missing. Unavailable dwelling fields on vacant and commercial parcels can be legitimate. Review bounds limit the chart display only.",
        "profile",
    )
    report, _ = _artifact(context, "data_quality.json")
    if not report:
        _launch(context, Operation.ASSESSMENT_PROFILE, "assessment-quality-run")
        return
    scope = st.segmented_control(
        "Quality scope",
        ["All parcels", "Residential"],
        default="All parcels",
        required=True,
        help="Includes all source rows or only parcels classified residential. Residential can include vacant land.",
    )
    selected = "residential" if scope == "Residential" else "all"
    scoped = mapping(report.get(selected))
    dupe = mapping(report.get("duplicate_parcel_ids"))
    for card, label, value, tip in zip(
        st.columns(3),
        ("Rows in scope", "Missing street names", "Duplicate parcel keys · county"),
        (
            scoped.get("records"),
            scoped.get("missing_propertyaddress"),
            dupe.get("keys"),
        ),
        (
            "Rows included in this scope.",
            "Rows with no nonblank PROPERTYADDRESS.",
            "Distinct nonblank raw PARIDs appearing on multiple county rows.",
        ),
        strict=True,
    ):
        card.metric(
            label,
            f"{value:,}" if isinstance(value, int) else None,
            help=tip,
            border=True,
        )
    race = mapping(mapping(report.get("column_missing")).get(selected))
    if not race:
        race = {
            name.removeprefix("missing_").upper(): count
            for name, count in scoped.items()
            if name.startswith("missing_")
        }
    missing = [(name, count) for name, count in race.items() if isinstance(count, int)]
    missing.sort(key=lambda pair: pair[1], reverse=True)
    st.subheader("Missing source fields")
    _bars(
        missing,
        label=f"Counts of missing source fields within {scope}",
        key="assessment-missing",
    )
    choice = st.selectbox(
        "Explore a distribution",
        list(DISTRIBUTIONS),
        help="Counts use source categories or labeled numeric bins.",
    )
    maximum = st.number_input(
        "Maximum numeric bin shown",
        value=None,
        step=1,
        help="Optional visible upper bound. Missing values and source rows stay in the report.",
    )
    distribution = records(
        mapping(report.get("distributions")).get(f"{selected}.{DISTRIBUTIONS[choice]}")
    )
    shown = [
        (text_value(item, "bucket"), int(str(item["records"])))
        for item in distribution
        if maximum is None
        or not isinstance(item.get("bucket"), (int, float))
        or int(str(item["bucket"])) <= maximum
    ]
    _bars(
        shown, label=f"{choice} counts within {scope}", key="assessment-distributions"
    )
    with st.expander("Validity and completeness checks"):
        _table(
            [
                {"Check": name.replace("_", " "), "Rows": count}
                for name, count in scoped.items()
            ],
            "Counts for observed quality checks and the selected population",
            key="quality-checks",
        )
    with st.expander("Rerun quality profile"):
        _launch(context, Operation.ASSESSMENT_PROFILE, "assessment-quality-rerun")


def _evidence_detail(row: dict[str, object]) -> None:
    lhs, rhs = st.columns(2, border=True)
    with lhs:
        st.subheader("Sheriff sale record")
        st.write(
            {
                label: row.get(key)
                for label, key in (
                    ("Original parcel ID", "raw"),
                    ("Address", "address"),
                    ("Municipality", "municipality"),
                    ("ZIP", "zip"),
                    ("Sale number", "sale_number"),
                )
            }
        )
    with rhs:
        st.subheader("County assessment candidate")
        st.write(
            {
                label: row.get(key)
                for label, key in (
                    ("County parcel ID", "parcel"),
                    ("County normalized ID", "canonical"),
                    ("House number", "PROPERTYHOUSENUM"),
                    ("Street", "PROPERTYADDRESS"),
                    ("Municipality", "MUNIDESC"),
                    ("ZIP", "PROPERTYZIP"),
                    ("Class", "CLASS"),
                )
            }
        )
    st.caption(
        f"Result · {text_value(row, 'result')} | Source format · {text_value(row, 'form')} | Search key · {text_value(row, 'lookup_key')}. "
        "A full dashed ID keeps all components. Shorthand pads sheet and lot and requires a single zero-suffix county record across the entire stem. Alternate IDs require a unique source row."
    )


def matching(context: Context) -> None:
    """Explain matching outcomes and investigate unapproved evidence."""
    _intro(
        context,
        "Parcel matching analysis",
        "Compare sheriff parcel IDs with one county assessment snapshot and inspect uncertain results.",
        "Exact compares original text. Normalization preserves component widths and suffixes. Ambiguity includes multiple candidate rows or colliding stems. Coverage counts unique candidates among evaluated IDs and does not measure correctness. Address candidates are exploratory.",
        "match-preview",
    )
    if st.toggle(
        "Inspect persisted parcel decisions",
        help="Read the live review queue, candidate evidence and audit events from PostgreSQL.",
    ):
        from admin.pages.enriched import review

        review(context)
        return
    if st.toggle(
        "Explore read-only comparison evidence",
        help="Filter dated county candidates, shared parcels and original sheriff PDF pages.",
    ):
        from admin.pages.parcel_evidence import evidence_panel

        evidence_panel(context)
        return
    report, report_file = _artifact(context, "parcel_match_summary.json")
    if not report or report_file is None:
        _launch(context, Operation.ASSESSMENT_MATCH, "assess-match-start")
        return
    scope = st.selectbox(
        "Sheriff property scope",
        list(SCOPE),
        help="The current view covers published snapshots from past and future auction dates. Upcoming uses active listings on or after the report date.",
    )
    scoped = SCOPE[scope]
    strategies = [
        item
        for item in records(report.get("strategies"))
        if item.get("scope") == scoped
    ]
    outcomes = [
        item
        for item in records(report.get("property_outcomes"))
        if item.get("scope") == scoped
    ]
    total = sum(int(str(item["properties"])) for item in outcomes)
    distinct = strategies[0].get("identifiers") if strategies else 0
    st.caption(
        f"{total:,} sheriff property rows · {distinct} distinct nonblank parcel IDs"
    )
    st.caption(
        f"Normalized keys with multiple county rows across all scopes · {text_value(mapping(report.get('normalization_collisions')), 'colliding_sheriff_keys')}"
    )
    _bars(
        [
            (str(item["strategy"]), int(str(item["unique_matches"])))
            for item in strategies
        ],
        label=f"Distinct identifiers with a unique candidate by strategy for {scope}",
        key="assessment-match-chart",
    )
    _table(
        strategies,
        "Strategy totals, coverage, ambiguity and sequential gains",
        key="assessment-strategies",
    )
    _table(
        outcomes,
        "Property counts by fully matched, partially matched, ambiguous, unmatched or missing",
        key="assessment-outcomes",
    )
    st.subheader("Inspect evidence")
    st.caption(
        "Evidence exports cover all stored snapshots. Choose a result type or search a raw ID."
    )
    view = st.selectbox(
        "Evidence report", ["Identifier decisions", "Unresolved candidate rows"]
    )
    source = report_file.parent / (
        "parcel_match_details.csv"
        if view == "Identifier decisions"
        else "ambiguous_matches.csv"
    )
    if source.is_file():
        outcome = st.selectbox(
            "Identifier outcome",
            [
                "",
                "exact",
                "normalized",
                "alternate",
                "ambiguous",
                "unmatched",
                "unsupported",
            ],
            format_func=lambda value: value or "All",
            disabled=view != "Identifier decisions",
        )
        parcel = st.text_input("Sheriff raw parcel search", max_chars=40)
        index = int(st.number_input("Evidence page", min_value=1, value=1))
        hits, examples = evidence(
            source, outcome, parcel, index, source.stat().st_mtime_ns
        )
        st.caption(f"{hits:,} rows match · up to {PAGE_SIZE} shown")
        _table(
            examples,
            "Sheriff identifiers and county evidence behind proposed or ambiguous matches",
            key="assessment-evidence",
        )
        if examples:
            chosen = st.selectbox(
                "Compare evidence row",
                list(range(len(examples))),
                index=0,
                key=f"assessment-evidence-row-{view}-{outcome}-{parcel}-{index}",
                format_func=lambda position: (
                    f"{position + 1}. {text_value(examples[position], 'sale_number')} · "
                    f"{text_value(examples[position], 'raw')} → {text_value(examples[position], 'parcel')}"
                ),
            )
            if chosen is not None:
                _evidence_detail(examples[chosen])
    with st.expander("Rerun parcel matching"):
        _launch(context, Operation.ASSESSMENT_MATCH, "assess-match-rerun")


def report(context: Context) -> None:
    """Show the consolidated execution and provide analytical exports."""
    _intro(
        context,
        "Assessment profiling report",
        "Review versioned results, measured costs and remaining gaps.",
        "The consolidated JSON links reports for one source content hash. Missing components are reported explicitly. Historical snapshots are exporter observations. Using today's features for an earlier sale can leak future information into valuation models.",
        "analyze",
    )
    summary, local = _artifact(context, "consolidated.json")
    if summary and local:
        included = mapping(summary.get("included"))
        if not summary.get("complete") or summary.get("failures"):
            st.warning(
                "This execution has missing components or failed checks. Inspect the status before using the report."
            )
        st.write(
            {
                "Included sections": list(included),
                "Missing sections": summary.get("missing"),
                "Failures": summary.get("failures"),
            }
        )
        profile = mapping(mapping(included.get("dataset_profile")).get("report"))
        quality_summary = mapping(mapping(included.get("data_quality")).get("report"))
        comparison = mapping(
            mapping(included.get("parcel_match_summary")).get("report")
        )
        st.write(
            {
                "County rows": profile.get("records"),
                "Profiled columns": len(records(profile.get("columns"))),
                "Residential rows": mapping(quality_summary.get("residential")).get(
                    "records"
                ),
                "Sheriff outcome groups": len(
                    records(comparison.get("property_outcomes"))
                ),
            }
        )
        with st.expander("Performance measurements"):
            st.json(mapping(mapping(included.get("performance_metrics")).get("report")))
        with st.expander("Limitations and next steps", expanded=context.learning):
            st.write(summary.get("limitations"))
            st.write(summary.get("next_steps"))
        st.download_button(
            "Download consolidated JSON",
            local.read_bytes(),
            "assessment-report.json",
            mime="application/json",
        )
        root = reports_root(context.data_dir).resolve()
        for filename, section in (
            ("column_profile.csv", "dataset_profile"),
            ("unmatched_parcels.csv", "parcel_match_summary"),
            ("ambiguous_matches.csv", "parcel_match_summary"),
            ("normalization_collisions.csv", "parcel_match_summary"),
        ):
            included_path = mapping(included.get(section)).get("path")
            parent = (
                Path(included_path).resolve().parent
                if isinstance(included_path, str)
                else local.parent
            )
            file = (parent / filename).resolve()
            if not file.is_relative_to(root):
                continue
            if file.is_file():
                st.download_button(
                    f"Download {filename}", file.read_bytes(), filename, mime="text/csv"
                )
        with st.expander("Consolidated report metadata"):
            st.code(
                json.dumps(
                    {
                        "source": summary.get("source"),
                        "sha256": summary.get("sha256"),
                        "generated_at": summary.get("generated_at"),
                    },
                    indent=2,
                )
            )
    with st.expander(
        "Run or refresh the assessment workflow", expanded=not bool(summary)
    ):
        _launch(context, Operation.ASSESSMENT_ANALYZE, "assess-run-analysis")
