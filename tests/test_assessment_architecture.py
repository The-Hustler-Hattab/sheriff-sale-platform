"""Assessment architecture regression tests on isolated, schema-translated PostgreSQL."""

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from alembic import command
from sqlalchemy import delete, func, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from sheriff_pipeline.assessments.decisions import ParcelDecision, record_decision
from sheriff_pipeline.assessments.history import (
    AssessmentValues,
    observe_assessment,
    publish_assessment_source,
)
from sheriff_pipeline.assessments.models import (
    AssessmentObservation,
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
from sheriff_pipeline.database import Database, PropertyRow
from sheriff_pipeline.db_cli import _assessment_issues
from sheriff_pipeline.postgres import (
    SHERIFF_TABLES,
    alembic_config,
    application_relation,
    checked_connection,
    upgrade_schema,
)
from sheriff_pipeline.sqlite_import import migrate_sqlite


def source(session: Session, day: int) -> AssessmentSource:
    """Register a synthetic archived resource."""
    result = AssessmentSource(
        dataset_id="county",
        resource_id="bulk",
        resource_name="Export",
        source_url="https://example.org/data",
        original_filename=f"{day}.csv",
        storage_path=f"raw/{day}.csv",
        file_format="CSV",
        content_hash=f"{day:064x}",
        file_size_bytes=500,
        assessment_as_of_date=date(2026, 1, day),
        processing_status=AssessmentStatus.PROCESSED,
    )
    session.add(result)
    session.flush()
    return result


@pytest.mark.postgres
def test_temporal_backfill_and_publication(
    postgres_database: Database, postgres_engine: Engine
) -> None:
    """Backfill between equal observations, preserve reversion, and publish atomically."""
    with Session(postgres_engine) as session:
        parcel = CountyProperty(county_parid="0494B0003A00000X")
        session.add(parcel)
        one, two, three, four = (source(session, day) for day in range(1, 5))
        values = AssessmentValues(bedrooms=3, county_total_value=Decimal("10.20"))
        changed = AssessmentValues(bedrooms=4, county_total_value=Decimal("10.2"))
        first = observe_assessment(session, parcel.id, one.id, values)
        assert (
            first.county_total_value == Decimal("10.20") and first.lot_area_sqft is None
        )
        assert observe_assessment(session, parcel.id, three.id, values).id == first.id
        assert observe_assessment(session, parcel.id, three.id, values).id == first.id
        middle = observe_assessment(session, parcel.id, two.id, changed)
        assert first.observed_until == two.assessment_as_of_date
        assert middle.observed_until == three.assessment_as_of_date
        assert (
            session.scalar(select(func.count()).select_from(AssessmentObservation)) == 3
        )
        assert session.scalar(select(func.count()).select_from(PropertyAssessment)) == 3
        assert publish_assessment_source(session, three.id)
        assert not publish_assessment_source(session, one.id)
        four.processing_status = AssessmentStatus.FAILED
        session.flush()
        with pytest.raises(ValueError, match="successfully"):
            publish_assessment_source(session, four.id)
        view = application_relation(
            session.connection(), "current_property_assessments"
        )
        record = session.execute(
            text(f"SELECT county_parid, bedrooms, observed_from FROM {view}")
        ).one()
        assert tuple(record) == (parcel.county_parid, 3, three.assessment_as_of_date)
        for end in (None, date(2026, 1, 3), date(2026, 1, 2)):
            with pytest.raises(IntegrityError), session.begin_nested():
                session.add(
                    PropertyAssessment(
                        property_id=parcel.id,
                        assessment_source_document_id=two.id,
                        record_hash="a" * 64,
                        observed_from=date(2026, 1, 2),
                        observed_until=end,
                    )
                )
                session.flush()
        for invalid in (parcel.county_parid, "0123", "0123456789ABCDE-"):
            with pytest.raises(IntegrityError), session.begin_nested():
                session.add(CountyProperty(county_parid=invalid))
                session.flush()
        parcel.is_active = False
        session.flush()
        assert session.scalar(text(f"SELECT count(*) FROM {view}")) == 0
        assert session.get(CountyProperty, parcel.id) is parcel
        assert not _assessment_issues(session.connection())
        missing = CountyProperty(county_parid="0000000000000001")
        session.add(missing)
        session.flush()
        session.add(
            AssessmentObservation(
                assessment_source_document_id=one.id, property_id=missing.id
            )
        )
        session.flush()
        assert len(_assessment_issues(session.connection())) == 1


def test_assessment_fingerprint() -> None:
    """Business normalization retains nulls and excludes operational attributes."""
    assert (
        AssessmentValues(
            street_name="  MAIN ", county_land_value=Decimal("10.00")
        ).fingerprint()
        == AssessmentValues(
            street_name="MAIN", county_land_value=Decimal("10")
        ).fingerprint()
    )
    assert (
        AssessmentValues(bedrooms=0).fingerprint() != AssessmentValues().fingerprint()
    )
    with pytest.raises(ValueError):
        AssessmentValues(county_land_value=Decimal("0.001"))


@pytest.mark.postgres
def test_existing_data_upgrade_downgrade(
    postgres_engine: Engine, original_sqlite: Path
) -> None:
    """Compare every original row and field across a populated upgrade and rollback."""
    with checked_connection(postgres_engine) as connection:
        upgrade_schema(connection)
        assert migrate_sqlite(original_sqlite, connection, dry_run=False).ok
        config = alembic_config()
        config.attributes["connection"] = connection
        command.downgrade(config, "0002_quality_findings")

        def snapshot() -> list[list[object]]:
            return [
                list(
                    connection.execute(
                        text(
                            f"SELECT to_jsonb(r) - 'legal' FROM {application_relation(connection, name)} r ORDER BY id"
                        )
                    ).scalars()
                )
                for name in SHERIFF_TABLES
            ]

        before = snapshot()
        assert all(before)
        connection.commit()
        upgrade_schema(connection)
        upgrade_schema(connection)
        assert snapshot() == before
        connection.commit()
        command.downgrade(config, "0002_quality_findings")
        assert snapshot() == before


@pytest.mark.postgres
def test_matching_views_audit_and_reprocessing(
    postgres_database: Database, postgres_engine: Engine, original_sqlite: Path
) -> None:
    """Exercise approval, ambiguous multi-parcel evidence, corrections and detachment."""
    with checked_connection(postgres_engine) as connection:
        assert migrate_sqlite(original_sqlite, connection, dry_run=False).ok
    with Session(postgres_engine) as session:
        conn = session.connection()
        enriched = application_relation(conn, "current_enriched_sale_properties")
        review = application_relation(conn, "parcel_matches_requiring_review")
        upcoming = application_relation(conn, "upcoming_enriched_sale_properties")
        assert (
            session.scalar(
                text(f"SELECT count(*) FROM {enriched} WHERE property_id IS NULL")
            )
            == 1
        )
        a, b = (
            CountyProperty(county_parid="0230K00012000000"),
            CountyProperty(county_parid="0230K0001200000A"),
        )
        session.add_all([a, b])
        src = source(session, 1)
        for p in (a, b):
            observe_assessment(session, p.id, src.id, AssessmentValues(bedrooms=3))
        publish_assessment_source(session, src.id)

        def occurrence(
            row: int, doc: int, ordinal: int, raw: str
        ) -> SalePropertyParcel:
            return SalePropertyParcel(
                sale_property_id=row,
                original_sale_property_id=row,
                sheriff_source_document_id=doc,
                source_ordinal=ordinal,
                raw_parcel_id=raw,
            )

        first = occurrence(201, 22, 0, "001-X-2")
        second = occurrence(201, 22, 1, "230-K-12")
        prior = occurrence(101, 17, 0, "001-X-2")
        session.add_all([first, second, prior])
        session.flush()

        def decision(
            status: MatchStatus,
            method: MatchMethod | None,
            target: int | None,
            kind: DecisionType,
            review: bool = False,
        ) -> ParcelDecision:
            return ParcelDecision(
                status,
                method,
                target,
                src.id,
                "v1",
                "Source and identifier compared",
                "reviewer",
                kind,
                {"page": 2},
                review,
            )

        auto = decision(
            MatchStatus.MATCHED, MatchMethod.NORMALIZED, a.id, DecisionType.AUTOMATED
        )
        for occ in (first, prior):
            record_decision(session, occ.id, auto)
        record_decision(
            session,
            second.id,
            decision(MatchStatus.AMBIGUOUS, None, None, DecisionType.AMBIGUITY, True),
        )
        assert session.scalar(text(f"SELECT count(*) FROM {enriched}")) == 2
        assert (
            session.scalar(
                text(f"SELECT count(*) FROM {enriched} WHERE current_bedrooms=3")
            )
            == 1
        )
        assert (
            session.scalar(
                text(f"SELECT count(*) FROM {review} WHERE property_id IS NULL")
            )
            == 1
        )
        record_decision(
            session,
            second.id,
            decision(MatchStatus.UNMATCHED, None, None, DecisionType.REEVALUATION),
        )
        for invalid in (
            decision(
                MatchStatus.MATCHED, MatchMethod.ADDRESS, a.id, DecisionType.AUTOMATED
            ),
            decision(MatchStatus.AMBIGUOUS, None, b.id, DecisionType.AMBIGUITY, True),
            decision(MatchStatus.MATCHED, None, None, DecisionType.AUTOMATED),
        ):
            with pytest.raises(IntegrityError), session.begin_nested():
                record_decision(session, second.id, invalid)
        with pytest.raises(IntegrityError), session.begin_nested():
            session.add(occurrence(201, 22, 1, "230-K-12"))
            session.flush()
        record_decision(
            session,
            first.id,
            decision(
                MatchStatus.MANUALLY_VERIFIED,
                MatchMethod.MANUAL,
                b.id,
                DecisionType.CORRECTION,
            ),
        )
        history = list(
            session.scalars(
                select(ParcelMatchHistory)
                .where(ParcelMatchHistory.sale_property_parcel_id == first.id)
                .order_by(ParcelMatchHistory.id)
            )
        )
        assert [(h.previous_property_id, h.new_property_id) for h in history] == [
            (None, None),
            (None, a.id),
            (a.id, b.id),
        ]
        assert first.reviewed_by == "reviewer"
        with pytest.raises(IntegrityError), session.begin_nested():
            session.execute(delete(ParcelMatchHistory))
        sales = application_relation(conn, "sale_records")
        session.execute(
            text(
                f"UPDATE {sales} SET sale_status='ACTIVE', sale_date=(now() AT TIME ZONE 'America/New_York')::date WHERE id=200"
            )
        )
        assert session.scalar(text(f"SELECT count(*) FROM {upcoming}")) == 2
        session.execute(text(f"UPDATE {sales} SET sale_date=sale_date-1 WHERE id=200"))
        assert session.scalar(text(f"SELECT count(*) FROM {upcoming}")) == 0
        session.delete(session.get_one(PropertyRow, 201))
        session.flush()
        session.refresh(first)
        assert first.sale_property_id is None and first.original_sale_property_id == 201
        assert (
            session.scalar(
                select(func.count())
                .select_from(ParcelMatchHistory)
                .where(ParcelMatchHistory.sale_property_parcel_id == first.id)
            )
            == 3
        )


@pytest.mark.postgres
def test_read_only_dashboard_overview(
    postgres_database: Database,
    postgres_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Render empty and populated dashboards using the disposable schema."""
    pytest.importorskip("streamlit")
    from streamlit.testing.v1 import AppTest

    from sheriff_pipeline.postgres import configured_schema

    monkeypatch.setenv(
        "POSTGRES_URL", postgres_engine.url.render_as_string(hide_password=False)
    )
    monkeypatch.setenv("POSTGRES_SCHEMA", configured_schema(postgres_engine))
    monkeypatch.setenv("SHERIFF_DATA_DIR", str(tmp_path))
    # Enforce read-only transactions for the dashboard's independent pool.
    monkeypatch.setenv("PGOPTIONS", "-c default_transaction_read_only=on")
    app = AppTest.from_string(
        "from admin.ui import Context\n"
        "from admin.pages.operations import database_page\n"
        "from sheriff_pipeline.settings import load_settings\n"
        "database_page(Context(load_settings(), True))",
        default_timeout=30,
    ).run()
    assert not app.exception
    assert any("Phase 2.3" in item.value for item in app.info)
    with Session(postgres_engine) as session:
        session.add(CountyProperty(county_parid="0000A00000000000"))
        session.commit()
    app.run()
    assert not app.exception
    assert not any("Phase 2.3" in item.value for item in app.info)
    overview = next(
        item.value for item in app.dataframe if "Measure" in item.value.columns
    )
    assert (
        overview.loc[overview["Measure"] == "Canonical properties", "Value"].item()
        == "1"
    )
    for learning in (True, False):
        guide = AppTest.from_string(
            "from admin.ui import Context\nfrom admin.pages.guide import architecture_page\n"
            "from sheriff_pipeline.settings import load_settings\n"
            f"architecture_page(Context(load_settings(), {learning}))"
        ).run()
        assert not guide.exception
        assert any("fingerprint" in item.value for item in guide.markdown)
