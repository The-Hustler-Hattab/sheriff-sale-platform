"""Local-only market validation report browser; no operational writes or queries."""

import json
from pathlib import Path

import pandas as pd
import streamlit as st
from pydantic import BaseModel

from sheriff_pipeline.transactions.market_rules import PreviewEvent


class ReportHeader(BaseModel):
    """Validate the report metadata used by the dashboard."""

    rule_version: str
    policy: str
    dictionary_status: str
    sampling: str
    snapshot: dict[str, str | int]


class SampleEvent(PreviewEvent):
    """Keep the reproducible sample category alongside the individual decision."""

    category: str


@st.cache_data(max_entries=12)
def table(path: Path, modified: float) -> pd.DataFrame:
    """Cache small completed aggregate tables, invalidating changed local files."""
    return pd.read_json(path, dtype=False)


def market_report(root: Path) -> None:
    """Explain proposed decisions using aggregate outputs and private samples."""
    st.subheader("Market validation preview")
    st.caption(
        "Read-only saved reports from one PostgreSQL snapshot. Viewing this section never starts an audit or changes eligibility. Counts are canonical events, not source rows."
    )
    reports = sorted(
        (root / "reports/transactions/market-validation").glob("*/summary.json"),
        reverse=True,
    )
    if not reports:
        st.info(
            "No completed market preview. Run `uv run sheriff-pipeline transactions market-preview` locally to create one."
        )
        return
    path = st.selectbox(
        "Market audit snapshot",
        reports,
        format_func=lambda p: p.parent.name,
        key="market-audit-snapshot",
        help="Select a completed immutable local report. It may predate the currently published data.",
    )
    report = ReportHeader.model_validate_json(path.read_bytes())
    st.caption(
        f"Rule {report.rule_version} · Snapshot {report.snapshot['at']} · PostgreSQL read-only: {report.snapshot['read_only']}"
    )
    st.write(report.policy)
    st.warning(report.dictionary_status)
    views = {
        "Cohort counts": (
            "cohorts",
            "Countywide and documented sheriff-listed cohorts overlap. Distinct parcels are counted within each row and cannot be added across decisions. Deed amounts count once per coherent canonical event; only eligible single-parcel events contribute individual prices.",
        ),
        "Exact transitions": (
            "transitions",
            "Each canonical event has one before/after transition in each applicable cohort. County rows reconcile to the complete event inventory.",
        ),
        "Identity cross-tab": (
            "identity",
            "Current persisted classification versus mutually exclusive stored identity status. PROVISIONAL does not mean independently verified; UNRESOLVED masks simultaneous conflict flags.",
        ),
        "Independent flag overlap": (
            "overlap",
            "Reconstructed source-local flags. Intersection counts events with both flags; distinct union counts each flagged event once. Select the ELIGIBLE row for the existing eligible cohort.",
        ),
        "Existing eligible quality": (
            "eligible_quality",
            "Exception counts within the existing eligible cohort, including explicit zeros. Missing reported consideration differs from missing or withheld canonical consideration. Undocumented instrument cases need review even when their county sale label says valid.",
        ),
        "Primary reasons": (
            "reasons",
            "One primary reason per proposed decision, with review taking precedence for contradictory code/instrument labels.",
        ),
        "Secondary flags": (
            "flags",
            "All applicable flags; one event can appear in multiple rows. These counts must not be summed as unique events.",
        ),
        "Feature readiness": (
            "features",
            "Market eligibility remains separate from dated residential classification and positive square footage. public_before_sale checks source modification time; later_proxy is subsequent evidence only and never historical feature readiness.",
        ),
        "Published rules and hashes": (
            "source_rules",
            "Current-source SHA-256 and original classification rule version, from the same audit snapshot. Original classification history remains unchanged.",
        ),
    }
    choice = st.selectbox(
        "Market report table",
        list(views),
        key="market-audit-table",
        help="Choose the evidence question to inspect; no database query is issued.",
    )
    name, explanation = views[choice]
    st.caption(explanation)
    target = path.parent / f"{name}.json"
    st.dataframe(
        table(target, target.stat().st_mtime), hide_index=True, alt=explanation
    )
    if st.toggle(
        "Show private event evidence samples",
        key="market-private-evidence",
        help="Reveal bounded local event IDs, parcel identifiers, original code descriptions and reasons. No owner names or credentials are included; keep these samples private.",
    ):
        st.caption(report.sampling)
        raw: object = json.loads((path.parent / "private/samples.json").read_bytes())
        if not isinstance(raw, list):
            st.error("Invalid evidence sample file.")
            return
        samples = [SampleEvent.model_validate(item) for item in raw]
        st.dataframe(
            pd.DataFrame([s.model_dump(mode="json") for s in samples]),
            hide_index=True,
            alt="Private sampled events with original county labels, before and after decisions, and every review flag",
        )
