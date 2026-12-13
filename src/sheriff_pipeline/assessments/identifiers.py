"""County compact and sheriff shorthand comparison keys."""

import re
from dataclasses import dataclass
from enum import StrEnum
from typing import NamedTuple


class ParcelForm(StrEnum):
    """Observed families of parcel-identifier strings."""

    CANONICAL = "county compact 16"
    DASH_FULL = "county dashed full"
    SHORT = "sheriff block-lot shorthand"
    OTHER = "other or unsupported"
    MISSING = "missing"


class ParcelKey(NamedTuple):
    """Search key preserving the boundary between full IDs and stems."""

    form: ParcelForm
    key: str | None


CANONICAL = "[0-9]{4}[A-Z][0-9A-Z]{11}"
FULL = r"([0-9]{4})-([A-Z])-([0-9A-Z]{5})-([0-9A-Z]{4})-([0-9A-Z]{2})"
SHORT = r"([0-9]{1,4})\s*-\s*([A-Z])\s*-\s*([0-9]{1,5})"


def suffix_stem(raw: str) -> str | None:
    """Expose the block/lot of a suffixed shorthand for diagnostics only."""
    match = re.fullmatch(SHORT + r"(?:-[A-Z0-9]+)+", raw.strip().upper())
    if not match:
        return None
    return match[1].zfill(4) + match[2] + match[3].zfill(5)


def parcel_key(raw: str) -> ParcelKey:
    """Preserve all explicitly printed suffixes and separate abbreviated stems."""
    word = raw.strip().upper()
    if not word:
        return ParcelKey(ParcelForm.MISSING, None)
    if re.fullmatch(CANONICAL, word):
        return ParcelKey(ParcelForm.CANONICAL, word)
    if found := re.fullmatch(FULL, word):
        return ParcelKey(ParcelForm.DASH_FULL, "".join(found.groups()))
    if found := re.fullmatch(SHORT, word):
        return ParcelKey(
            ParcelForm.SHORT, found[1].zfill(4) + found[2] + found[3].zfill(5)
        )
    return ParcelKey(ParcelForm.OTHER, None)


@dataclass(frozen=True)
class ExtendedIdentifier:
    """A reversible comparison hypothesis, independent of approval eligibility."""

    raw: str
    segments: tuple[str, ...]
    parid: str
    version: str = "extended-parid-v1"


def extended_identifier(raw: str) -> ExtendedIdentifier | None:
    """Pad explicitly printed ASCII segments; never truncate or discard a suffix."""
    segments = tuple(raw.strip().split("-"))
    match = re.fullmatch(
        r"([0-9]{1,4})-([A-Za-z])-([0-9]{1,5})-([A-Za-z0-9]{1,4})(?:-([A-Za-z0-9]{1,2}))?",
        raw.strip(),
    )
    if match is None:
        return None
    sheet, block, lot, fourth, fifth = match.groups()
    parid = (
        sheet.zfill(4)
        + block.upper()
        + lot.zfill(5)
        + fourth.upper().zfill(4)
        + (fifth or "").upper().zfill(2)
    )
    return ExtendedIdentifier(raw, segments, parid)


def extended_collisions(raw_ids: set[str]) -> dict[str, tuple[str, ...]]:
    """Find full keys supported by competing printed segment spellings across snapshots."""
    spellings: dict[str, set[str]] = {}
    for raw in raw_ids:
        if parsed := extended_identifier(raw):
            spellings.setdefault(parsed.parid, set()).add(raw.strip().upper())
    return {
        parid: tuple(sorted(forms))
        for parid, forms in spellings.items()
        if len(forms) > 1
    }
