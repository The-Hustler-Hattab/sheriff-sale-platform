"""Offline, allowlisted outbound navigation from published situs and parcel facts."""

import json
import os
import re
from dataclasses import dataclass
from enum import StrEnum
from urllib.parse import quote, urlencode, urlsplit

from pydantic import BaseModel, Field

from sheriff_pipeline.assessments.location import TYPES
from sheriff_pipeline.assessments.location import address as normalize_address


class Kind(StrEnum):
    """How precisely a navigation destination identifies the subject."""

    DIRECT = "direct_property"
    COORDINATE = "coordinate"
    ADDRESS = "address_search"
    PARCEL = "parcel_search"
    HOME = "provider_homepage"
    DOCUMENT = "source_document"
    UNAVAILABLE = "unavailable"


class Category(StrEnum):
    """Groups shared by all clients."""

    MARKET = "Real estate websites"
    MAP = "Maps and imagery"
    RECORD = "Official records"
    TOOL = "Additional tools"


@dataclass(frozen=True, slots=True)
class Provider:
    """Public destination and optional verified property path with an identifier capture."""

    label: str
    category: Category
    home: str
    pattern: str = ""


GIS = "https://experience.arcgis.com/experience/68f5e4ae2f5b47b78cefcdf019e154bd/"
MAP = "https://www.google.com/maps/"
COUNTY = "https://realestate.alleghenycounty.us/"
FEMA = "https://msc.fema.gov/portal/"
SHERIFF = "https://sheriffalleghenycounty.com/"
STREET_ENDINGS = (
    set(TYPES.values())
    | set(TYPES)
    | set(
        "WAY WALK PLZ PLAZA SQ SQUARE PIKE CIR CT CRT RUN PATH HWY TRL ROW TER TERAS PK LN DR LOOP RTE ROUTE BLVD HTS HEIGHTS PT POINTE HL HILL CROSSING XING MEWS ALY EXT EXTN TPKE TURNPIKE EXPY".split()
    )
)
SLUG = r"[A-Za-z0-9_.'%~-]+"
PROVIDERS: dict[str, Provider] = {
    "zillow": Provider(
        "Zillow",
        Category.MARKET,
        "https://www.zillow.com/",
        rf"/homedetails/(?:{SLUG}/)?([0-9]+)_zpid/?",
    ),
    "redfin": Provider(
        "Redfin",
        Category.MARKET,
        "https://www.redfin.com/",
        rf"/PA/{SLUG}/{SLUG}/home/([0-9]+)/?",
    ),
    "realtor": Provider(
        "Realtor.com",
        Category.MARKET,
        "https://www.realtor.com/",
        rf"/realestateandhomes-detail/{SLUG}_M([0-9]+-[0-9]+)/?",
    ),
    "homes": Provider(
        "Homes.com",
        Category.MARKET,
        "https://www.homes.com/",
        rf"/property/{SLUG}/([a-zA-Z0-9]+)/?",
    ),
    "google_maps": Provider("View on Google Maps", Category.MAP, MAP),
    "google_street_view": Provider("Street View", Category.MAP, MAP),
    "google_satellite": Provider("Satellite View", Category.MAP, MAP),
    "county_gis": Provider("County Parcel Map", Category.MAP, GIS),
    "county_records": Provider(
        "County Property Records", Category.RECORD, COUNTY + "search"
    ),
    "fema": Provider("FEMA Flood Map", Category.RECORD, FEMA + "home"),
    "sheriff_ad": Provider("Sheriff Advertisement", Category.RECORD, SHERIFF),
    "sheriff_result": Provider("Sheriff Sale Results", Category.RECORD, SHERIFF),
    "address_search": Provider(
        "Search Property Address", Category.TOOL, "https://www.google.com/search"
    ),
}


class Site(BaseModel):
    """Input allowlist. Municipality is deliberately separate from the postal city."""

    listing_id: int
    property_id: int | None = None
    county_parid: str | None = None
    parcel_ids: list[str] = Field(default_factory=list)
    address: str | None = None
    postal_city: str | None = None
    situs_state: str | None = None
    zip_code: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    document_type: str | None = None
    source_url: str | None = None
    outcome_url: str | None = None
    verified_urls: dict[str, str] = Field(default_factory=dict)


class Link(BaseModel):
    """A classified public action, including the evidence for unavailable actions."""

    provider: str
    label: str
    category: Category
    url: str | None
    link_type: Kind
    available: bool
    verified: bool
    note: str


class Research(BaseModel):
    """Public copy targets and resolved actions for one occurrence."""

    full_address: str | None
    parcel_id: str | None
    links: list[Link]


def enabled(key: str) -> bool:
    """Read independent global and provider switches. Default to outbound navigation."""
    return all(
        os.getenv(k, "true").casefold() in {"1", "true", "yes", "on"}
        for k in ("RESEARCH_LINKS_ENABLED", key.upper() + "_ENABLED")
    )


def verified_id(provider: str, url: str) -> str:
    """Accept only canonical HTTPS property paths on the exact provider authority."""
    spec = PROVIDERS.get(provider)
    if (
        not spec
        or not spec.pattern
        or len(url) > 2048
        or re.search(r"[\s\\\x00-\x1f\x7f]", url)
    ):
        raise ValueError("Invalid external property URL")
    parsed = urlsplit(url)
    if (
        parsed.scheme != "https"
        or parsed.netloc != urlsplit(spec.home).netloc
        or parsed.query
        or parsed.fragment
        or re.search(r"%(?!20|27)|(?:^|/)\.{1,2}(?:/|$)", parsed.path, re.I)
    ):
        raise ValueError(
            "Use a canonical HTTPS property URL without tracking parameters"
        )
    match = re.fullmatch(spec.pattern, parsed.path)
    if not match:
        raise ValueError("Unrecognized provider property path")
    return match[1]


def parcel_id(s: Site) -> str | None:
    """Use the canonical ID only for a resolved singular parcel."""
    return (
        s.county_parid
        if s.property_id
        and len(s.parcel_ids) == 1
        and re.fullmatch(r"[0-9]{4}[A-Z][0-9]{11}", s.county_parid or "")
        else None
    )


def full_address(s: Site) -> str | None:
    """Keep a numbered, single-site street and explicit unit with validated locality."""
    if len(s.parcel_ids) > 1 or (s.situs_state or "PA").strip().upper() not in {
        "PA",
        "PENNSYLVANIA",
    }:
        return None
    raw = (s.address or "").strip()
    if (
        len(raw) > 140
        or not raw
        or re.search(
            r"[\n\r;@<>/&]|\b(?:AKA|A/K/A|VACANT|DEFENDANT|OWNER|PLAINTIFF|CASE|PARCEL|ESTATE OF|ET AL|C/O|KNOWN AS|SHERIFF|ALSO|AND)\b",
            raw,
            re.I,
        )
    ):
        return None
    unit_match = re.search(
        r"(?:,?\s+(?:APT\.?|APARTMENT|UNIT|SUITE|STE\.?|CONDO)\s*#?\s*|\s+#\s*)([A-Z0-9][A-Z0-9-]{0,14})$",
        raw,
        re.I,
    )
    street = normalize_address(raw[: unit_match.start()] if unit_match else raw)
    if (
        not street.number
        or "-" in street.number
        or street.unknown_annotation
        or street.uses
        or not re.fullmatch(r"[\w .'’\-]+", street.street)
        or not re.search(r"[A-Z]", street.street)
        or re.search(r"\s\d+\s", street.street)
    ):
        return None
    # Only send recognizable situs lines. Narrative following a street suffix can
    # contain people or case details even when it lacks a formal sheriff label.
    words = street.street.split()
    end = (
        words[-2]
        if len(words) > 1 and words[-1] in {"N", "S", "E", "W", "NE", "NW", "SE", "SW"}
        else words[-1]
    )
    if end.rstrip(".") not in STREET_ENDINGS and street.street not in {
        "BROADWAY",
        "BOULEVARD OF THE ALLIES",
        "BLVD OF THE ALLIES",
    }:
        return None
    city = " ".join((s.postal_city or "").split())
    if not re.fullmatch(r"[A-Za-z][A-Za-z .'’\-]{0,50}", city):
        city = ""
    postal = s.zip_code or ""
    if not re.fullmatch(r"\d{5}(?:-\d{4})?", postal):
        postal = ""
    if not city and not postal:
        return None
    unit = " Unit " + unit_match[1] if unit_match else ""
    return ", ".join(
        x
        for x in [
            f"{street.number} {street.street}{unit}",
            city,
            "PA" + (" " + postal if postal else ""),
        ]
        if x
    )


def official_document_url(url: str | None) -> str | None:
    """Accept document URLs within the official sheriff uploads directory."""
    if (
        url
        and re.fullmatch(
            r"https://(?:www\.)?sheriffalleghenycounty\.com/wp-content/uploads/[A-Za-z0-9_./%()~-]+\.pdf",
            url,
            re.I,
        )
        and ".." not in url
        and not re.search(r"%(?!20|28|29)", url, re.I)
    ):
        return url
    return None


def resolve(s: Site) -> Research:
    """Resolve all links locally. Only the visitor contacts a provider."""
    addr = full_address(s)
    pin = parcel_id(s)
    xy = None
    if (
        pin
        and s.latitude is not None
        and s.longitude is not None
        and 40.1 <= s.latitude <= 40.8
        and -80.5 <= s.longitude <= -79.5
    ):
        xy = f"{s.latitude:.7f},{s.longitude:.7f}"
    links: list[Link] = []
    for key, spec in PROVIDERS.items():
        label = spec.label
        url = None
        kind = Kind.UNAVAILABLE
        note = "A usable property address is required."
        if not enabled(key):
            note = "Disabled by the publisher."
        elif spec.category == Category.MARKET:
            direct = s.verified_urls.get(key) if pin else None
            if direct:
                try:
                    verified_id(key, direct)
                except ValueError:
                    direct = None
            if direct:
                url, kind, label, note = (
                    direct,
                    Kind.DIRECT,
                    "View Property on " + label,
                    "Operator-verified property record.",
                )
            elif addr or pin:
                domain = urlsplit(spec.home).netloc.removeprefix("www.")
                search_terms = addr or f'"{pin}" Allegheny County PA'
                url = (
                    PROVIDERS["address_search"].home
                    + "?"
                    + urlencode({"q": f"{domain} {search_terms}"})
                )
                kind = Kind.ADDRESS if addr else Kind.PARCEL
                label = f"Find {spec.label} matches"
                note = "Google searches for the provider domain and the property address or parcel. Check any result against the county record."
            else:
                note = (
                    "A usable address or verified county parcel ID is needed to search."
                )
        elif key == "county_records":
            url, kind, note = (
                (
                    COUNTY + "GeneralInfo?" + urlencode({"ID": pin}),
                    Kind.DIRECT,
                    "County record for the verified parcel.",
                )
                if pin
                else (
                    spec.home,
                    Kind.HOME,
                    "Search the county portal using the original advertisement.",
                )
            )
        elif key == "county_gis":
            url, kind, note = (
                (
                    GIS
                    + "#map_1=viewpoint:"
                    + quote(
                        json.dumps(
                            {
                                "scale": 2257,
                                "targetGeometry": {
                                    "x": s.longitude,
                                    "y": s.latitude,
                                    "spatialReference": {"wkid": 4326},
                                },
                            },
                            separators=(",", ":"),
                        ),
                        safe="",
                    ),
                    Kind.COORDINATE,
                    "Centered near the parcel. Inspect the county boundary layer.",
                )
                if xy
                else (GIS, Kind.HOME, "Open the county GIS viewer and search manually.")
            )
        elif key == "google_maps":
            if xy or addr:
                url, kind, note = (
                    MAP + "search/?" + urlencode({"api": 1, "query": xy or addr}),
                    Kind.COORDINATE if xy else Kind.ADDRESS,
                    "Parcel centroid." if xy else "Search by the published address.",
                )
        elif key in {"google_street_view", "google_satellite"}:
            note = "A verified parcel centroid is required. Use the address search when available."
            if xy:
                query = (
                    {"map_action": "pano", "viewpoint": xy}
                    if key == "google_street_view"
                    else {
                        "map_action": "map",
                        "center": xy,
                        "zoom": "20",
                        "basemap": "satellite",
                    }
                )
                url, kind, note = (
                    MAP + "@?" + urlencode({"api": "1", **query}),
                    Kind.COORDINATE,
                    "Centroid imagery can show a nearby street or building. Imagery availability varies.",
                )
        elif key == "fema":
            if addr or xy:
                url, kind = (
                    FEMA + "search?" + urlencode({"AddressQuery": addr or xy}),
                    Kind.ADDRESS if addr else Kind.COORDINATE,
                )
            else:
                url, kind = spec.home, Kind.HOME
            note = "Inspect official flood maps and effective dates at FEMA."
        elif key == "address_search" and addr:
            url, kind, note = (
                spec.home + "?" + urlencode({"q": addr}),
                Kind.ADDRESS,
                "Web search for the standardized street address.",
            )
        elif key.startswith("sheriff_"):
            source = (
                s.source_url
                if key == "sheriff_ad" and s.document_type == "LISTINGS"
                else (
                    s.outcome_url
                    or (s.source_url if s.document_type == "RESULTS" else None)
                )
                if key == "sheriff_result"
                else None
            )
            url = official_document_url(source)
            kind = Kind.DOCUMENT if url else Kind.UNAVAILABLE
            note = (
                "Official sheriff PDF for this occurrence."
                if url
                else "No approved document URL is available."
            )
        links.append(
            Link(
                provider=key,
                label=label,
                category=spec.category,
                url=url,
                link_type=kind,
                available=url is not None,
                verified=kind == Kind.DIRECT,
                note=note,
            )
        )
    return Research(full_address=addr, parcel_id=pin, links=links)
