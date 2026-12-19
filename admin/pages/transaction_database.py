"""Read-only permanent transaction inventory and bounded row exploration."""

import streamlit as st
from sqlalchemy import inspect, text

from admin.ui import Context
from sheriff_pipeline.postgres import (
    TRANSACTION_TABLES,
    application_relation,
    configured_schema,
    revision_status,
)


def overview(context: Context) -> None:
    """Explain the event grain and display at most fifty records from a selected table."""
    st.subheader("Permanent transaction database")
    st.caption(
        "Browse the permanent transaction architecture. Deed consideration belongs to one event. Parcel prices require explicit allocation evidence. Classification history retains each decision and its source observation. Use ingestion management to publish complete archives."
    )
    with st.expander("Transaction architecture", expanded=context.learning):
        st.code(
            "transaction_sources → transaction_source_rows → property_transactions\nproperty_transactions → transaction_parcels → properties\ntransaction_source_rows → transaction_classifications ← property_transactions",
            language=None,
        )
        st.caption(
            "Source revisions can overlap. A deed reference supplies candidate identity evidence. Market candidates include provisional decisions. Historical area requires a separate dated assessment join."
        )
    if not st.checkbox(
        "Read permanent transaction tables",
        key="tx-db-read",
        help="Run read-only catalog and bounded row queries against the configured database.",
    ):
        return
    with context.engine().connect() as conn, conn.begin():
        conn.execute(text("SET TRANSACTION READ ONLY"))
        conn.execute(text("SET LOCAL statement_timeout='10s'"))
        status = revision_status(conn)
        st.caption(
            f"Installed revisions {status.current} · Pending migrations {status.pending}"
        )
        existing = set(inspect(conn).get_table_names(schema=configured_schema(conn)))
        if not set(TRANSACTION_TABLES) <= existing:
            st.info(
                "Transaction migration is pending. Apply the documented CLI upgrade to create the tables."
            )
            return
        selected = st.selectbox(
            "Transaction table",
            TRANSACTION_TABLES,
            help="Select source releases, observations, events, parcel relationships or decision history.",
        )
        relation = application_relation(conn, selected)
        size = conn.scalar(
            text("SELECT pg_total_relation_size(:relation)"), {"relation": relation}
        )
        st.caption(
            f"Table and index storage {size} bytes. Showing the newest 50 rows by identifier."
        )
        result = conn.execute(
            text(f"SELECT * FROM {relation} ORDER BY id DESC LIMIT 50")
        )
        records = [dict(row) for row in result.mappings()]
        if records:
            st.dataframe(
                records,
                alt="Latest records in the selected permanent transaction table",
                hide_index=True,
            )
        else:
            st.info(
                "The transaction table is empty. Preview a complete source before ingestion."
            )
