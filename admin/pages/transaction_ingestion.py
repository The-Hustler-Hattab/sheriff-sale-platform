"""Self-documenting transaction jobs, reports and bounded PostgreSQL exploration."""

import json
from datetime import date
from decimal import Decimal, InvalidOperation

import streamlit as st
from sqlalchemy import text

from admin.jobs import JobRequest, Operation
from admin.ui import Context, action
from sheriff_pipeline.postgres import application_relation
from sheriff_pipeline.transactions.explorer import TransactionFilters, browse
from sheriff_pipeline.transactions.models import Eligibility


def management(context: Context) -> None:
    """Run only explicitly triggered jobs through the existing confirmation system."""
    st.subheader("Transaction ingestion management")
    st.caption(
        "Load complete county releases from the local archive. Source observations remain immutable; market classifications are provisional. Progress and errors appear in the existing Jobs page."
    )
    archives = sorted(
        p
        for p in (context.data_dir / "raw/transactions").rglob("*")
        if p.is_file() and p.suffix.lower() in (".csv", ".zip", ".gz")
    )
    selected = st.selectbox(
        "Transaction source archive",
        [None, *archives],
        format_func=lambda p: (
            str(p.relative_to(context.data_dir)) if p else "Current combined archive"
        ),
        help="Select one complete release. Annual and combined files are reconciled; they are never concatenated.",
        key="tx-archive",
    )
    expected = st.number_input(
        "Independent source record count",
        min_value=0,
        value=0,
        help="Leave zero for verified official archives. Local files require a positive independently established completeness count before publication.",
        key="tx-expected",
    )
    for operation in (
        Operation.TX_PREVIEW,
        Operation.TX_INGEST,
        Operation.TX_STATUS,
        Operation.TX_VALIDATE,
    ):
        action(
            context,
            JobRequest(
                operation=operation,
                data_dir=context.data_dir,
                transaction_path=selected,
                expected_records=expected or None,
            ),
            key=f"tx-{operation.name}",
        )
    reports = sorted(
        (context.data_dir / "reports/transactions/ingestion").glob("*.json"),
        reverse=True,
    )
    if reports:
        report = st.selectbox(
            "Ingestion report",
            reports,
            format_func=lambda p: p.name,
            help="Timestamped local evidence: actual counts, source hash, rule version, timings and resource measurements.",
            key="tx-ingestion-report",
        )
        with st.expander("Report measurements and provenance"):
            st.json(json.loads(report.read_bytes()))
            st.download_button(
                "Download ingestion report",
                report.read_bytes(),
                file_name=report.name,
                mime="application/json",
            )


def database_explorer(context: Context) -> None:
    """Offer explicit, bounded published-event queries and source lineage drilldown."""
    st.subheader("Published transaction explorer")
    st.caption(
        "One row represents one canonical event. Consideration is the whole deed amount, never an individual parcel price. Current assessments are not historical sale-time characteristics. Missing or conflicting prices remain unavailable."
    )
    with st.form("tx-filters"):
        parcel = st.text_input(
            "Complete county PARID",
            help="Exact original identifier, preserving leading zeros and condominium suffixes.",
            key="tx-parcel",
        )
        address = st.text_input(
            "Source address contains",
            help="Search FULL_ADDRESS in the event's selected source; no address-based parcel matching.",
        )
        municipality = st.text_input(
            "Municipality",
            help="Exact source MUNIDESC, case-insensitive. Blank includes all.",
        )
        zip_code = st.text_input(
            "ZIP code", help="Exact source PROPERTYZIP text. Blank includes all."
        )
        instrument = st.text_input(
            "Instrument code",
            help="Exact INSTRTYP code, such as DE. Blank includes all.",
        )
        eligibility = st.selectbox(
            "Provisional eligibility",
            ["All", *Eligibility],
            help="County-derived preview-v1 decisions; eligible does not mean independently verified.",
        )
        start = st.date_input(
            "Sale date from",
            value=None,
            min_value=date(1800, 1, 1),
            help="Inclusive source SALEDATE. Blank applies no lower bound.",
        )
        end = st.date_input(
            "Sale date through",
            value=None,
            min_value=date(1800, 1, 1),
            help="Inclusive source SALEDATE. Blank applies no upper bound.",
        )
        minimum = st.text_input(
            "Minimum deed consideration",
            help="Decimal dollars at event grain. Blank includes unavailable amounts.",
        )
        maximum = st.text_input(
            "Maximum deed consideration",
            help="Decimal dollars at event grain, not a parcel allocation.",
        )
        participation = st.selectbox(
            "Parcel participation",
            ["All", "Single parcel", "Multiple parcels"],
            help="Filter by the number of retained parcel relationships, independently of county validation code.",
        )
        unresolved = st.checkbox(
            "Unresolved or conflicting only",
            help="Includes uncertain event identities and any parcel without a canonical property match.",
        )
        page = st.number_input(
            "Results page",
            min_value=1,
            max_value=100000,
            value=1,
            help="Fifty events per page, ordered by descending stable event ID.",
        )
        submitted = st.form_submit_button("Search published transactions")
    if submitted:
        try:
            filters = TransactionFilters(
                parcel=parcel.strip(),
                address=address.strip(),
                municipality=municipality.strip(),
                zip_code=zip_code.strip(),
                instrument=instrument.strip(),
                eligibility=None if eligibility == "All" else Eligibility(eligibility),
                start=start if isinstance(start, date) else None,
                end=end if isinstance(end, date) else None,
                minimum=Decimal(minimum) if minimum else None,
                maximum=Decimal(maximum) if maximum else None,
                multiparcel=participation == "Multiple parcels",
                single_parcel=participation == "Single parcel",
                unresolved=unresolved,
                page=page,
            )
        except (ValueError, InvalidOperation):
            st.error("Enter valid decimal price bounds and filter values.")
            return
        st.session_state["tx-last-filters"] = filters.model_dump_json()
    previous = st.session_state.get("tx-last-filters")
    if isinstance(previous, str):
        with context.engine().connect() as c:
            c.execute(text("SET TRANSACTION READ ONLY"))
            c.execute(text("SET LOCAL statement_timeout='30s'"))
            records = browse(c, TransactionFilters.model_validate_json(previous))
            st.dataframe(
                records,
                hide_index=True,
                alt="Published event results with whole-deed consideration, provisional classification and source provenance",
            )
            if not records:
                st.info("No events match this page and these filters.")
                return
            event = st.selectbox(
                "Event evidence",
                [int(str(r["id"])) for r in records],
                help="Read source observations, parcel relationships and classification revisions for one event.",
            )
            for table, caption in (
                (
                    "transaction_source_rows",
                    "Original observations: one row per source record; reported prices may repeat across parcels.",
                ),
                (
                    "transaction_parcels",
                    "Parcel relationships: allocated consideration remains unavailable without independent evidence.",
                ),
                (
                    "transaction_classifications",
                    "Decision history: provisional classifications retain their source lineage and rule version.",
                ),
            ):
                with st.expander(caption):
                    data = c.execute(
                        text(
                            f"SELECT * FROM {application_relation(c, table)} WHERE transaction_id=:id ORDER BY id DESC LIMIT 100"
                        ),
                        {"id": event},
                    )
                    st.dataframe(
                        [dict(r) for r in data.mappings()], hide_index=True, alt=caption
                    )
                    st.caption(
                        "Newest 100 evidence records at most; use CLI/database queries for full history."
                    )
