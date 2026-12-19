"""Read-only enriched sheriff property explorer and confirmed background operations."""

import json
from datetime import date
from decimal import Decimal
from pathlib import Path

import streamlit as st
from sqlalchemy import text
from sqlalchemy.engine import Connection
from sqlalchemy.orm import Session

from admin.jobs import JobRequest, Operation
from admin.ui import Context, action, introduction
from sheriff_pipeline.assessments.commands import reports_root
from sheriff_pipeline.assessments.models import MatchStatus
from sheriff_pipeline.assessments.review import ReviewAction, submit_review
from sheriff_pipeline.postgres import application_relation

SCOPES = {
    "Upcoming active sales": "upcoming_enriched_sale_properties",
    "All published sales": "current_enriched_sale_properties",
    "Historical snapshots": "historical_enriched_sale_properties",
}
NUMERIC = {
    "Minimum bedrooms": ("current_bedrooms", ">="),
    "Minimum full bathrooms": ("current_full_bathrooms", ">="),
    "Minimum living area (sq ft)": ("current_finished_living_area_sqft", ">="),
    "Maximum living area (sq ft)": ("current_finished_living_area_sqft", "<="),
    "Minimum lot area (sq ft)": ("current_lot_area_sqft", ">="),
    "Earliest year built": ("current_year_built", ">="),
    "Latest year built": ("current_year_built", "<="),
    "Minimum county value ($)": ("current_county_total_value", ">="),
    "Maximum county value ($)": ("current_county_total_value", "<="),
}
CORE = (
    "bedrooms",
    "full_bathrooms",
    "half_bathrooms",
    "finished_living_area_sqft",
    "lot_area_sqft",
    "year_built",
    "building_condition",
    "county_total_value",
)
type Row = dict[str, object]


def operations(context: Context) -> None:
    """Expose the worker's production CLI allowlist with normal confirmation."""
    introduction(
        context,
        "Assessment operations",
        "Load the county archive, check publication and evaluate sheriff parcels.",
        "COPY streams normalized batches into a temporary PostgreSQL table. A fingerprint identifies unchanged characteristics. Each complete export records membership. A changed parcel opens a dated history interval. A failed merge leaves the prior publication available.",
    )
    selected = st.selectbox(
        "Operation",
        [
            Operation.LOAD_PREVIEW,
            Operation.LOAD,
            Operation.LOAD_STATUS,
            Operation.LOAD_VALIDATE,
            Operation.COMPARE_RULES,
            Operation.LINK_PREVIEW,
            Operation.LINK,
            Operation.LINK_UNRESOLVED,
            Operation.LINK_RECHECK,
            Operation.COVERAGE,
        ],
        help="Previews calculate potential changes. Database writes require confirmation for this target.",
    )
    action(
        context,
        JobRequest(operation=selected, data_dir=context.data_dir),
        key="assessment-db-" + selected.name,
    )


def _fetch(c: Connection, sql: str, params: dict[str, object]) -> list[Row]:
    return [dict(row) for row in c.execute(text(sql), params).mappings()]


def _display(value: object) -> str:
    if value is None or value == "":
        return "Unavailable"
    if isinstance(value, Decimal):
        return format(value, ",f")
    return str(value)


def _facts(row: Row, fields: tuple[str, ...]) -> None:
    st.table(
        [
            {
                "Field": k.removeprefix("current_").replace("_", " ").capitalize(),
                "Value": _display(row.get(k)),
            }
            for k in fields
        ],
        alt="Available values and source omissions for this parcel",
    )


def _filters() -> tuple[list[str], dict[str, object]]:
    terms = ["true"]
    params: dict[str, object] = {}
    query = st.text_input("Search address, sale number or parcel", max_chars=120)
    if query:
        terms.append(
            "(property_address ILIKE :q OR sale_number ILIKE :q OR raw_parcel_id ILIKE :q OR county_parid ILIKE :q)"
        )
        params["q"] = "%" + query + "%"
    with st.expander("Property filters"):
        for label, column in (
            ("Municipality", "municipality"),
            ("ZIP code", "zip_code"),
            ("Property classification", "current_class_description"),
            ("Building condition", "current_building_condition"),
            ("Sale status", "sale_status"),
        ):
            word = st.text_input(label, max_chars=100)
            if word:
                terms.append(f"{column} ILIKE :{column}")
                params[column] = "%" + word + "%"
        day = st.date_input("Auction date", value=None)
        if isinstance(day, date):
            terms.append("sale_date=:auction")
            params["auction"] = day
        status = st.selectbox(
            "Match status", ["All", "No occurrence", *list(MatchStatus)]
        )
        if status != "All":
            if status == "No occurrence":
                terms.append("match_status IS NULL")
            else:
                terms.append("match_status=:status")
                params["status"] = status
        if st.checkbox("Residential parcels only"):
            terms.append("current_class_code='R'")
        missing = st.multiselect("Missing county attributes", CORE)
        for field in missing:
            terms.append(f"current_{field} IS NULL")
        for i, (label, (column, operator)) in enumerate(NUMERIC.items()):
            value = st.number_input(label, value=None, min_value=0, step=1)
            if value is not None:
                terms.append(f"{column} {operator} :n{i}")
                params[f"n{i}"] = value
    return terms, params


def _detail(c: Connection, row: Row) -> None:
    st.subheader("Property details")
    st.caption(
        "County characteristics come from the current published assessment. The auction and bid fields come from the sheriff snapshot."
    )
    sections = {
        "Overview": (
            "property_address",
            "municipality",
            "zip_code",
            "sale_number",
            "case_number",
            "sale_date",
            "sale_status",
            "county_parid",
            "match_status",
            "current_class_description",
        ),
        "House": tuple(
            "current_" + k
            for k in (
                "bedrooms",
                "full_bathrooms",
                "half_bathrooms",
                "total_rooms",
                "finished_living_area_sqft",
                "stories",
                "year_built",
                "building_style",
                "building_grade",
                "building_condition",
                "exterior_finish",
                "roof_type",
                "basement_type",
                "hvac_description",
                "basement_garage_spaces",
                "fireplace_stacks",
                "school_district",
            )
        ),
        "Land": (
            "current_lot_area_sqft",
            "current_use_description",
            "current_neighborhood",
            "current_municipality",
        ),
        "Financial": (
            "current_county_land_value",
            "current_county_building_value",
            "current_county_total_value",
            "current_local_total_value",
            "current_base_year_total_value",
            "cost_and_tax_bid",
            "auction_sale_price",
            "current_last_sale_price",
            "current_last_sale_date",
            "current_sale_validity_description",
        ),
        "Lineage": (
            "source_document_id",
            "source_page_number",
            "raw_parcel_id",
            "normalized_parcel_id",
            "county_parid",
            "match_method",
            "match_source_document_id",
            "current_source_document_id",
            "assessment_as_of_date",
        ),
    }
    for label, fields in sections.items():
        with st.expander(label, expanded=label == "Overview"):
            _facts(row, fields)
            if label == "Lineage":
                d = application_relation(c, "source_documents")
                doc = c.execute(
                    text(f"SELECT source_url FROM {d} WHERE id=:id"),
                    {"id": row["source_document_id"]},
                ).scalar_one()
                st.link_button(
                    "Open original sheriff PDF",
                    str(doc) + "#page=" + str(row["source_page_number"]),
                )
                st.link_button("Document explorer", "/documents")
                st.link_button("Assessment explorer", "/assessment-explorer")
                sources = application_relation(c, "assessment_source_documents")
                st.dataframe(
                    _fetch(
                        c,
                        f"SELECT id,original_filename,assessment_as_of_date,content_hash,downloaded_at FROM {sources} WHERE id IN (:match,:current)",
                        {
                            "match": row["match_source_document_id"],
                            "current": row["current_source_document_id"],
                        },
                    ),
                    alt="County files supporting the decision and current observation",
                )
                parcels = application_relation(c, "sale_property_parcels")
                reason = c.scalar(
                    text(f"SELECT match_reason FROM {parcels} WHERE id=:id"),
                    {"id": row["sale_property_parcel_id"]},
                )
                st.write("Decision explanation", _display(reason))
    with st.expander("Assessment and sheriff history"):
        parid = row.get("county_parid")
        if isinstance(parid, str) and parid:
            from sheriff_pipeline.transactions.explorer import property_history

            st.caption(
                "Recorded transaction history: up to 100 canonical events for this exact county PARID. Consideration is the whole deed amount; multiparcel prices are not allocated. Eligibility is provisional, and current assessments do not describe historical sale-time conditions."
            )
            st.dataframe(
                property_history(c, parid),
                hide_index=True,
                alt="Recorded event history for the exact linked county parcel, with whole-deed prices and source provenance",
            )
        if row.get("property_id") is not None:
            a = application_relation(c, "property_assessments")
            history = _fetch(
                c,
                f"SELECT * FROM {a} WHERE property_id=:id ORDER BY observed_from",
                {"id": row["property_id"]},
            )
            for i, item in enumerate(history):
                ignore = {
                    "id",
                    "record_hash",
                    "property_id",
                    "created_at",
                    "updated_at",
                    "observed_from",
                    "observed_until",
                    "assessment_source_document_id",
                }
                changed = [
                    f"{k}: {_display(history[i - 1][k])} to {_display(item[k])}"
                    for k in item
                    if k not in ignore and i and item[k] != history[i - 1][k]
                ]
                st.write(
                    f"{item['observed_from']} · "
                    + (", ".join(changed) if i else "First observed version")
                )
            observations = application_relation(c, "assessment_observations")
            sources = application_relation(c, "assessment_source_documents")
            st.dataframe(
                _fetch(
                    c,
                    f"SELECT d.id,d.original_filename,d.assessment_as_of_date FROM {observations} o JOIN {sources} d ON d.id=o.assessment_source_document_id WHERE o.property_id=:id ORDER BY d.assessment_as_of_date DESC",
                    {"id": row["property_id"]},
                ),
                alt="Files in which this county parcel was observed, including unchanged months",
            )
            m = application_relation(c, "sale_property_parcels")
            r = application_relation(c, "sale_records")
            p = application_relation(c, "sale_properties")
            st.dataframe(
                _fetch(
                    c,
                    f"SELECT DISTINCT r.id,r.sale_number,r.case_number,r.sale_date,r.source_document_id FROM {m} m JOIN {p} p ON p.id=m.sale_property_id JOIN {r} r ON r.id=p.sale_record_id WHERE m.property_id=:id AND (r.sale_date,r.id)<(:day,:sale) ORDER BY r.sale_date DESC,r.id DESC",
                    {
                        "id": row["property_id"],
                        "day": row["sale_date"],
                        "sale": row["sale_record_id"],
                    },
                ),
                alt="Sheriff appearances linked to the same county parcel",
            )
        else:
            st.info(
                "County history becomes available after an eligible parcel approval."
            )
        _audit(c, row.get("sale_property_parcel_id"))


def _audit(c: Connection, occurrence: object) -> None:
    history = application_relation(c, "parcel_match_history")
    if occurrence is not None:
        events = _fetch(
            c,
            f"SELECT created_at,decision_reason,decision_type,previous_match_status,new_match_status,performed_by,matching_rule_version FROM {history} WHERE sale_property_parcel_id=:id ORDER BY id DESC",
            {"id": occurrence},
        )
        st.dataframe(
            events, alt="Chronological parcel decisions, actors, rules and explanations"
        )


def explorer(context: Context) -> None:
    """Browse a bounded result window and drill into actual assessment evidence."""
    introduction(
        context,
        "Enriched Sheriff Properties",
        "Browse sheriff properties alongside their approved county assessment.",
        "Each row represents one sheriff property and parcel occurrence. Multi-parcel sales can repeat a bid. Compare auction amounts once per sale. Unavailable values indicate missing source or approval evidence. County assessments are tax values. The equivalent summary command is uv run sheriff-pipeline assessments enrichment-report.",
    )
    focus = st.query_params.get("property")
    if focus is not None:
        if st.button("Back to property explorer"):
            st.query_params.clear()
            st.rerun()
        ordinal = st.query_params.get("ordinal", "")
        if not focus.isdecimal() or (ordinal and not ordinal.isdecimal()):
            st.info("Invalid property selection.")
            return
        with context.engine().connect() as c:
            historical = application_relation(c, "historical_enriched_sale_properties")
            detail = _fetch(
                c,
                f"SELECT * FROM {historical} WHERE sale_property_id=:id AND source_ordinal IS NOT DISTINCT FROM CAST(:ordinal AS integer)",
                {"id": int(focus), "ordinal": int(ordinal) if ordinal else None},
            )
            if detail:
                st.subheader(_display(detail[0]["property_address"]))
                _detail(c, detail[0])
            else:
                st.info(
                    "This sheriff property or parcel occurrence is no longer available."
                )
        return
    scope = st.selectbox("Sale population", list(SCOPES))
    terms, params = _filters()
    mode = st.radio("Display", ["Property cards", "Data table"], horizontal=True)
    size = 12 if mode == "Property cards" else 50
    with context.engine().connect() as c:
        view = application_relation(c, SCOPES[scope])
        where = " AND ".join(terms)
        total = int(
            c.execute(
                text(f"SELECT count(*) FROM {view} WHERE {where}"), params
            ).scalar_one()
        )
        st.caption(f"{total:,} matching property / parcel rows")
        if not total:
            st.info("No sheriff properties match these filters in this population.")
            return
        page = st.number_input(
            "Page", min_value=1, max_value=max(1, (total + size - 1) // size), value=1
        )
        rows = _fetch(
            c,
            f"SELECT * FROM {view} WHERE {where} ORDER BY sale_date,sale_record_id,sale_property_id,source_ordinal NULLS FIRST LIMIT :size OFFSET :offset",
            {**params, "size": size, "offset": (page - 1) * size},
        )
        if not rows:
            return
        if mode == "Data table":
            st.dataframe(
                [
                    {
                        k: r[k]
                        for k in (
                            "property_address",
                            "sale_number",
                            "sale_date",
                            "municipality",
                            "zip_code",
                            "match_status",
                            "county_parid",
                            *("current_" + k for k in CORE),
                        )
                    }
                    for r in rows
                ],
                alt="Filtered sheriff properties and their currently verified county characteristics",
            )
        else:
            for i, row in enumerate(rows):
                if i % 2 == 0:
                    columns = st.columns(2)
                with columns[i % 2].container(border=True):
                    st.subheader(_display(row["property_address"]))
                    st.caption(
                        " · ".join(
                            _display(row[k])
                            for k in (
                                "municipality",
                                "zip_code",
                                "sale_date",
                                "sale_status",
                            )
                        )
                    )
                    st.write(
                        " · ".join(
                            f"{label} {_display(row[k])}"
                            for label, k in (
                                ("Beds", "current_bedrooms"),
                                ("Full baths", "current_full_bathrooms"),
                                ("Half baths", "current_half_bathrooms"),
                                ("Living sq ft", "current_finished_living_area_sqft"),
                            )
                        )
                    )
                    st.write(
                        " · ".join(
                            f"{label} {_display(row[k])}"
                            for label, k in (
                                ("Lot sq ft", "current_lot_area_sqft"),
                                ("Built", "current_year_built"),
                                ("Use", "current_use_description"),
                                ("Condition", "current_building_condition"),
                            )
                        )
                    )
                    st.caption(
                        " · ".join(
                            f"{label} {_display(row[k])}"
                            for label, k in (
                                ("County value $", "current_county_total_value"),
                                ("Cost and tax bid $", "cost_and_tax_bid"),
                                ("Match", "match_status"),
                            )
                        )
                    )
                    card_ordinal = row["source_ordinal"]
                    if st.button(
                        "View property details",
                        key=f"detail-{row['sale_property_id']}-{card_ordinal}",
                    ):
                        st.query_params.from_dict(
                            {
                                "property": str(row["sale_property_id"]),
                                "ordinal": str(card_ordinal)
                                if card_ordinal is not None
                                else "",
                            }
                        )
                        st.rerun()
        index = st.selectbox(
            "Inspect property on this page",
            range(len(rows)),
            format_func=lambda i: (
                f"{rows[i]['sale_number']} · {_display(rows[i]['property_address'])} · {_display(rows[i]['raw_parcel_id'])}"
            ),
        )
        _detail(c, rows[index])


def review(context: Context) -> None:
    """Inspect original evidence and confirm a single audited human decision."""
    st.caption(
        "Source: sale_property_parcels and parcel_match_history. Candidate evidence is the county observation used by the rule. Equivalent CLI: uv run sheriff-pipeline assessments match-status."
    )
    state = st.selectbox(
        "Decision filter", ["All", "Approved", "Flagged", *list(MatchStatus)]
    )
    page = st.number_input("Decision page", min_value=1, value=1)
    predicate = {
        "All": "true",
        "Approved": "match_status IN ('MATCHED','MANUALLY_VERIFIED') AND NOT requires_review",
        "Flagged": "requires_review",
    }.get(state, "match_status=:state")
    with context.engine().connect() as c:
        m = application_relation(c, "sale_property_parcels")
        rows = _fetch(
            c,
            f"SELECT * FROM {m} WHERE {predicate} ORDER BY id LIMIT 50 OFFSET :offset",
            {"state": state, "offset": (page - 1) * 50},
        )
        if not rows:
            st.info("No persisted decisions in this selection.")
            return
        index = st.selectbox(
            "Sheriff identifier occurrence",
            range(len(rows)),
            format_func=lambda i: (
                f"{rows[i]['id']} · {rows[i]['raw_parcel_id']} · {rows[i]['match_status']}"
            ),
        )
        row = rows[index]
        _facts(
            row,
            (
                "raw_parcel_id",
                "normalized_parcel_id",
                "match_status",
                "match_method",
                "match_reason",
                "matching_rule_version",
                "requires_review",
            ),
        )
        evidence = row["evidence"]
        if isinstance(evidence, dict):
            left, right = st.columns(2)
            left.write("Sheriff location")
            prop = application_relation(c, "sale_properties")
            origin = _fetch(
                c,
                f"""SELECT p.property_address,p.municipality,p.zip_code,r.source_page_number,d.source_url FROM {prop} p
                JOIN {application_relation(c, "sale_records")} r ON r.id=p.sale_record_id
                JOIN {application_relation(c, "source_documents")} d ON d.id=r.source_document_id WHERE p.id=:id""",
                {"id": row["sale_property_id"]},
            )
            if origin:
                left.json(origin[0])
                left.link_button(
                    "Open original PDF page",
                    str(origin[0]["source_url"])
                    + "#page="
                    + str(origin[0]["source_page_number"]),
                )
            else:
                hist = application_relation(c, "parcel_match_history")
                original = c.scalar(
                    text(
                        f"SELECT evidence->'sheriff_origin' FROM {hist} WHERE sale_property_parcel_id=:id ORDER BY id LIMIT 1"
                    ),
                    {"id": row["id"]},
                )
                left.json(original or evidence.get("sheriff", {}))
            right.write("County candidates")
            right.json(evidence.get("candidates", []))
            st.write("Conflicting fields", evidence.get("conflicts", []))
            if evidence.get("automated_review"):
                st.json(evidence["automated_review"])
        _audit(c, row["id"])
        if row["sale_property_id"] is not None:
            _manual_review(context, c, row)


@st.cache_data(max_entries=2)
def _comparison_index(report: Path) -> dict[int, dict[str, object]]:
    """Index one immutable local comparison for the live review queue."""
    return {
        int(entry["occurrence"]): entry
        for entry in json.loads(report.read_bytes())
        if entry["occurrence"] is not None
    }


def _manual_review(context: Context, c: Connection, row: Row) -> None:
    """Pin the review form to the displayed audit event and county publication."""
    occurrence = int(str(row["id"]))
    source = c.execute(
        text(
            f"SELECT id,content_hash FROM {application_relation(c, 'assessment_source_documents')} WHERE is_current"
        )
    ).first()
    if source is None:
        st.info("Publish a county assessment to review a parcel.")
        return
    event = int(
        c.scalar(
            text(
                f"SELECT max(id) FROM {application_relation(c, 'parcel_match_history')} WHERE sale_property_parcel_id=:id"
            ),
            {"id": occurrence},
        )
    )
    report = max(
        reports_root(context.data_dir).glob("*/occurrences.json"), default=None
    )
    st.caption(
        "Run assessments compare-rules to save the current proposal. The comparison is dated evidence. Confirm the original PDF and current county parcel before saving."
    )
    if report:
        entry = _comparison_index(report).get(occurrence)
        if entry and entry.get("county_hash") == source.content_hash:
            st.write("Latest local rule comparison", entry["reason"])
            st.caption(
                f"Comparison date · {entry.get('comparison_date', 'See comparison report')} · Persisted status at comparison · {entry.get('before')}"
            )
            with st.expander(
                "Normalized components, transformations and candidate conflicts"
            ):
                st.json(entry["evidence"])
    if context.learning:
        st.info(
            "Compare the original PDF page with the current county situs. A shorthand ID needs a unique zero-suffix parcel, corroborating ZIP, municipality, ward and street, compatible use and an unshared situs. Verify confirms one identity. Correct selects a different documented parcel. Reject removes the association. Leave unresolved holds it for review. Each saved change records your name, reason and evidence in the audit history."
        )
    prefix = f"review-{occurrence}-{source.id}-{event}"
    labels: list[str] = [item.value for item in ReviewAction]
    choice = ReviewAction(st.selectbox("Review action", labels, key=prefix + "action"))
    parid = ""
    valid = True
    if choice in {ReviewAction.VERIFY, ReviewAction.CORRECT}:
        parid = (
            st.text_input(
                "Full county PARID",
                key=prefix + "parcel",
                help="Enter the complete county identifier, including its suffix, to see the candidate before confirming.",
            )
            .strip()
            .upper()
        )
        candidates = (
            _fetch(
                c,
                f"SELECT county_parid,house_number,street_name,unit,municipality,zip_code,class_code,use_description FROM {application_relation(c, 'current_property_assessments')} WHERE county_parid=:parid",
                {"parid": parid},
            )
            if parid
            else []
        )
        valid = bool(candidates)
        if candidates:
            st.write("County parcel selected for human review", candidates[0])
    with st.form(prefix + choice.value + parid):
        reviewer = st.text_input("Reviewer name")
        reason = st.text_area("Evidence and reason for this decision")
        confirmed = st.checkbox(
            f"Confirm {choice.value.lower()} for occurrence {occurrence} in {context.target()}"
        )
        submitted = st.form_submit_button("Save this decision", disabled=not valid)
    if submitted:
        if not confirmed:
            st.warning("Confirm the selected action before saving.")
            return
        c.rollback()
        try:
            with Session(c) as session, session.begin():
                changed = submit_review(
                    session,
                    occurrence,
                    source.id,
                    event,
                    choice,
                    parid,
                    reviewer,
                    reason,
                )
        except ValueError as exc:
            st.warning(str(exc))
        else:
            st.success(
                "Decision recorded."
                if changed
                else "This decision is already recorded."
            )
            st.rerun()
