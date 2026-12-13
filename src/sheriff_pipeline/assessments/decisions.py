"""Record an external parcel decision without performing candidate matching."""

from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from sheriff_pipeline.assessments.models import (
    DecisionType,
    MatchMethod,
    MatchStatus,
    SalePropertyParcel,
)


@dataclass(frozen=True)
class ParcelDecision:
    """Evidence and disposition supplied by an identified caller."""

    status: MatchStatus
    method: MatchMethod | None
    property_id: int | None
    source_id: int | None
    rule_version: str
    reason: str
    actor: str
    kind: DecisionType
    evidence: dict[str, object]
    requires_review: bool


def record_decision(
    session: Session, occurrence_id: int, decision: ParcelDecision
) -> None:
    """Serialize a decision and its database-generated audit event in one transaction."""
    if not decision.actor.strip() or not decision.reason.strip():
        raise ValueError("Each decision requires an actor and explanation")
    parcel = session.scalars(
        select(SalePropertyParcel)
        .where(SalePropertyParcel.id == occurrence_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).one()
    apply_decision(parcel, decision)
    session.flush()


def apply_decision(parcel: SalePropertyParcel, decision: ParcelDecision) -> None:
    """Apply a decision to a locked occurrence for single or batched audit writes."""
    if not decision.actor.strip() or not decision.reason.strip():
        raise ValueError("Each decision requires an actor and explanation")
    if parcel.sale_property_id is None:
        raise ValueError("This sheriff occurrence was retired during reprocessing")
    now = datetime.now(UTC)
    parcel.updated_at = now
    parcel.property_id = decision.property_id
    parcel.assessment_source_document_id = decision.source_id
    parcel.match_method = decision.method
    parcel.match_status = decision.status
    parcel.decision_type = decision.kind
    parcel.match_reason = decision.reason
    parcel.matching_rule_version = decision.rule_version
    parcel.performed_by = decision.actor
    parcel.evidence = decision.evidence
    parcel.requires_review = decision.requires_review
    parcel.matched_at = now if decision.property_id is not None else None
    manual = decision.status in (MatchStatus.MANUALLY_VERIFIED, MatchStatus.REJECTED)
    parcel.reviewed_by = decision.actor if manual else None
    parcel.reviewed_at = now if manual else None
