"""Review a single printed parcel occurrence against a pinned county publication."""

from enum import StrEnum

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from sheriff_pipeline.assessments.decisions import ParcelDecision, record_decision
from sheriff_pipeline.assessments.models import (
    AssessmentSource,
    DecisionType,
    MatchMethod,
    MatchStatus,
    ParcelMatchHistory,
    SalePropertyParcel,
)
from sheriff_pipeline.postgres import application_relation


class ReviewAction(StrEnum):
    """Single-occurrence human dispositions."""

    VERIFY = "Verify county parcel"
    CORRECT = "Correct county parcel"
    REJECT = "Reject association"
    HOLD = "Leave unresolved"


def submit_review(
    session: Session,
    occurrence: int,
    source_id: int,
    event_id: int,
    action: ReviewAction,
    parid: str,
    reviewer: str,
    reason: str,
) -> bool:
    """Compare the displayed publication and audit event under locks before recording."""
    current = session.scalars(
        select(AssessmentSource).where(AssessmentSource.is_current).with_for_update()
    ).one_or_none()
    if current is None or current.id != source_id:
        raise ValueError("The county publication changed. Reload the evidence.")
    parcel = session.scalars(
        select(SalePropertyParcel)
        .where(SalePropertyParcel.id == occurrence)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).one()
    latest = session.scalar(
        select(func.max(ParcelMatchHistory.id)).where(
            ParcelMatchHistory.sale_property_parcel_id == occurrence
        )
    )
    if latest != event_id or parcel.sale_property_id is None:
        raise ValueError("This occurrence changed. Reload the evidence.")
    if not reviewer.strip() or not reason.strip():
        raise ValueError("Enter a reviewer and explain the evidence.")
    target: int | None = None
    observation: dict[str, object] = {}
    if action in {ReviewAction.VERIFY, ReviewAction.CORRECT}:
        view = application_relation(
            session.connection(), "current_property_assessments"
        )
        found = (
            session.execute(
                text(
                    f"""SELECT property_id,county_parid,house_number,street_name,municipality,unit,zip_code,class_code,use_description FROM {view} WHERE county_parid=:parid"""
                ),
                {"parid": parid.strip().upper()},
            )
            .mappings()
            .one_or_none()
        )
        if found is None:
            raise ValueError(
                "Enter the full PARID from the current county publication."
            )
        target = int(found["property_id"])
        observation = dict(found)
    status = {
        ReviewAction.REJECT: MatchStatus.REJECTED,
        ReviewAction.HOLD: MatchStatus.REVIEW_REQUIRED,
    }.get(action, MatchStatus.MANUALLY_VERIFIED)
    kind = {
        ReviewAction.REJECT: DecisionType.REJECTION,
        ReviewAction.HOLD: DecisionType.INVALIDATION,
        ReviewAction.CORRECT: DecisionType.CORRECTION,
        ReviewAction.VERIFY: DecisionType.VERIFICATION,
    }[action]
    decision = ParcelDecision(
        status,
        MatchMethod.MANUAL,
        target,
        source_id,
        "manual-review-v1",
        reason.strip(),
        reviewer.strip(),
        kind,
        {
            **parcel.evidence,
            "manual_hold": action == ReviewAction.HOLD,
            "reviewed_county": observation,
            "reviewed_source_hash": current.content_hash,
        },
        action == ReviewAction.HOLD,
    )
    if (
        parcel.match_status,
        parcel.property_id,
        parcel.match_reason,
        parcel.performed_by,
        parcel.decision_type,
        parcel.evidence,
        parcel.assessment_source_document_id,
    ) == (
        status,
        target,
        decision.reason,
        decision.actor,
        kind,
        decision.evidence,
        source_id,
    ):
        return False
    record_decision(session, occurrence, decision)
    return True
