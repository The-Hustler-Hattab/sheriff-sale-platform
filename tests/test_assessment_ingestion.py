"""Isolated temporal bulk ingestion and rollback regressions."""

import csv
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from sheriff_pipeline.assessments.decisions import ParcelDecision, record_decision
from sheriff_pipeline.assessments.enrichment import (
    Candidate,
    SheriffProperty,
    classify,
    match,
)
from sheriff_pipeline.assessments.history import AssessmentValues, observe_assessment
from sheriff_pipeline.assessments.ingestion import (
    REQUIRED_HEADER,
    InputFile,
    ingest,
    prepare_file,
)
from sheriff_pipeline.assessments.models import (
    AssessmentSource,
    AssessmentStatus,
    CountyProperty,
    DecisionType,
    MatchMethod,
    MatchStatus,
    ParcelMatchHistory,
    PropertyAssessment,
    SalePropertyParcel,
)
from sheriff_pipeline.assessments.review import ReviewAction, submit_review
from sheriff_pipeline.database import Database
from sheriff_pipeline.postgres import (
    DatabaseError,
    application_relation,
    configured_schema,
    exclusive_run,
)
from sheriff_pipeline.sqlite_import import migrate_sqlite

A = "0230K00012000000"
B = "0494B0003A00000X"


def export(
    root: Path,
    day: int,
    rows: list[tuple[str, str]],
    *,
    omit: str = "",
    expected: int | None = None,
    street: str = "MAIN ST",
) -> InputFile:
    """Build a complete synthetic source manifest with a known independent count."""
    path = root / "export.csv"
    with path.open("w", newline="", encoding="utf8") as file:
        header = sorted(REQUIRED_HEADER - {omit})
        writer = csv.DictWriter(file, fieldnames=header, extrasaction="ignore")
        writer.writeheader()
        for parcel, beds in rows:
            writer.writerow(
                {
                    "PARID": parcel,
                    "ASOFDATE": f"2026-01-{day:02}",
                    "BEDROOMS": beds,
                    "STORIES": "1.5",
                    "COUNTYTOTAL": "1234.50",
                    "CLASS": "R",
                    "PROPERTYADDRESS": street,
                    "PROPERTYHOUSENUM": "6",
                    "PROPERTYZIP": "15235",
                    "MUNIDESC": "Penn Hills",
                }
            )
    return prepare_file(
        root, path, None, len(rows) if expected is None else expected, dry_run=False
    )


@pytest.mark.postgres
def test_bulk_history(
    postgres_database: Database, postgres_engine: Engine, tmp_path: Path
) -> None:
    """Compare bulk fingerprints and intervals with the existing single-property writer."""
    with postgres_engine.connect() as c:
        first = export(tmp_path, 1, [(A, "3"), (B, "")])
        assert ingest(c, first, dry_run=True)["inserted"] == 2
        with Session(c) as s:
            assert s.scalar(select(func.count()).select_from(AssessmentSource)) == 0
        assert ingest(c, first, dry_run=False)["inserted"] == 2
        assert ingest(c, first, dry_run=False)["already_processed"]
        assert (
            ingest(c, export(tmp_path, 3, [(A, "3")]), dry_run=False)["unchanged"] == 1
        )
        assert not ingest(c, export(tmp_path, 2, [(A, "4")]), dry_run=False)[
            "published"
        ]
        assert (
            ingest(c, export(tmp_path, 4, [(A, "3"), (B, "")]), dry_run=False)[
                "unchanged"
            ]
            == 2
        )
        with Session(c) as s:
            actual = s.scalars(
                select(PropertyAssessment)
                .join(CountyProperty)
                .where(CountyProperty.county_parid == A)
                .order_by(PropertyAssessment.observed_from)
            ).all()
            oracle = CountyProperty(county_parid="0000A00000000000")
            s.add(oracle)
            s.flush()
            for day, beds in ((1, 3), (3, 3), (2, 4), (4, 3)):
                src = s.scalars(
                    select(AssessmentSource).where(
                        AssessmentSource.assessment_as_of_date == date(2026, 1, day)
                    )
                ).one()
                observe_assessment(
                    s,
                    oracle.id,
                    src.id,
                    AssessmentValues(
                        bedrooms=beds,
                        stories=Decimal("1.5"),
                        county_total_value=Decimal("1234.50"),
                        class_code="R",
                        street_name="MAIN ST",
                        house_number="6",
                        zip_code="15235",
                        municipality="Penn Hills",
                    ),
                )
            reference = s.scalars(
                select(PropertyAssessment)
                .where(PropertyAssessment.property_id == oracle.id)
                .order_by(PropertyAssessment.observed_from)
            ).all()
            assert [
                (r.record_hash, r.observed_from, r.observed_until) for r in actual
            ] == [(r.record_hash, r.observed_from, r.observed_until) for r in reference]
            assert len(actual) == 3


@pytest.mark.postgres
def test_bulk_failures(
    postgres_database: Database, postgres_engine: Engine, tmp_path: Path
) -> None:
    """Failures preserve the prior source and record useful attempt diagnostics."""
    with postgres_engine.connect() as c:
        good = export(tmp_path, 1, [(A, "3")])
        ingest(c, good, dry_run=False)
        for bad in (
            export(tmp_path, 2, [(A, "bad")]),
            export(tmp_path, 2, [(A, "4"), (A, "4")]),
            export(tmp_path, 1, [(A, "0")]),
            export(tmp_path, 2, [(B, "")], expected=2),
            export(tmp_path, 2, [(A, "3")], omit="ROOF"),
        ):
            with pytest.raises(ValueError):
                ingest(c, bad, dry_run=False)
        with Session(c) as s:
            assert (
                s.scalar(
                    select(AssessmentSource.content_hash).where(
                        AssessmentSource.is_current
                    )
                )
                == good.digest
            )
            assert (
                s.scalar(
                    select(func.count())
                    .select_from(AssessmentSource)
                    .where(
                        AssessmentSource.processing_status == AssessmentStatus.FAILED
                    )
                )
                == 5
            )
        with (
            postgres_engine.connect() as other,
            exclusive_run(other),
            pytest.raises(DatabaseError),
        ):
            ingest(c, good, dry_run=False)


def test_candidate_conflicts() -> None:
    """Keep contradictory identifiers and address-only evidence out of approvals."""
    prop = SheriffProperty(1, 1, "6 MAIN STREET", "Penn Hills", "15235", [], True, True)
    candidate = Candidate(1, A, None, "6 MAIN ST", "Penn Hills", "15235", None, "house")
    assert classify(prop, A, 1, {A: [candidate]}).method == MatchMethod.EXACT
    assert (
        classify(
            prop,
            "legacy",
            1,
            {
                "legacy": [
                    Candidate(
                        1, A, "legacy", "6 MAIN ST", "Penn Hills", "15235", None, None
                    )
                ]
            },
        ).method
        == MatchMethod.ALTERNATE_ID
    )
    city = SheriffProperty(1, 1, "6 Main St", "Pittsburgh", "15235", [], True, True)
    ward = Candidate(
        1, A, None, "6 Main St", "20th Ward - PITTSBURGH", "15235", None, None
    )
    assert classify(city, A, 1, {A: [ward]}).status == MatchStatus.MATCHED
    other_ward = SheriffProperty(
        1, 1, "6 Main St", "1st Ward - Pittsburgh", "15235", [], True, True
    )
    assert classify(other_ward, A, 1, {A: [ward]}).status == MatchStatus.REVIEW_REQUIRED
    stem = A[:10]
    conflict = Candidate(2, B, A, "8 MAIN ST", "Other", "15213", None, None)
    assert (
        classify(prop, A, 1, {A: [candidate, conflict]}).status == MatchStatus.AMBIGUOUS
    )
    variant = Candidate(
        3, stem + "00000A", None, "6 MAIN ST", "Penn Hills", "15235", None, None
    )
    assert (
        classify(prop, "230-K-12", 1, {stem: [candidate, variant]}).status
        == MatchStatus.AMBIGUOUS
    )
    assert (
        classify(prop, "230-K-12", 1, {stem: [variant]}).status
        == MatchStatus.REVIEW_REQUIRED
    )
    decision = classify(prop, B, 1, {B: [conflict]})
    assert decision.property_id is None
    assert decision.evidence["conflicts"] == ["ZIP", "municipality", "address"]


@pytest.mark.postgres
def test_persistent_enrichment(
    postgres_database: Database,
    postgres_engine: Engine,
    original_sqlite: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify proposed vs approved occurrences, stale gating, manual protection and the explorer."""
    with postgres_engine.connect() as c:
        assert migrate_sqlite(original_sqlite, c, dry_run=False).ok
        first = ingest(
            c, export(tmp_path, 1, [(A, "3")], street="MICHIGAN ROAD"), dry_run=False
        )
        match(c, dry_run=True, unmatched_only=False, reevaluate=False)
        with Session(c) as s:
            assert s.scalar(select(func.count()).select_from(SalePropertyParcel)) == 0
        match(c, dry_run=False, unmatched_only=False, reevaluate=False)
        match(c, dry_run=False, unmatched_only=False, reevaluate=True)
        with Session(c) as s, s.begin():
            assert s.scalar(select(func.count()).select_from(ParcelMatchHistory)) == 4
            hit = s.scalars(
                select(SalePropertyParcel).where(
                    SalePropertyParcel.sale_property_id == 201,
                    SalePropertyParcel.source_ordinal == 1,
                )
            ).one()
            assert hit.match_status == MatchStatus.MATCHED
            record_decision(
                s,
                hit.id,
                ParcelDecision(
                    MatchStatus.MANUALLY_VERIFIED,
                    MatchMethod.MANUAL,
                    hit.property_id,
                    int(str(first["source_id"])),
                    "review-v1",
                    "PDF and county evidence agree",
                    "human",
                    DecisionType.VERIFICATION,
                    {"checked": True},
                    False,
                ),
            )
        view = application_relation(c, "current_enriched_sale_properties")
        assert (
            c.scalar(text(f"SELECT count(*) FROM {view} WHERE current_bedrooms=3")) == 1
        )
        c.commit()
        ingest(
            c, export(tmp_path, 2, [(A, "4")], street="DIFFERENT ROAD"), dry_run=False
        )
        assert (
            c.scalar(
                text(f"SELECT count(*) FROM {view} WHERE current_bedrooms IS NOT NULL")
            )
            == 0
        )
        c.commit()
        match(c, dry_run=False, unmatched_only=False, reevaluate=False)
        with Session(c) as s:
            preserved = s.scalars(
                select(SalePropertyParcel).where(
                    SalePropertyParcel.match_status == MatchStatus.MANUALLY_VERIFIED
                )
            ).one()
            assert (
                preserved.requires_review
                and preserved.reviewed_by == "human"
                and preserved.property_id is not None
            )
        assert (
            c.scalar(
                text(f"SELECT count(*) FROM {view} WHERE current_bedrooms IS NOT NULL")
            )
            == 0
        )
    pytest.importorskip("streamlit")
    from streamlit.testing.v1 import AppTest

    monkeypatch.setenv(
        "POSTGRES_URL", postgres_engine.url.render_as_string(hide_password=False)
    )
    monkeypatch.setenv("POSTGRES_SCHEMA", configured_schema(postgres_engine))
    app = AppTest.from_string(
        "from admin.pages.enriched import explorer\nfrom admin.ui import Context\nfrom sheriff_pipeline.settings import load_settings\nexplorer(Context(load_settings(),True))",
        default_timeout=30,
    ).run()
    assert not app.exception
    app.selectbox[0].select("All published sales").run()
    assert not app.exception and any(
        "6 MICHIGAN" in item.value for item in app.subheader
    )
    app.text_input[0].set_value("no-such-street").run()
    assert not app.exception and any(
        "No sheriff properties match" in item.value for item in app.info
    )


def test_local_completeness_protection(tmp_path: Path) -> None:
    """An arbitrary local file must carry independent evidence before publication."""
    file = tmp_path / "partial.csv"
    file.write_text("PARID\n", encoding="utf8")
    with pytest.raises(ValueError, match="expected-records"):
        prepare_file(tmp_path, file, None, None, dry_run=False)
    assert prepare_file(tmp_path, file, None, None, dry_run=True).path == file


@pytest.mark.postgres
def test_registered_cli_and_reports(
    postgres_database: Database,
    postgres_engine: Engine,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Run all production read commands against a real isolated schema and verify reports."""
    import json

    from sheriff_pipeline.cli import main

    monkeypatch.setenv(
        "POSTGRES_URL", postgres_engine.url.render_as_string(hide_password=False)
    )
    monkeypatch.setenv("POSTGRES_SCHEMA", configured_schema(postgres_engine))
    base = ["--data-dir", str(tmp_path), "assessments"]
    file = export(tmp_path, 1, [(A, "3")])
    assert (
        main([*base, "ingest", "--file", str(file.path), "--expected-records", "1"])
        == 0
    )
    with Session(postgres_engine) as s:
        sid = s.scalars(select(AssessmentSource.id)).one()
    assert main([*base, "ingest", "--source-id", str(sid)]) == 0
    for operation in ("status", "validate", "match-status", "enrichment-report"):
        assert main([*base, operation]) == 0
    reports = tmp_path / "reports" / "assessments"
    output = next(reports.glob("*/enrichment-report.json"))
    payload = json.loads(output.read_bytes())
    assert payload["source_hash"] == file.digest
    assert payload["coverage"]["all_upcoming"]["properties"] == 0
    assert payload["coverage_percent"]["all_upcoming"]["bedrooms"] is None
    assert (output.parent / "enrichment.csv").is_file()
    assert (
        main(
            [
                *base,
                "ingest",
                "--file",
                str(file.path),
                "--expected-records",
                "2",
                "--dry-run",
            ]
        )
        == 1
    )
    assert any(
        json.loads(p.read_bytes()).get("failures")
        for p in reports.glob("*/ingest.json")
    )


@pytest.mark.postgres
def test_audited_review(
    monkeypatch: pytest.MonkeyPatch,
    postgres_database: Database,
    postgres_engine: Engine,
    original_sqlite: Path,
    tmp_path: Path,
) -> None:
    """Preview makes zero changes, stale reviews fail, and holds survive re-evaluation."""
    with postgres_engine.connect() as c:
        migrate_sqlite(original_sqlite, c, dry_run=False)
        ingest(
            c, export(tmp_path, 1, [(A, "3")], street="MICHIGAN ROAD"), dry_run=False
        )
        match(
            c, dry_run=True, unmatched_only=False, reevaluate=True, directory=tmp_path
        )
        with Session(c) as s:
            assert s.scalar(select(func.count()).select_from(ParcelMatchHistory)) == 0
        match(c, dry_run=False, unmatched_only=False, reevaluate=True)
    for action in (
        ReviewAction.VERIFY,
        ReviewAction.CORRECT,
        ReviewAction.REJECT,
        ReviewAction.HOLD,
    ):
        with Session(postgres_engine) as session, session.begin():
            occ = session.scalars(
                select(SalePropertyParcel).order_by(SalePropertyParcel.id)
            ).first()
            assert occ
            event = session.scalar(
                select(func.max(ParcelMatchHistory.id)).where(
                    ParcelMatchHistory.sale_property_parcel_id == occ.id
                )
            )
            source = session.scalar(select(AssessmentSource.id))
            assert event and source
            args = (action, A, "Tester", "Compared original PDF and county observation")
            assert submit_review(session, occ.id, source, event, *args)
            with pytest.raises(ValueError, match="changed"):
                submit_review(session, occ.id, source, event, *args)
            last = session.scalar(
                select(func.max(ParcelMatchHistory.id)).where(
                    ParcelMatchHistory.sale_property_parcel_id == occ.id
                )
            )
            assert last and not submit_review(session, occ.id, source, last, *args)
            with pytest.raises(ValueError, match="publication changed"):
                submit_review(session, occ.id, source + 1, last, *args)
            occurrence = occ.id
    with postgres_engine.connect() as c:
        match(c, dry_run=False, unmatched_only=False, reevaluate=True)
    with Session(postgres_engine) as session:
        held = session.get(SalePropertyParcel, occurrence)
        assert (
            held
            and held.match_status == MatchStatus.REVIEW_REQUIRED
            and held.property_id is None
        )

    pytest.importorskip("streamlit")
    from streamlit.testing.v1 import AppTest

    monkeypatch.setenv(
        "POSTGRES_URL", postgres_engine.url.render_as_string(hide_password=False)
    )
    monkeypatch.setenv("POSTGRES_SCHEMA", configured_schema(postgres_engine))
    monkeypatch.setenv("SHERIFF_DATA_DIR", str(tmp_path))
    with postgres_engine.connect() as c:
        match(
            c,
            dry_run=True,
            unmatched_only=False,
            reevaluate=True,
            directory=tmp_path / "reports" / "assessments" / "fixture",
        )
    app = AppTest.from_string(
        "from admin.pages.enriched import review\nfrom admin.ui import Context\nfrom sheriff_pipeline.settings import load_settings\nreview(Context(load_settings(), True))",
        default_timeout=30,
    ).run()
    assert not app.exception
    assert any("Normalized components" in element.label for element in app.expander)
    app.selectbox[-1].select(ReviewAction.REJECT.value).run()
    app.text_input[-1].set_value("UI reviewer")
    app.text_area[-1].set_value("Checked the original page and county parcel.")
    app.button[-1].click().run()
    assert not app.exception and any(
        "Confirm" in message.value for message in app.warning
    )
    app.checkbox[-1].check()
    app.button[-1].click().run()
    assert not app.exception
    with Session(postgres_engine) as session:
        reviewed = session.get(SalePropertyParcel, occurrence)
        assert (
            reviewed
            and reviewed.match_status == MatchStatus.REJECTED
            and reviewed.reviewed_by == "UI reviewer"
        )


@pytest.mark.postgres
def test_unrepresented_shared_county_parcel(
    postgres_database: Database,
    postgres_engine: Engine,
    original_sqlite: Path,
    tmp_path: Path,
) -> None:
    """A county neighbor with no matching sheriff occurrence can block an approval."""
    import json

    neighbor = "0999Z99999000000"
    with postgres_engine.connect() as c:
        migrate_sqlite(original_sqlite, c, dry_run=False)
        ingest(
            c,
            export(tmp_path, 1, [(A, "3"), (neighbor, "0")], street="MICHIGAN ROAD"),
            dry_run=False,
        )
        match(
            c, dry_run=True, unmatched_only=False, reevaluate=True, directory=tmp_path
        )
        rows = json.loads((tmp_path / "occurrences.json").read_bytes())
        row = next(r for r in rows if r["property"] == 201 and r["ordinal"] == 1)
        assert not row["proposed_approval"]
        assert row["evidence"]["candidates"][0]["shared_parids"] == [A, neighbor]
        assert "shared county situs" in row["evidence"]["conflicts"]
        assert row["comparison_date"] and row["county_observation_date"]


@pytest.mark.postgres
def test_extended_membership_and_preview(
    postgres_database: Database,
    postgres_engine: Engine,
    original_sqlite: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Recompute exact membership on publication changes; a lookup never writes a link."""
    import json

    parid = "0297C00187000001"
    out = tmp_path / "reports" / "assessments" / "fixture"
    with postgres_engine.connect() as c:
        migrate_sqlite(original_sqlite, c, dry_run=False)
        properties = application_relation(c, "sale_properties")
        c.execute(
            text(
                f"UPDATE {properties} SET parcel_ids=CAST(:ids AS jsonb) WHERE id=201"
            ),
            {"ids": json.dumps(["297-C-187-0-1"])},
        )
        c.commit()
        ingest(
            c,
            export(tmp_path, 1, [(parid, "3")], street="MICHIGAN ROAD"),
            dry_run=False,
        )
        match(c, dry_run=True, unmatched_only=False, reevaluate=True, directory=out)
        row = next(
            r
            for r in json.loads((out / "occurrences.json").read_bytes())
            if r["property"] == 201
        )
        assert (
            row["occurrence"] is None
            and row["evidence"]["exact_extended_member"]
            and not row["proposed_approval"]
        )
        with Session(c) as session:
            assert (
                session.scalar(select(func.count()).select_from(ParcelMatchHistory))
                == 0
            )
        match(c, dry_run=False, unmatched_only=False, reevaluate=True)
        match(c, dry_run=False, unmatched_only=False, reevaluate=True)
        with Session(c) as session:
            hits = session.scalars(
                select(SalePropertyParcel).where(
                    SalePropertyParcel.sale_property_id == 201
                )
            ).one()
            assert (
                hits.property_id is None
                and hits.match_status == MatchStatus.REVIEW_REQUIRED
            )
            assert (
                session.scalar(
                    select(func.count())
                    .select_from(ParcelMatchHistory)
                    .where(ParcelMatchHistory.sale_property_parcel_id == hits.id)
                )
                == 1
            )
        ingest(c, export(tmp_path, 2, [(A, "3")]), dry_run=False)
        match(
            c,
            dry_run=True,
            unmatched_only=False,
            reevaluate=True,
            directory=tmp_path / "second",
        )
        row = next(
            r
            for r in json.loads((tmp_path / "second" / "occurrences.json").read_bytes())
            if r["property"] == 201
        )
        assert (
            row["extended_disposition"] == "absent from publication"
            and row["decision_source"] != row["membership_source"]
        )
    pytest.importorskip("streamlit")
    from streamlit.testing.v1 import AppTest

    monkeypatch.setenv("SHERIFF_DATA_DIR", str(tmp_path))
    app = AppTest.from_string(
        "from admin.pages.parcel_evidence import evidence_panel\nfrom admin.ui import Context\nfrom sheriff_pipeline.settings import load_settings\nevidence_panel(Context(load_settings(),True))",
        default_timeout=30,
    ).run()
    app.selectbox[0].select("All snapshots").run()
    app.selectbox[1].select("Extended identifier").run()
    assert (
        not app.exception
        and app.selectbox[-1].label == "Source page for this printed identifier"
    )
