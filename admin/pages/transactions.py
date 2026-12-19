"""Explore a completed historical transaction analysis without starting jobs on rerun."""

import json
from datetime import date
from pathlib import Path

import duckdb
import pandas as pd
import streamlit as st

from admin.jobs import JobRequest, Operation
from admin.pages.transaction_database import overview
from admin.pages.transaction_ingestion import database_explorer, management
from admin.pages.transaction_market import market_report
from admin.pages.transaction_prices import price_reports
from admin.ui import Context, action, introduction
from sheriff_pipeline.assessments.analysis import rows
from sheriff_pipeline.transactions.source import COMBINED


def explorer(context: Context) -> None:
    """Display aggregate diagnostics and bounded, local parcel history."""

    introduction(
        context,
        "Historical Transactions",
        "Explore recorded deed prices and dated residential area evidence.",
        "The county release contains transfer rows. A shared deed price cannot be attributed to individual parcels. The sheriff cohort uses approved links and the earliest documented listing cutoff.",
        database=False,
    )

    market_report(context.data_dir)
    price_reports(context)
    management(context)
    database_explorer(context)
    overview(context)
    action(
        context,
        JobRequest(operation=Operation.TRANSACTIONS, data_dir=context.data_dir),
        key="analyze-transactions",
    )

    root = context.data_dir / "reports/transactions"

    runs = sorted((p.parent for p in root.glob("*/summary.json")), reverse=True)

    if not runs:
        st.info(
            "No completed transaction analysis. Run the analysis above to create a local report."
        )

        return

    full_pointer = root / "latest"

    if full_pointer.exists():
        preferred = root / full_pointer.read_text().strip()

        if preferred in runs:
            runs.remove(preferred)

            runs.insert(0, preferred)

    folder = st.selectbox(
        "Report snapshot",
        runs,
        format_func=lambda p: p.name,
        help="Choose a completed run. Annual, offline and county-only runs have different denominators.",
    )

    summary = json.loads((folder / "summary.json").read_bytes())

    st.caption(
        f"Generated {summary['at']} · Scope {summary['scope']} · Database {summary['database_status']} · SHA-256 {summary['sha256']}"
    )

    pointer = context.data_dir / "raw/transactions/combined" / f"{COMBINED}.latest"

    if (
        summary["scope"] == "combined"
        and pointer.exists()
        and pointer.read_text().strip() != summary["sha256"]
    ):
        st.warning("The combined archive has changed since this report was generated.")

    manifest = (
        context.data_dir
        / "raw/transactions"
        / ("combined" if summary["scope"] == "combined" else summary["scope"])
        / summary["sha256"]
        / "metadata.json"
    )

    if manifest.is_file():
        from sheriff_pipeline.assessments.source import Archive

        release = Archive.model_validate_json(manifest.read_bytes())

        st.caption(
            f"County resource modified {release.resource.last_modified} · Archived {release.retrieved_at} · {release.bytes:,} source bytes"
        )

    if summary["database_status"] != "compared":
        st.info(
            "County-only results. A snapshot comparison supplies parcel coverage and historical area evidence."
        )

    views = {
        "Eligible price trends": (
            "trends",
            "Median nominal price of eligible single-parcel sales by year and municipality. Blank municipality subtotal rows summarize the county. Counts show changes in sale mix.",
        ),
        "County and sheriff sample funnels": (
            "funnels",
            "Counts of business rows and distinct parcels. Area groups partition eligible linked sales. Latest-sale rows omit ambiguous latest-date ties.",
        ),
        "Validation codes": (
            "codes",
            "Observed code and description pairs after exact business-row deduplication. Unknown classifications require review.",
        ),
        "Shared deed references": (
            "deeds",
            "Book/page groups with the indicated number of parcels, dates and prices. Consistent consideration is counted once per reference.",
        ),
        "Quality flags": (
            "quality",
            "Each business row can contribute several flags. Counts overlap.",
        ),
        "Parcel coverage": (
            "coverage",
            "Exact full parcel ID against the frozen county identity snapshot. Retired and unresolved identities remain separate.",
        ),
        "Listing cutoffs": (
            "timing",
            "Eligible listed sales before, on or after the first listing cutoff. Pre-auction counts measure sensitivity to the first scheduled auction.",
        ),
        "Area sources": (
            "sources",
            "Explicit parcel memberships by county observation date, source modification, local publication and download time.",
        ),
    }

    choice = st.selectbox(
        "Aggregate report",
        list(views),
        help="Each report uses the full selected snapshot. The parcel-history filters apply below.",
    )

    name, description = views[choice]

    st.caption(description)

    file = folder / f"{name}.csv"

    if file.exists():
        frame = pd.read_csv(file, dtype={"code": "string"})

        if name == "trends":
            annual = frame[frame["municipality"].isna()].set_index("sale_year")

            st.line_chart(
                annual["nominal_median"],
                alt="Annual nominal median deed price across eligible single-parcel transfers. The table includes sale counts and municipal medians.",
                x_label="Sale year",
                y_label="Median nominal dollars",
            )

        st.dataframe(frame, hide_index=True, alt=description)

    else:
        st.info("This comparison requires a linked report.")

    st.subheader("Parcel history")

    warehouse = Path(summary["warehouse"])

    if not warehouse.is_file():
        st.warning("The local analytical database for this report is missing.")

        return

    linked = summary["database_status"] == "compared"

    start = st.date_input(
        "Earliest sale date",
        value=date.fromisoformat(summary["earliest"]) if summary["earliest"] else None,
        min_value=date(1800, 1, 1),
        help="Inclusive lower bound on deed sale date.",
    )

    end = st.date_input(
        "Latest sale date",
        value=date.fromisoformat(summary["latest"]) if summary["latest"] else None,
        help="Inclusive upper bound on deed sale date.",
    )

    parcel = st.text_input(
        "Full parcel ID",
        help="Exact county PARID including leading zeros and unit suffix.",
    )

    municipality = st.text_input(
        "Municipality", help="Exact county municipality label, with case ignored."
    )

    decision = st.selectbox(
        "Market decision",
        ["All", "eligible", "excluded", "needs-review"],
        help="Eligibility is provisional and requires a county valid-sale label.",
    )

    area = st.selectbox(
        "Area evidence",
        ["All", "prior residential area", "later area proxy", "unusable or missing"],
        disabled=not linked,
        help="Classification and positive finished area from dated county observations.",
    )

    page = st.number_input(
        "Page",
        min_value=1,
        value=1,
        help="Each page contains up to 50 transfer rows ordered by sale date and deed reference.",
    )

    criteria = []

    params: list[object] = []

    for predicate, value in (
        ("sold>=?", start),
        ("sold<=?", end),
        ("parid=?", parcel),
        ("lower(municipality)=lower(?)", municipality),
        ("decision=?", None if decision == "All" else decision),
        ("area_evidence=?", None if area == "All" or not linked else area),
    ):
        if value:
            criteria.append(predicate)

            params.append(value)

    table = "linked" if linked else "events"

    fields = "parid,sold,recorded,municipality,amount,book,page,decision,reason" + (
        ",area_evidence" if linked else ""
    )

    with duckdb.connect(str(warehouse), read_only=True) as c:
        data = rows(
            c,
            f"SELECT {fields} FROM {table} WHERE {' AND '.join(criteria) or 'true'} ORDER BY sold DESC,parid,book,page,reason,amount,code,description,recorded LIMIT 50 OFFSET ?",
            [*params, (page - 1) * 50],
        )

    st.dataframe(
        data,
        hide_index=True,
        alt="Filtered local transaction records. Amount is the reported deed price and may cover several parcels.",
    )
