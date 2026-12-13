"""Explore a dated read-only parcel investigation report before human review."""

import json
from pathlib import Path

import streamlit as st

from admin.assessment_data import mapping, records
from admin.ui import Context
from sheriff_pipeline.assessments.commands import reports_root
from sheriff_pipeline.assessments.investigation import ReviewGroup


@st.cache_data(max_entries=1)
def _entries(path: Path) -> list[dict[str, object]]:
    """Read frozen occurrence evidence, including newly proposed occurrences."""
    return records(json.loads(path.read_bytes()))


def evidence_panel(context: Context) -> None:
    """Filter saved occurrences and compare original pages and parcel-specific evidence."""
    st.caption(
        "Source: the latest local assessments compare-rules report. Filters apply to its frozen sheriff snapshots and county publication."
    )
    report: Path | None = max(
        reports_root(context.data_dir).glob("*/occurrences.json"), default=None
    )
    if report is None:
        st.info(
            "Generate the report with uv run sheriff-pipeline assessments compare-rules."
        )
        return
    entries = _entries(report)
    if not entries or "review_groups" not in entries[0]:
        st.info(
            "Generate a Phase 2.6 comparison to inspect county membership and review groups."
        )
        return
    if context.learning:
        st.info(
            "A padded PARID proposes a lookup. An exact county member can still have uncertain unit, street or land-use evidence. Shared situs lists separate parcels at one address. Vacancy describes use; it cannot establish a missing house number. Recurring conflicts compare what each dated PDF actually reported. Use Inspect persisted parcel decisions for an audited single-occurrence review."
        )
    scope = st.selectbox(
        "Snapshot population",
        ["Upcoming", "Published", "All snapshots"],
        help="Upcoming means active published listings on or after the comparison date.",
    )
    group = st.selectbox(
        "Investigation group",
        ["All", *[g.value for g in ReviewGroup]],
        help="Groups overlap. Each row retains its original sheriff ordinal.",
    )
    disposition = st.selectbox(
        "Proposed linkage",
        ["Unresolved", "Approved", "Either"],
        help="Approved uses the proposed effective decision, including preserved manual reviews.",
    )
    filtered = [
        r
        for r in entries
        if (
            scope == "All snapshots"
            or r.get("upcoming" if scope == "Upcoming" else "published")
        )
        and (
            group == "All"
            or isinstance(groups := r.get("review_groups"), list)
            and group in groups
        )
        and (
            disposition == "Either"
            or bool(r.get("proposed_approval")) == (disposition == "Approved")
        )
    ]
    st.caption(
        f"{len(filtered):,} occurrences · comparison date {entries[0].get('comparison_date')} · county SHA-256 {entries[0].get('county_hash')}"
    )
    if not filtered:
        return
    index = st.selectbox(
        "Occurrence to investigate",
        range(len(filtered)),
        format_func=lambda i: (
            f"{filtered[i].get('sale_number')} · {filtered[i]['raw']} · occurrence {filtered[i]['occurrence']}"
        ),
    )
    row = filtered[index]
    facts = mapping(row["evidence"])
    st.write("Persisted decision", row["before"], "Proposed decision", row["after"])
    st.caption(
        f"Persisted approved county property ID · {row['prior_property'] if row['persisted_approval'] else 'None'} · Proposed approved county property ID · {row['proposed_property'] if row['proposed_approval'] else 'None'}"
    )
    st.write("Decision evidence", row["reason"])
    if facts.get("extended_id"):
        st.write(
            "Extended comparison",
            facts["extended_id"],
            facts.get("extended_disposition"),
        )
        if facts.get("colliding_spellings"):
            st.write("Competing printed spellings", facts["colliding_spellings"])
        with st.expander("County PARIDs with the same stem"):
            st.write(facts.get("diagnostic_stem_parids", []))
    for candidate in records(facts.get("candidates")):
        st.write("County candidate", candidate["parid"])
        st.table(
            [
                {
                    "Field": name,
                    "Sheriff": str(
                        mapping(facts.get("sheriff")).get(name) or "Unavailable"
                    ),
                    "County": str(candidate.get(name) or "Unavailable"),
                }
                for name in ("address", "municipality", "zip")
            ],
            alt="Original sheriff and county location fields for this candidate",
        )
        st.write(
            "Parcel use",
            candidate.get("use_description"),
            "County unit",
            candidate.get("unit") or "Unavailable",
        )
        if facts.get("vacancy_annotation"):
            st.write(
                "Vacancy check",
                {
                    "County reports vacant use": candidate.get("vacant_use"),
                    "Sheriff house number": facts.get("sheriff_number_state"),
                    "County house number": candidate.get("county_number_state"),
                    "Street agrees": candidate.get("same_normalized_street"),
                    "Positive number agrees": candidate.get("same_positive_number"),
                },
            )
            st.caption(
                "A vacant parcel is outside residential feature completeness. A missing or zero number cannot establish its identity."
            )
        neighbors = records(candidate.get("co_located_parcels"))
        if neighbors:
            st.dataframe(
                neighbors,
                hide_index=True,
                alt="County parcels sharing this situs and ZIP, with their own class, use and unit",
            )
    pages = [r for r in entries if r["raw"] == row["raw"]]
    current = next(
        i
        for i, r in enumerate(pages)
        if (r["property"], r["ordinal"]) == (row["property"], row["ordinal"])
    )
    source = st.selectbox(
        "Source page for this printed identifier",
        range(len(pages)),
        index=current,
        key=f"parcel-source-{row['property']}-{row['ordinal']}",
        format_func=lambda i: (
            f"{pages[i].get('source_date')} · {pages[i].get('case')} · page {pages[i]['page']} · occurrence {pages[i]['occurrence']}"
        ),
        help="Compare the original sheriff location from each occurrence independently.",
    )
    selected = pages[source]
    st.write(
        "Printed location in selected snapshot",
        mapping(selected["evidence"]).get("sheriff"),
    )
    st.link_button(
        "Open selected PDF page", f"{selected['pdf']}#page={selected['page']}"
    )
