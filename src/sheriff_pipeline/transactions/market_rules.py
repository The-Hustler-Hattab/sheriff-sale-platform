"""Versioned, evidence-conservative preview; never persist classification changes."""

from datetime import date
from decimal import Decimal
from hashlib import sha256
from pathlib import Path

from pydantic import BaseModel, Field

from sheriff_pipeline.transactions.models import Eligibility

RULE_VERSION = "transaction-market-preview-v2"
RULE_IMPLEMENTATION_SHA256 = sha256(Path(__file__).read_bytes()).hexdigest()
# Exact descriptions are county-published evidence, not a recovered code dictionary.
SALE_PAIRS: dict[str, str] = {
    "0": "VALID SALE",
    "1": "SHERIFF SALE",
    "3": "LOVE AND AFFECTION SALE",
    "99": "CORRECTIVE DEED / DUPLICATE SALE",
    "H": "MULTI-PARCEL SALE",
}
INSTRUMENT_PAIRS: dict[str, str] = {
    "DE": "DEED",
    "SW": "SPECIAL WARRANTY",
    "GW": "GENERAL WARRANTY",
    "WD": "WARRANTY DEED",
    "SD": "SHERIFF DEED",
    "CO": "CORRECTIVE DEED",
}


class CodePair(BaseModel):
    """Original published fields, retained without recoding."""

    code: str | None
    description: str | None
    instrument: str | None
    instrument_description: str | None


class MarketEvent(BaseModel):
    """One canonical event and independent, current-source audit evidence."""

    id: int
    source_id: int
    source_hash: str
    old_rule: str | None
    before: str
    resolution: str
    book: str | None
    page: str | None
    sold: date | None
    recorded: date | None
    amount: Decimal | None
    reported_amount: Decimal | None
    conflicting: bool
    uncertain: bool
    unresolved_links: int
    parcel_ids: list[str]
    property_ids: list[int]
    pairs: list[CodePair]
    observations: int
    signatures: int
    malformed_dates: bool
    consideration_conflict: bool
    missing_consideration: bool
    date_conflict: bool
    pairs_conflict: bool


class PreviewEvent(MarketEvent):
    """Local-only decision with all secondary reasons and separate price grains."""

    after: str
    reason: str
    flags: list[str] = Field(default_factory=list)
    deed_amount: Decimal | None
    parcel_amount: Decimal | None
    rule_version: str = RULE_VERSION


def classify(event: MarketEvent, as_of: date) -> PreviewEvent:
    """Require coherent identity and explicit market labels; price is insufficient."""
    flags: list[str] = []
    checks = {
        "conflicting identity": event.conflicting
        or event.resolution == "CONFLICTING"
        or event.signatures != 1,
        "uncertain identity": event.uncertain or event.resolution == "UNRESOLVED",
        "unresolved parcel link": event.unresolved_links > 0 or not event.parcel_ids,
        "multi-parcel consideration": len(event.parcel_ids) > 1
        or any(p.code == "H" for p in event.pairs),
        "missing consideration": event.missing_consideration or event.amount is None,
        "conflicting consideration": event.consideration_conflict,
        "malformed dates": event.malformed_dates,
        "unusable dates": event.sold is None
        or event.recorded is None
        or event.date_conflict
        or (
            event.sold is not None
            and event.recorded is not None
            and (
                event.recorded < event.sold
                or event.sold > as_of
                or event.recorded > as_of
            )
        ),
        "code or instrument discrepancy": event.pairs_conflict
        or any(
            (p.code in SALE_PAIRS and SALE_PAIRS[p.code] != p.description)
            or (
                p.instrument in INSTRUMENT_PAIRS
                and INSTRUMENT_PAIRS[p.instrument] != p.instrument_description
            )
            for p in event.pairs
        ),
        "undocumented code or instrument": not event.pairs
        or any(
            p.code not in SALE_PAIRS or p.instrument not in INSTRUMENT_PAIRS
            for p in event.pairs
        ),
        "nonpositive or nominal consideration": event.amount is not None
        and event.amount <= 1,
    }
    flags.extend(k for k, present in checks.items() if present)
    exclusions: list[str] = []
    for pair in event.pairs:
        if (pair.code, pair.description) == ("1", "SHERIFF SALE") or (
            pair.instrument,
            pair.instrument_description,
        ) == ("SD", "SHERIFF DEED"):
            exclusions.append("documented sheriff transfer")
        if (pair.code, pair.description) == ("3", "LOVE AND AFFECTION SALE"):
            exclusions.append("documented related-party transfer")
        if (pair.code, pair.description) == (
            "99",
            "CORRECTIVE DEED / DUPLICATE SALE",
        ) or (pair.instrument, pair.instrument_description) == (
            "CO",
            "CORRECTIVE DEED",
        ):
            exclusions.append("documented corrective transfer")
    market = all(
        p.code == "0"
        and p.description == "VALID SALE"
        and p.instrument in ("DE", "SW", "GW", "WD")
        for p in event.pairs
    )
    if not market:
        flags.append("insufficient market evidence")
    # Contradictions take precedence over a non-market label: a human must resolve them.
    contradictory = checks["code or instrument discrepancy"] or any(
        p.code == "0" and p.instrument in ("SD", "CO") for p in event.pairs
    )
    if contradictory and "code or instrument discrepancy" not in flags:
        flags.append("code or instrument discrepancy")
    ambiguous = any(
        present
        for reason, present in checks.items()
        if reason
        not in ("multi-parcel consideration", "nonpositive or nominal consideration")
    )
    if exclusions and not contradictory and not ambiguous:
        after, reason = Eligibility.EXCLUDED.name, sorted(set(exclusions))[0]
    elif flags:
        after, reason = Eligibility.REVIEW.name, flags[0]
    else:
        after, reason = (
            Eligibility.ELIGIBLE.name,
            "coherent single-parcel county-labeled market sale",
        )
    flags = list(dict.fromkeys(flags + exclusions))
    deed = (
        event.amount
        if not checks["conflicting identity"]
        and not checks["uncertain identity"]
        and not event.consideration_conflict
        and event.amount is not None
        and event.amount > 0
        else None
    )
    return PreviewEvent(
        **event.model_dump(),
        after=after,
        reason=reason,
        flags=flags,
        deed_amount=deed,
        parcel_amount=deed if after == "ELIGIBLE" else None,
    )
