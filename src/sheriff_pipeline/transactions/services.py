"""Explicit transaction identity and append-only classification services."""

import hashlib
import json
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from sheriff_pipeline.transactions.models import (
    Eligibility,
    PropertyTransaction,
    TransactionClassification,
    TransactionSource,
    TransactionSourceRow,
)


def business_fingerprint(fields: dict[str, str | None]) -> str:
    """Hash original business values independently of CKAN reload identifiers."""
    content = {key: value for key, value in fields.items() if key != "_id"}
    return hashlib.sha256(
        json.dumps(content, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


def identity_candidates(
    session: Session, observation: TransactionSourceRow, jurisdiction: str
) -> list[PropertyTransaction]:
    """Return bounded candidates for review without silently resolving ambiguity."""
    if not observation.deed_book or not observation.deed_page:
        return []
    return list(
        session.scalars(
            select(PropertyTransaction)
            .where(
                PropertyTransaction.jurisdiction == jurisdiction,
                PropertyTransaction.deed_book == observation.deed_book,
                PropertyTransaction.deed_page == observation.deed_page,
            )
            .order_by(PropertyTransaction.id)
            .limit(101)
        )
    )


def identity_conflicts(
    event: PropertyTransaction, observation: TransactionSourceRow
) -> list[str]:
    """Explain corroborating-field disagreement before any explicit event assignment."""
    comparisons = (
        ("sale_date", event.sale_date, observation.sale_date),
        ("recording_date", event.recording_date, observation.recording_date),
        ("instrument", event.instrument, observation.instrument),
        ("consideration", event.consideration, observation.reported_consideration),
    )
    return [
        name + (" unavailable" if left is None or right is None else " differs")
        for name, left, right in comparisons
        if left is None or right is None or left != right
    ]


def classify(
    session: Session,
    observation: TransactionSourceRow,
    eligibility: Eligibility,
    reason: str,
    rule_version: str,
    flags: list[str],
    *,
    reviewer: str | None = None,
    verification_evidence: str | None = None,
) -> TransactionClassification:
    """Append a decision under an event lock in the caller's transaction."""
    if (
        observation.transaction_id is None
        or not reason.strip()
        or not rule_version.strip()
    ):
        raise ValueError("A linked observation, reason and rule version are required.")
    session.execute(
        select(PropertyTransaction.id)
        .where(PropertyTransaction.id == observation.transaction_id)
        .with_for_update()
    ).scalar_one()
    decision = TransactionClassification(
        transaction_id=observation.transaction_id,
        source_row_id=observation.id,
        original_code=observation.validation_code,
        original_description=observation.validation_description,
        eligibility=eligibility,
        reason=reason,
        flags=flags,
        rule_version=rule_version,
        reviewer=reviewer,
        verification_evidence=verification_evidence,
        dictionary_verified=False,
        observed_at=session.get_one(
            TransactionSource, observation.source_id
        ).downloaded_at,
        decided_at=datetime.now(UTC),
    )
    session.add(decision)
    session.flush()
    return decision
