"""Explain completed historical price adjustments and launch explicit local jobs."""

from datetime import datetime
from decimal import Decimal

import pandas as pd
import streamlit as st
from pydantic import BaseModel

from admin.jobs import JobRequest, Operation
from admin.pages.transaction_market import table
from admin.ui import Context, action
from sheriff_pipeline.assessments.csv_layout import file_hash
from sheriff_pipeline.transactions.price_evidence import ListingManifest
from sheriff_pipeline.transactions.price_indexes import Quarter


class SeriesDescription(BaseModel):
    """Series identity and observed vintage displayed beside every result."""

    series_id: str
    provider: str
    geography: str
    vintage: str
    seasonal_adjustment: str
    first_complete_quarter: str
    last_complete_quarter: str


class CapstoneSummary(BaseModel):
    """Independent area counts for the documented pre-listing cohort."""

    status: str
    membership: dict[str, int] | None = None
    pre_listing: dict[str, int] | None = None


class SensitivitySummary(BaseModel):
    """Both CPI measures on exactly the same eligible sale IDs."""

    matched_events: int
    matched_parcels: int
    nominal_median: Decimal | None
    northeast_median: Decimal | None
    middle_atlantic_median: Decimal | None
    median_paired_difference: Decimal | None


class PriceReport(BaseModel):
    """Validated small report header; no sale records loaded on normal reruns."""

    version: str
    created_at: datetime
    reference_quarter: str
    limitations: str
    flags: list[str]
    indexes: list[SeriesDescription]
    d610: CapstoneSummary
    cpi_sensitivity: SensitivitySummary


def price_controls(context: Context) -> None:
    """Reuse allowlisted background jobs; page rendering never executes an adjustment."""
    root = context.data_dir
    market = sorted(
        (root / "reports/transactions/market-validation").glob("*/summary.json"),
        reverse=True,
    )
    if not market:
        st.info(
            "A completed Phase 3.4 market preview is required before price adjustment."
        )
        return
    selected = st.selectbox(
        "Frozen market cohort",
        market,
        key="price-market",
        format_func=lambda p: p.parent.name,
        help="Select eligible events from this specific hashed Phase 3.4 report. Counts are recalculated, not assumed from the reference run.",
    )
    indexes = sorted(
        (root / "raw/transactions/price-indexes").glob("*/manifest.json"), reverse=True
    )
    archive = st.selectbox(
        "Index snapshot",
        [None, *indexes],
        key="price-index-archive",
        format_func=lambda p: p.parent.name if p else "Download official snapshots",
        help="Archived snapshots support reproducible offline replay. A fresh download can include historical revisions.",
    )
    digest = file_hash(selected)
    listings = [
        p
        for p in sorted(
            (root / "derived/transactions/price-listings").glob("*/manifest.json"),
            reverse=True,
        )
        if ListingManifest.model_validate_json(p.read_bytes()).market_manifest_sha256
        == digest
    ]
    listing = st.selectbox(
        "Listing-date evidence",
        [None, *listings],
        key="price-listings",
        format_func=lambda p: (
            p.parent.name if p else "Fetch approved listing dates (read only)"
        ),
        help="Use an archived supplement tied to the chosen market report, or read approved dates in a new read-only snapshot. Sale prices remain frozen.",
    )
    skip = st.checkbox(
        "Skip database access",
        key="price-skip-db",
        help="With an archived listing supplement, the whole replay is local. Without one, D610 is explicitly unavailable; membership alone never supplies a cutoff.",
    )
    reference = st.text_input(
        "Reference quarter (optional)",
        key="price-reference",
        placeholder="2026Q3",
        help="Leave blank for the latest complete FHFA/Northeast CPI common quarter. A future or missing reference is flagged and affected prices remain unavailable.",
    ).strip()
    if reference:
        try:
            reference = str(Quarter.parse(reference))
        except ValueError as exc:
            st.error(str(exc))
            return
    action(
        context,
        JobRequest(
            operation=Operation.TX_ADJUST,
            data_dir=root,
            market_evidence=selected.parent,
            index_archive=archive.parent if archive else None,
            listing_evidence=listing.parent if listing else None,
            reference_quarter=reference or None,
            price_skip_db=skip,
        ),
        key="price-adjust",
    )


def price_reports(context: Context) -> None:
    """Expose series metadata, matched denominators and capstone limitations together."""
    st.subheader("Historical price adjustment")
    st.caption(
        "FHFA expresses regional housing-market change; CPI expresses consumer purchasing power. Neither estimates an individual property's appreciation. Original nominal prices are preserved."
    )
    if st.toggle(
        "Configure a price-adjustment run",
        key="price-configure",
        help="Reveal explicit background-job controls. Opening this panel or viewing a report never launches work.",
    ):
        price_controls(context)
    reports = sorted(
        (context.data_dir / "reports/transactions/price-adjustments").glob(
            "*/summary.json"
        ),
        reverse=True,
    )
    if not reports:
        st.info(
            "No completed price-adjustment report. Configure an explicit run above or use transactions adjust-prices."
        )
        return
    selected = st.selectbox(
        "Price-adjustment report",
        reports,
        key="price-report",
        format_func=lambda p: p.parent.name,
        help="Select an immutable completed report. Index vintage and reference quarter may differ between runs.",
    )
    report = PriceReport.model_validate_json(selected.read_bytes())
    st.caption(
        f"Reference {report.reference_quarter} · {report.version} · Generated {report.created_at.isoformat()}"
    )
    st.dataframe(
        pd.DataFrame([s.model_dump() for s in report.indexes]),
        hide_index=True,
        alt="Housing and inflation series, geographic coverage, retrieved vintage and complete-quarter coverage",
    )
    for flag in report.flags:
        st.warning(flag)
    st.caption(report.limitations)
    views = {
        "Coverage and matched medians": (
            "coverage",
            "Each nominal/adjusted median uses the same sale IDs for that series. Different series may have different denominators; unavailable prices are null, never zero.",
        ),
        "Missing periods": (
            "gaps",
            "Unavailable sale quarters by index geography and year. CPI requires all three months. No missing month or quarter is interpolated.",
        ),
        "Annual comparisons": (
            "year_comparisons",
            "Nominal and adjusted medians within each sale year use only matching covered sale IDs. Changes in property mix remain possible.",
        ),
    }
    choice = st.selectbox(
        "Price analysis table",
        list(views),
        key="price-table",
        help="Choose coverage, gaps or annual matched comparisons from the saved report; no database queries are issued.",
    )
    name, explanation = views[choice]
    st.caption(explanation)
    path = selected.parent / f"{name}.json"
    st.dataframe(table(path, path.stat().st_mtime), hide_index=True, alt=explanation)
    st.caption(
        "CPI sensitivity: Northeast versus Middle Atlantic on identical sale IDs from 2018Q1 onward, at the same reference quarter. The paired difference is Middle Atlantic minus Northeast."
    )
    st.dataframe(
        pd.DataFrame([report.cpi_sensitivity.model_dump(mode="json")]),
        hide_index=True,
        alt="Matched CPI sensitivity denominator, medians and paired price difference",
    )
    st.caption(
        "D610 uses strict sale-before-listing cutoffs. Historical residential area and later-area proxies are counted independently; proxies never satisfy historical feature readiness. Phase 3.1B remains deferred."
    )
    if report.d610.pre_listing is None:
        st.info(report.d610.status)
    else:
        st.dataframe(
            pd.DataFrame(
                [
                    {
                        "stage": "documented membership",
                        **(report.d610.membership or {}),
                    },
                    {"stage": "strictly before listing", **report.d610.pre_listing},
                ]
            ),
            hide_index=True,
            alt="Documented sheriff-listed eligibility before and after the listing cutoff, with separate historical area and proxy counts",
        )
