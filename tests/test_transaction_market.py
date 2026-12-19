"""Read-only market preview regression tests, including disposable PostgreSQL evidence."""

import json
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import DBAPIError
from test_transaction_ingestion import initialize, sale, write_source

from sheriff_pipeline.postgres import application_relation
from sheriff_pipeline.transactions.ingestion import ingest
from sheriff_pipeline.transactions.market_report import audit, replay, summarize
from sheriff_pipeline.transactions.market_rules import CodePair, MarketEvent, classify
from sheriff_pipeline.transactions.snapshot import enforce_read_only


def clean_event() -> MarketEvent:
    """A coherent source-labeled single-parcel sale with resolved identity."""
    return MarketEvent(
        id=1,
        source_id=1,
        source_hash="a" * 64,
        old_rule="v1",
        before="ELIGIBLE",
        resolution="PROVISIONAL",
        book="1",
        page="2",
        sold=date(2020, 1, 1),
        recorded=date(2020, 1, 2),
        amount=Decimal(180000),
        reported_amount=Decimal(180000),
        conflicting=False,
        uncertain=False,
        unresolved_links=0,
        parcel_ids=["0001A00001000000"],
        property_ids=[1],
        pairs=[
            CodePair(
                code="0",
                description="VALID SALE",
                instrument="DE",
                instrument_description="DEED",
            )
        ],
        observations=1,
        signatures=1,
        malformed_dates=False,
        consideration_conflict=False,
        missing_consideration=False,
        date_conflict=False,
        pairs_conflict=False,
    )


@pytest.mark.parametrize(
    "change,reason",
    [
        ({"conflicting": True}, "conflicting identity"),
        ({"uncertain": True}, "uncertain identity"),
        ({"unresolved_links": 1}, "unresolved parcel link"),
        ({"parcel_ids": ["a", "b", "c"]}, "multi-parcel consideration"),
        ({"malformed_dates": True}, "malformed dates"),
        ({"amount": Decimal(0)}, "nonpositive or nominal consideration"),
    ],
)
def test_conservative_flags(change: dict[str, object], reason: str) -> None:
    """Ambiguous evidence is reviewed; price never supplies market validity."""
    event = MarketEvent.model_validate(clean_event().model_dump() | change)
    result = classify(event, date(2026, 12, 14))
    assert result.after == "REVIEW" and reason in result.flags
    assert result.parcel_amount is None
    if reason == "multi-parcel consideration":
        assert result.deed_amount == Decimal(180000)


def test_unknown_contradiction_and_exclusions() -> None:
    """Exact published descriptions support decisions, while unknown pairs do not."""
    event = clean_event()
    assert classify(event, date(2026, 12, 14)).after == "ELIGIBLE"
    for code, description, expected in [
        ("ZZ", "VALID SALE", "REVIEW"),
        ("0", "SHERIFF SALE", "REVIEW"),
        ("1", "SHERIFF SALE", "EXCLUDED"),
        ("3", "LOVE AND AFFECTION SALE", "EXCLUDED"),
        ("99", "CORRECTIVE DEED / DUPLICATE SALE", "EXCLUDED"),
    ]:
        pair = CodePair(
            code=code,
            description=description,
            instrument="DE",
            instrument_description="DEED",
        )
        event.pairs = [pair]
        assert classify(event, date(2026, 12, 14)).after == expected
        if expected == "EXCLUDED":
            conflicting_event = event.model_copy(update={"conflicting": True})
            assert classify(conflicting_event, date(2026, 12, 14)).after == "REVIEW"
    event.pairs = [
        CodePair(
            code="0",
            description="VALID SALE",
            instrument="SD",
            instrument_description="SHERIFF DEED",
        )
    ]
    assert classify(event, date(2026, 12, 14)).after == "REVIEW"


def test_overlap_and_duplicate_detection(tmp_path: Path) -> None:
    """Intersection and union use boolean membership, not differences of totals."""
    private = tmp_path / "private"
    private.mkdir()
    (private / "listed.csv").write_text("property_id\n")
    (private / "features.csv").write_text(
        "property_id,source_id,observed,source_modified_at,downloaded_at,observed_until,class_code,area\n"
    )
    events = []
    for index, (conflict, uncertain) in enumerate(
        [(True, True), (True, False), (False, True), (False, False)], 1
    ):
        event = clean_event().model_copy(
            update={"id": index, "conflicting": conflict, "uncertain": uncertain}
        )
        events.append(classify(event, date(2026, 12, 14)).model_dump_json())
    path = private / "events.jsonl"
    path.write_text("\n".join(events))
    result = summarize(tmp_path)
    overlap = result["overlap"]
    assert overlap == [
        {
            "before": "ELIGIBLE",
            "events": 4,
            "conflicting": 2,
            "uncertain": 2,
            "intersection": 1,
            "distinct_union": 3,
        }
    ]
    (private / "features.csv").write_text(
        "property_id,source_id,observed,source_modified_at,downloaded_at,observed_until,class_code,area\n"
        "1,1,2019-01-01,2019-01-02,2019-01-03,,R,1200\n"
        "1,2,2025-01-01,2025-01-02,2025-01-03,,R,1400\n"
    )
    summarize(tmp_path)
    feature_rows = json.loads((tmp_path / "features.json").read_bytes())
    assert all(row["dated_ready"] and row["later_proxy"] for row in feature_rows)
    # Later evidence alone must never make historical features ready.
    (private / "features.csv").write_text(
        "property_id,source_id,observed,source_modified_at,downloaded_at,observed_until,class_code,area\n"
        "1,2,2025-01-01,2025-01-02,2025-01-03,,R,1400\n"
    )
    summarize(tmp_path)
    feature_rows = json.loads((tmp_path / "features.json").read_bytes())
    assert all(not row["dated_ready"] and row["later_proxy"] for row in feature_rows)
    path.write_text("\n".join(events + [events[0]]))
    with pytest.raises(ValueError, match="Duplicate canonical"):
        summarize(tmp_path)


def test_read_only_database_audit(postgres_engine: Engine, tmp_path: Path) -> None:
    """Real writes occur only in disposable schemas; audit cannot execute DML."""
    initialize(postgres_engine)
    parid = "0001A00001000000"
    with postgres_engine.begin() as c:
        c.execute(
            text(
                f"INSERT INTO {application_relation(c, 'properties')} (county_parid,is_active) VALUES (:parid,true)"
            ),
            {"parid": parid},
        )
    rows = [
        sale(),
        sale(),
        sale(DEEDBOOK="3", SALEDATE="2021-01-01", RECORDDATE="2021-01-02"),
        sale(DEEDBOOK="5", INSTRTYP="", PRICE="100"),
        sale(DEEDBOOK="5", INSTRTYP="", PRICE="200"),
        sale("0001A00002000000", DEEDBOOK="7"),
    ]
    report = ingest(
        postgres_engine,
        tmp_path,
        write_source(tmp_path / "source.csv", rows),
        expected=len(rows),
    )
    assert report["events"] == 5
    with postgres_engine.connect() as c:
        enforce_read_only(c)
        assert c.scalar(text("SHOW transaction_read_only")) == "on"
        with pytest.raises(DBAPIError):
            c.execute(
                text(
                    f"DELETE FROM {application_relation(c, 'property_transactions')} WHERE false"
                )
            )
    before: list[int] = []
    names = (
        "property_transactions",
        "transaction_classifications",
        "transaction_source_rows",
    )
    with postgres_engine.connect() as c:
        before = [
            int(
                c.scalar(text(f"SELECT count(*) FROM {application_relation(c, n)}"))
                or 0
            )
            for n in names
        ]
    path = audit(postgres_engine, tmp_path)
    result = json.loads(path.read_bytes())
    assert result["snapshot"]["read_only"] == "on"
    assert result["totals"]["events"] == 5
    assert result["totals"]["eligible"] == 2  # legitimate repeat sales survive
    assert result["totals"]["conflicting"] == 2
    assert result["totals"]["uncertain"] == 2
    with postgres_engine.connect() as c:
        after = [
            int(
                c.scalar(text(f"SELECT count(*) FROM {application_relation(c, n)}"))
                or 0
            )
            for n in names
        ]
    assert after == before
    replay_path = replay(path.parent, tmp_path)
    assert json.loads(replay_path.read_bytes())["totals"] == result["totals"]
    (path.parent / "private/listed.csv").write_text("property_id\n999\n")
    with pytest.raises(ValueError, match="hash mismatch"):
        replay(path.parent, tmp_path)
