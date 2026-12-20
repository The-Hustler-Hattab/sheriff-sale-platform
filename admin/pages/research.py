"""Private research mapping verification and coverage controls."""

import streamlit as st
from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError

from admin.ui import Context
from sheriff_pipeline.research_links import (
    Mapping,
    MappingConflict,
    coverage,
    database,
    import_rows,
    log,
    review,
    save,
)
from sheriff_public.research import PROVIDERS, Category, enabled


def page(context: Context) -> None:
    """Operate the separately configured loopback research publication."""
    st.title("External property links")
    st.caption(
        "Private development publisher · changes affect the next public request. Deterministic map and search links use the current published situs. Verification records describe individual properties and units."
    )
    st.dataframe(
        [
            {"Provider": p.label, "Enabled here": enabled(k), "Destination": p.home}
            for k, p in PROVIDERS.items()
        ],
        hide_index=True,
    )
    st.caption(
        "Enablement reflects this process environment. Match the public API environment to apply the same switches."
    )
    month = st.text_input(
        "Auction month",
        placeholder="YYYY-MM",
        help="Optional printed auction month. Leave empty for all dates.",
    )
    if st.button("Audit coverage"):
        try:
            with database() as c:
                audit_result = coverage(c, month or None)
            st.write("Coverage by provider")
            st.caption(
                "Latest advertised month, all historical occurrences and distinct verified properties use different denominators. Address and parcel searches count lookup links. Only direct links identify a verified provider page."
            )
            st.dataframe(
                [
                    {
                        "Scope": scope,
                        "Provider": PROVIDERS[key].label,
                        "Records": sum(counts.values()),
                        "Direct": counts["direct_property"],
                        "Coordinate": counts["coordinate"],
                        "Address search": counts["address_search"],
                        "Parcel search": counts["parcel_search"],
                        "Homepage": counts["provider_homepage"],
                        "Official PDF": counts["source_document"],
                        "Unavailable": counts["unavailable"],
                    }
                    for scope, providers in audit_result["scopes"].items()
                    for key, counts in providers.items()
                ],
                hide_index=True,
            )
            with st.expander("Monthly totals and input quality"):
                st.json(
                    {
                        "input_quality": audit_result["totals"],
                        "auction_months": audit_result["months"],
                    },
                    expanded=False,
                )
        except (ValueError, SQLAlchemyError):
            st.error("Check the development publisher connection and migration 004.")
    st.caption(
        "Counts come from published occurrences. Distinct properties use the latest occurrence per verified county identity. Homepage counts measure generic navigation. Monthly groups count occurrences."
    )
    if st.button("Review verification history and failures"):
        try:
            with database() as c:
                st.json(review(c), expanded=False)
        except (ValueError, SQLAlchemyError):
            st.error("The private verification registry is unavailable.")
    st.caption(
        "The conflict count covers rejected competing mappings recorded by the importer or dashboard. History includes the latest 200 mapping versions and 30 operations. Review attestations older than one year against authorized evidence."
    )
    mode = st.radio(
        "Mapping operation",
        ["Verify or edit", "Disable", "Import CSV"],
        horizontal=True,
    )
    with st.form("external-verification"):
        file = None
        if mode == "Import CSV":
            file = st.file_uploader(
                "Authorized mappings CSV",
                type=["csv"],
                help="Use the documented UTF-8 header. The complete file commits together.",
            )
        else:
            pid = st.number_input("Verified county property ID", min_value=1, step=1)
            pin = st.text_input(
                "Canonical county parcel ID",
                help="Copy the exact identifier including leading zeros.",
            )
            provider = st.selectbox(
                "Provider",
                [k for k, p in PROVIDERS.items() if p.category == Category.MARKET],
            )
            url = st.text_input(
                "Canonical property URL",
                help="Confirm the street, unit and county parcel before attesting.",
            )
            source = st.text_input(
                "Verification source",
                help="Record the authorized reference used to confirm the match.",
            )
        replace = st.checkbox("Replace an existing verified URL after review")
        confirmed = st.checkbox("I confirm this change to the development publication")
        submitted = st.form_submit_button("Apply mapping operation")
    if not submitted:
        return
    if not confirmed:
        st.warning("Confirm the development change before applying it.")
        return
    try:
        from datetime import UTC, datetime

        with database() as c:
            if mode == "Import CSV":
                if file is None:
                    raise ValueError("Choose a CSV file.")
                result = str(
                    import_rows(c, file.getvalue().decode("utf-8-sig"), replace)
                )
            else:
                m = Mapping.model_validate(
                    {
                        "property_id": pid,
                        "county_parid": pin,
                        "provider": provider,
                        "url": url,
                        "verification_source": source,
                        "match_method": "manual",
                        "verified_at": datetime.now(UTC),
                        "is_active": mode != "Disable",
                    }
                )
                result = save(c, m, replace)
            log(c, mode, "success", result)
        st.success(result)
    except (ValueError, ValidationError, SQLAlchemyError) as e:
        try:
            with database() as c:
                log(
                    c,
                    mode,
                    "conflict" if isinstance(e, MappingConflict) else "failed",
                    "Rejected change. Check parcel, provider, duplicate identifiers and authorization evidence.",
                )
        except (ValueError, SQLAlchemyError):
            pass
        st.error(
            str(e)
            if isinstance(e, ValueError)
            else "Database change failed and was rolled back."
        )
