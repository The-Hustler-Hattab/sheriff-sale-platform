"""Read-only distinctions between candidate identity, situs evidence and land use."""

import re
from enum import StrEnum

from sheriff_pipeline.assessments.location import address


class ReviewGroup(StrEnum):
    """Evidence groups may overlap for a single printed occurrence."""

    EXTENDED = "Extended identifier"
    COLLISION = "Padding collision"
    SHARED = "Shared situs"
    SHARED_ONLY = "Shared situs only"
    VACANCY = "Vacancy annotation"
    VACANT_ADDRESS = "Vacancy with address disagreement"
    RECURRING = "Recurring conflict"
    ADDRESS = "Address disagreement"


class NumberState(StrEnum):
    """Quality of a printed house number."""

    POSITIVE = "positive"
    ZERO = "printed zero"
    MISSING = "missing or unusable"


class ExtendedDisposition(StrEnum):
    """Evidence prerequisite for human verification."""

    COLLISION = "padding collision"
    ABSENT = "absent from publication"
    COMPETING = "competing identity"
    UNIT = "verify unit"
    SHARED = "verify co-located parcel"
    CONFLICT = "conflicting location or use"
    CORROBORATED = "corroborated candidate for manual verification"


def number_state(raw_address: str | None) -> NumberState:
    """Distinguish a printed zero from a missing or unusable house number."""
    if address(raw_address).number:
        return NumberState.POSITIVE
    if re.match(r"^0+(?:\s|$)", (raw_address or "").strip()):
        return NumberState.ZERO
    return NumberState.MISSING


def extended_disposition(
    found: bool, competing: bool, collisions: tuple[str, ...], conflicts: list[str]
) -> ExtendedDisposition:
    """Rank evidence for human review without assigning an approved target."""
    if collisions:
        return ExtendedDisposition.COLLISION
    if not found:
        return ExtendedDisposition.ABSENT
    if competing:
        return ExtendedDisposition.COMPETING
    if "unit identity unverified" in conflicts or "unit" in conflicts:
        return ExtendedDisposition.UNIT
    if "shared county situs" in conflicts:
        return ExtendedDisposition.SHARED
    if set(conflicts) - {"extended ID requires independent verification"}:
        return ExtendedDisposition.CONFLICT
    return ExtendedDisposition.CORROBORATED
