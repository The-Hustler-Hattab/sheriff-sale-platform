"""Conservative normalization of printed situs evidence for parcel decisions."""

import re
from dataclasses import dataclass

TYPES = dict(
    zip(
        "STREET AVENUE ROAD BOULEVARD CIRCLE HIGHWAY LANE DRIVE COURT PLACE TERRACE ALLEY PARKWAY TRAIL EXTENSION".split(),
        "ST AVE RD BLVD CIR HWY LN DR CT PL TER ALY PKWY TRL EXT".split(),
        strict=True,
    )
)
WARD = r"(\d{1,3})\s*(?:ST|ND|RD|TH)?\s+WARD"
LABEL = (
    WARD
    + r"|COMMERCIAL AUX|COMMERCIAL|INDUSTRIAL|RES AUX|VACANT COMMERCIAL LAND|VACANT LAND"
)
TAIL = re.compile(r"(?:\s*[-–—]\s*(" + LABEL + r")|\s*\((" + LABEL + r")\))\s*$")
HOUSE = re.compile(r"([0-9]+)(?:\s*-\s*([0-9]+))?\s+(.+)")
MUNICIPAL_ALIASES = {
    "MT OLIVER": "MOUNT OLIVER",
    "GREENTREE": "GREEN TREE",
    "MT LEBANON": "MOUNT LEBANON",
    "O''HARA": "O'HARA",
}
DIRECTIONS = {"NORTH": "N", "SOUTH": "S", "WEST": "W", "EAST": "E"}


@dataclass(frozen=True)
class Address:
    """Retain every original string alongside its comparison components."""

    original: str | None
    number: str
    street: str
    wards: tuple[str, ...]
    uses: tuple[str, ...]
    transformations: tuple[str, ...]
    unknown_annotation: bool

    @property
    def key(self) -> tuple[str, str]:
        """Return a house-and-street key with both range endpoints preserved."""
        return self.number, self.street


def address(original: str | None) -> Address:
    """Strip recognized trailing sheriff labels and canonicalize terminal types."""
    value = " ".join((original or "").upper().split())
    steps = ["case/whitespace"] if value != (original or "") else []
    wards: list[str] = []
    uses: list[str] = []
    while match := TAIL.search(value):
        label = match[1] or match[3]
        if ward := re.fullmatch(WARD, label):
            wards.append(ward[1])
        else:
            uses.append(label)
        steps.append(label)
        value = value[: match.start()].strip()

    house = HOUSE.fullmatch(value)
    number = ""
    if house:
        number = house[1]
        if house[2]:
            number += "-" + house[2]
            if not value.startswith(number + " "):
                steps.append("range spacing")
        value = house[3]
        if any(int(n) == 0 for n in number.split("-")):
            number = ""
    unknown = bool(re.search(r"\s[-–—]|[-–—]\s|[()]", value))
    words = value.split()
    for i in sorted({0, len(words) - 1}) if words else []:
        direction = words[i].rstrip(".")
        if direction in DIRECTIONS or direction in DIRECTIONS.values():
            canonical = DIRECTIONS.get(direction, direction)
            if canonical != words[i]:
                steps.append("direction spelling")
            words[i] = canonical
    end = len(words) - 1
    if end >= 1 and words[end] in DIRECTIONS.values():
        end -= 1
    for i in range(end, max(-1, end - 2), -1):
        suffix = words[i].rstrip(".")
        if suffix not in TYPES and suffix not in TYPES.values():
            break
        canonical = TYPES.get(suffix, suffix)
        if words[i] != canonical:
            steps.append("terminal street type")
        words[i] = canonical
        if canonical != "EXT":
            break
    return Address(
        original,
        number,
        " ".join(words),
        tuple(wards),
        tuple(uses),
        tuple(steps),
        unknown,
    )


def municipality(raw: str | None) -> tuple[str, str, str]:
    """Separate legal municipality, government type and explicit ward."""
    value = " ".join((raw or "").upper().replace("MT.", "MT ").replace(".", "").split())
    ward = ""
    if match := re.fullmatch(WARD + r"\s*-?\s+(.+)", value):
        ward, value = match.groups()
    kind = ""
    for token, canonical in (
        ("TOWNSHIP", "TWP"),
        ("BOROUGH", "BORO"),
        ("CITY", "CITY"),
        ("TWP", "TWP"),
        ("BORO", "BORO"),
    ):
        if value.startswith(token + " OF ") or value.endswith(" " + token):
            kind = canonical
            value = value.removeprefix(token + " OF ").removesuffix(" " + token)
            break
    return MUNICIPAL_ALIASES.get(value, value), kind, ward


def zip5(value: str | None) -> str:
    """Accept a complete postal ZIP or ZIP+4."""
    match = re.fullmatch(r"(\d{5})(?:-\d{4})?", (value or "").strip())
    return match[1] if match else ""


def compatible_use(label: str, class_code: str | None, description: str | None) -> bool:
    """Require positive county class/use evidence for extracted sheriff labels."""
    use = (description or "").upper()
    if label in {"COMMERCIAL", "INDUSTRIAL"}:
        return (
            class_code == label[0]
            and bool(use)
            and "VACANT" not in use
            and "AUX" not in use
        )
    if label == "VACANT LAND":
        return "VACANT" in use
    if label == "VACANT COMMERCIAL LAND":
        return class_code == "C" and "VACANT" in use
    return "AUX" in use and class_code == {"COMMERCIAL AUX": "C", "RES AUX": "R"}.get(
        label
    )
