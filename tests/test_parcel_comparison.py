"""Phase 2.5 parcel comparison and manual review regression cases."""

from dataclasses import replace

import pytest

from sheriff_pipeline.assessments.enrichment import (
    Candidate,
    SheriffProperty,
    classify,
    conflicting_identifiers,
)
from sheriff_pipeline.assessments.identifiers import (
    extended_collisions,
    extended_identifier,
)
from sheriff_pipeline.assessments.investigation import number_state
from sheriff_pipeline.assessments.location import (
    address,
    compatible_use,
    municipality,
    zip5,
)
from sheriff_pipeline.assessments.models import MatchStatus

A = "0230K00012000000"

CANDIDATE = Candidate(
    1,
    A,
    None,
    "3601 MEXICO ST",
    "27th Ward - Pittsburgh",
    "15213",
    None,
    "SINGLE FAMILY",
    "R",
)
PROPERTY = SheriffProperty(
    1,
    1,
    "3601 MEXICO ST - 27TH WARD",
    "Pittsburgh",
    "15213-0123",
    ["230-K-12"],
    True,
    True,
)


@pytest.mark.parametrize(
    ("printed", "county", "equal"),
    [
        ("5302 DUNCAN ST - 10 TH WARD", "5306 DUNCAN ST - 10TH WARD", False),
        ("3217 WARD ST - 4TH WARD", "3217 WARD STREET", True),
        ("219-223 ATWOOD ST - 4TH WARD - COMMERCIAL", "219 -223 ATWOOD ST", True),
        ("219-223 ATWOOD ST", "219-225 ATWOOD ST", False),
        ("987 FREEPORT RD", "995 FREEPORT RD", False),
        ("806 MORROWFIELD AVE", "5806 MORROWFIELD AVE", False),
        ("235 CALMAR ST", "235 CALMAR DR", False),
        ("843 DELAWARE AVE REAR", "843 DELAWARE AVE", False),
        ("21 FIRST ST", "21 1ST ST", False),
        ("30 MT. VERNON ST", "30 MOUNT VERNON ST", False),
        ("12 EAST MAIN ROAD EXTENSION", "12 E MAIN RD EXT", True),
        ("12 EAST MAIN ROAD EXTENSION", "12 MAIN RD", False),
        ("24 CENTER ST (VACANT LAND) (4TH WARD)", "24 CENTER ST", True),
    ],
)
def test_components(printed: str, county: str, equal: bool) -> None:
    """Compare exact house/range, street and affixes without guessing."""
    assert (address(printed).key == address(county).key) == equal
    assert address(printed).original == printed


def test_rule_gates() -> None:
    """Keep unsupported suffixes, uncertain uses and ambiguous identities unresolved."""

    def evaluate(prop: SheriffProperty, item: Candidate) -> MatchStatus:
        return classify(prop, "230-K-12", 1, {A[:10]: [item]}).status

    assert evaluate(PROPERTY, CANDIDATE) == MatchStatus.MATCHED
    for item in (
        replace(CANDIDATE, municipality="Pittsburgh"),
        replace(CANDIDATE, municipality="4th Ward - Pittsburgh"),
        replace(CANDIDATE, zip_code=None),
        replace(CANDIDATE, unit="2A"),
        replace(CANDIDATE, shared=(A, "other")),
    ):
        assert evaluate(PROPERTY, item) == MatchStatus.REVIEW_REQUIRED
    for printed in (
        "0 MEXICO ST",
        None,
        "3601 MEXICO ST - UNKNOWN",
        "3601 MEXICO ST - VACANT LAND",
        "3601 MEXICO ST UNIT 2",
    ):
        assert (
            evaluate(replace(PROPERTY, address=printed), CANDIDATE)
            == MatchStatus.REVIEW_REQUIRED
        )
    for raw in ("282-B-342-E201", "297-C-187-0-1", "454-R-112-1", ""):
        decision = classify(PROPERTY, raw, 1, {})
        assert decision.status == MatchStatus.REVIEW_REQUIRED
        assert decision.evidence["suffix_segments"] == raw.split("-")[3:]
    assert municipality("Mt. Oliver") == municipality("Mount Oliver")
    assert municipality("Green Tree") == municipality("Greentree")
    assert zip5("01234-0001") == "01234" and not zip5("1513")
    assert compatible_use("RES AUX", "R", "RES AUX BUILDING (NO HOUSE)")
    assert not compatible_use("COMMERCIAL", "C", "VACANT COMMERCIAL LAND")
    assert conflicting_identifiers(
        [PROPERTY, replace(PROPERTY, document=2, address="5302 DUNCAN ST")]
    ) == {"230-K-12"}


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("282-B-342-E201", "0282B00342E20100"),
        ("249-b-230-D27", "0249B002300D2700"),
        ("297-C-187-0-1", "0297C00187000001"),
        ("454-R-112-1", "0454R00112000100"),
        ("216-P-104-D", "0216P00104000D00"),
        ("216-P-104-000D", "0216P00104000D00"),
    ],
)
def test_extended_form(raw: str, expected: str) -> None:
    """Retain the printed suffixes while proposing an exact-width full identifier."""
    parsed = extended_identifier(raw)
    assert (
        parsed
        and parsed.raw == raw
        and parsed.segments == tuple(raw.split("-"))
        and parsed.parid == expected
    )


@pytest.mark.parametrize(
    "raw",
    [
        "1179--A-75",
        "52-",
        "1679-F-000166",
        "1-A-000001-0",
        "1-A-1-ABCDE",
        "1-A-1-0-123",
        "1-A-1--1",
        "1-A-1-1-0-A",
        "1-A-1",
        "1-A-1-ß",
    ],
)
def test_reject_extended_form(raw: str) -> None:
    """Reject missing and over-width components without silently repairing them."""
    assert extended_identifier(raw) is None


def test_extended_evidence_gates() -> None:
    """Unique existence, competing aliases and colliding spellings stay separate."""
    raw = "216-P-104-D"
    parid = "0216P00104000D00"
    candidate = replace(CANDIDATE, parid=parid)
    aliases = extended_collisions({raw, "216-P-104-000D"})
    scoped = {parid: [candidate], parid[:10]: [candidate]}
    decision = classify(PROPERTY, raw, 1, scoped)
    assert decision.property_id is None and decision.evidence["exact_extended_member"]
    assert (
        decision.evidence["extended_disposition"]
        == "corroborated candidate for manual verification"
    )
    assert (
        classify(PROPERTY, raw, 1, scoped, collision_forms=aliases[parid]).evidence[
            "extended_disposition"
        ]
        == "padding collision"
    )
    alternate = replace(candidate, id=2, parid="0999Z99999000000", alternate=raw)
    decision = classify(PROPERTY, raw, 1, {**scoped, raw: [alternate]})
    assert decision.status == MatchStatus.AMBIGUOUS and decision.property_id is None
    assert (
        classify(PROPERTY, raw, 1, {parid: [replace(candidate, unit="D")]}).evidence[
            "extended_disposition"
        ]
        == "verify unit"
    )
    assert (
        number_state("0 TERRACE ST") == "printed zero"
        and number_state("TERRACE ST") == "missing or unusable"
    )


@pytest.mark.parametrize(
    ("street", "uses"),
    [
        ("524 LINCOLN HALL RD", ["SINGLE FAMILY", "RES AUX BUILDING (NO HOUSE)"]),
        (
            "4709 WALNUT ST",
            ["OFFICE", "VACANT COMMERCIAL LAND", "VACANT COMMERCIAL LAND"],
        ),
        ("439 PARKWOOD RD", ["SINGLE FAMILY", "VACANT LAND"]),
    ],
)
def test_shared_parcels_are_distinct(street: str, uses: list[str]) -> None:
    """Co-located parcels have their own identities and uses, with no inherited approval."""
    from sheriff_pipeline.assessments.enrichment import Neighbor

    peers = tuple(
        Neighbor(f"0001A{i:05d}000000", None, None, use) for i, use in enumerate(uses)
    )
    for peer in peers:
        candidate = replace(
            CANDIDATE,
            parid=peer.parid,
            address=street,
            shared=tuple(p.parid for p in peers),
            neighbors=peers,
            use_description=peer.use_description,
        )
        decision = classify(
            replace(PROPERTY, address=street), peer.parid, 1, {peer.parid: [candidate]}
        )
        assert decision.property_id is None and decision.evidence["review_groups"] == [
            "Shared situs",
            "Shared situs only",
        ]
