"""Frozen model, historical error and isolated experimental release regressions."""

from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.engine import Engine

from sheriff_pipeline.postgres import configured_schema
from sheriff_pipeline.valuations.commands import (
    KEY,
    REPORT,
    activate,
    lock_writer,
    score_run,
    validate,
)
from sheriff_pipeline.valuations.estimator import (
    CountyEstimator,
    Estimate,
    Features,
    ProviderMetadata,
    Residual,
    backcheck,
    factors,
    load_evidence,
    manifest,
)
from sheriff_public.exports import FIELDS, ExportRow, export_values
from sheriff_public.models import Detail

TODAY = date(2026, 12, 19)


def parcel(area: str | None, observed: date = TODAY) -> Features:
    """Build an isolated, residential fixture."""
    return Features(1, "0001", Decimal(area) if area else None, observed, "RESIDENTIAL")


def test_frozen_point_and_exclusions() -> None:
    """Calculate from the exact cents once even if external calibration is absent."""
    model = CountyEstimator(manifest(), (Decimal(320), Decimal(10201)), [], None)
    point = model.score(parcel("1500"), TODAY, 5, 100)
    assert point == Estimate(
        Decimal("289000.73"), range_reason="missing_reference_evidence"
    )
    for area, why in [
        (None, "missing_living_area"),
        ("0", "invalid_living_area"),
        ("NaN", "invalid_living_area"),
        ("319", "outside_training_support"),
        ("320", "nonpositive_prediction"),
    ]:
        assert model.score(parcel(area), TODAY, 5, 100).reason == why
    assert (
        model.score(parcel("1500", date(2021, 12, 18)), TODAY, 5, 100).reason
        == "stale_assessment"
    )
    assert (
        model.score(parcel("1500", date(2026, 12, 20)), TODAY, 5, 100).reason
        == "future_assessment"
    )


def test_parcel_weighted_inverse_cdf() -> None:
    """Repeated transactions retain one vote and the subject contributes zero weight."""
    rows = [
        Residual(str(i), 0.0 if i < 9 else 1.0, 1, 1, 1000, False) for i in range(10)
    ]
    rows.extend([rows[-1]] * 99)
    assert factors(rows, "other", 10) == (1.0, 1.0)
    assert factors(rows, "9", 10) is None
    assert factors(rows, "9", 9) == (1.0, 1.0)


@pytest.mark.skipif(
    not (REPORT / "analysis-data.csv").is_file(),
    reason="Private frozen research archive is optional",
)
def test_archived_calibration() -> None:
    """Reproduce the inspected cohort and guard against accidental refits."""
    model = load_evidence(REPORT, KEY)
    assert model.limits == (Decimal(320), Decimal(10201))
    result = backcheck(model, 100)
    assert result["all"]["coverage"] == pytest.approx(229 / 286)
    assert result["documented_prelisting"]["events"] == 65
    assert (result["all"]["lower_misses"], result["all"]["upper_misses"]) == (27, 30)


class FixtureEstimator:
    """Test-only replacement provider with its own basis and point-only output."""

    def __init__(self, version: str, amount: int) -> None:
        self.amount: Decimal = Decimal(amount)
        self.metadata: ProviderMetadata = ProviderMetadata(
            version=version,
            basis=version + " basis",
            method=version + " range",
            currency="USD",
        )

    def time_key(self, f: Features, as_of: date, age: int) -> str:
        """Fixture eligibility is independent of date."""
        return "fixed"

    def score(self, f: Features, as_of: date, age: int, minimum: int) -> Estimate:
        """Only the first fixture version supplies bounds."""
        if self.metadata.version == "fixture-one":
            return Estimate(self.amount, self.amount - 1, self.amount + 1)
        return Estimate(self.amount, range_reason="insufficient_reference_parcels")


@pytest.mark.postgres
def test_shadow_switch_and_rollback(postgres_engine: Engine) -> None:
    """Exercise immutable runs and the deployed resolver in a disposable schema."""
    schema = configured_schema(postgres_engine)
    with postgres_engine.begin() as c:
        c.exec_driver_sql(f'CREATE SCHEMA "{schema}"')
        c.exec_driver_sql(f'SET LOCAL search_path="{schema}",pg_catalog')
        c.exec_driver_sql(
            """CREATE TABLE occurrences AS SELECT 1::bigint listing_id,2::bigint property_id,'0002'::text county_parid,current_date assessed_on,'RESIDENTIAL'::text property_type,1500::numeric living_area,'["0002"]'::jsonb parcel_ids,current_date auction_date"""
        )
        c.exec_driver_sql(
            """CREATE VIEW listings AS SELECT listing_id,NULL::numeric longitude,NULL::numeric latitude,NULL::text coordinate_source,NULL::date coordinate_vintage,NULL::text accuracy,NULL::numeric estimate,NULL::numeric lower_bound,NULL::numeric upper_bound,NULL::timestamptz valued_at,NULL::text model_version,NULL::text methodology,NULL::text quality,NULL::text data_quality,NULL::numeric coverage,NULL::numeric previous_price,NULL::date previous_date FROM occurrences"""
        )
        for name in ("002-experimental-benchmarks.sql", "003-benchmark-evidence.sql"):
            sql = (
                (Path("deploy/public-platform") / name)
                .read_text()
                .replace("sheriff_sale_public", f'"{schema}"')
                .replace("BEGIN;", "")
                .replace("COMMIT;", "")
            )
            c.exec_driver_sql(sql)
        lock_writer(c)
        with (
            postgres_engine.begin() as rival,
            pytest.raises(ValueError, match="Another valuation operation"),
        ):
            lock_writer(rival)
        ids: list[UUID] = []
        for provider in [
            FixtureEstimator("fixture-one", 100),
            FixtureEstimator("fixture-two", 200),
        ]:
            c.execute(
                text("INSERT INTO benchmark_models VALUES(:v,:v,'{}')"),
                {"v": provider.metadata.version},
            )

            def run_model() -> dict[str, object]:
                """Score identical parcels with the current fixture provider."""
                return score_run(
                    c, provider, "sheriff-sales", 1, 5, 100, "fixture", "{}", False
                )

            run = run_model()
            assert run_model()["reused"]
            identity = UUID(str(run["run_id"]))
            with pytest.raises(ValueError, match="checked full-scope"):
                activate(c, identity, False)
            validate(c, identity)
            if ids:
                assert (
                    c.exec_driver_sql(
                        "SELECT estimate FROM resolved_listings"
                    ).scalar_one()
                    == 100
                )
            activate(c, identity, False)
            assert (
                c.exec_driver_sql("SELECT count(*) FROM benchmark_channel").scalar_one()
                == 1
            )
            c.exec_driver_sql("SET LOCAL sheriff.experimental='on'")
            ids.append(identity)
        assert tuple(
            c.exec_driver_sql(
                "SELECT estimate,lower_bound,range_reason,price_basis FROM resolved_listings"
            ).one()
        ) == (200, None, "insufficient_reference_parcels", "fixture-two basis")
        resolved = c.exec_driver_sql("SELECT * FROM resolved_listings").mappings().one()
        external: dict[str, object] = dict.fromkeys(Detail.model_fields)
        external.update(resolved)
        external.update(
            document_type="LISTINGS",
            sale_number="001",
            case_number="case",
            updated_at=datetime.now(UTC),
            land=None,
            building=None,
            qualified_count=0,
        )
        public = Detail.model_validate(external).model_dump(mode="json")
        assert public["estimate"] == 200 and public["range_status"] == "unavailable"
        exported = dict(
            zip(
                [key for key, _, _ in FIELDS],
                export_values(
                    ExportRow.model_validate(external),
                    datetime.now(UTC),
                    "http://localhost",
                ),
                strict=True,
            )
        )
        assert (
            exported["experimental_point"] == Decimal(200)
            and exported["experimental_lo"] is None
        )
        assert (
            exported["price_basis"] == "fixture-two basis"
            and exported["qualified_count"] == 0
        )
        activate(c, ids[0], True)
        assert tuple(
            c.exec_driver_sql(
                "SELECT estimate,lower_bound,upper_bound FROM resolved_listings"
            ).one()
        ) == (100, 99, 101)
        c.exec_driver_sql("SET LOCAL sheriff.experimental='off'")
        assert (
            c.exec_driver_sql("SELECT estimate FROM resolved_listings").scalar_one()
            is None
        )
        c.exec_driver_sql("SET LOCAL sheriff.experimental='on'")
        # A validated result takes precedence as one complete point/bounds/version.
        definition = c.exec_driver_sql(
            "SELECT pg_get_viewdef('listings'::regclass)"
        ).scalar_one()
        c.exec_driver_sql(
            "CREATE OR REPLACE VIEW listings AS "
            + definition.replace(
                "NULL::numeric AS estimate", "900::numeric AS estimate"
            )
            .replace("NULL::numeric AS lower_bound", "850::numeric AS lower_bound")
            .replace("NULL::numeric AS upper_bound", "950::numeric AS upper_bound")
        )
        assert tuple(
            c.exec_driver_sql(
                "SELECT estimate,lower_bound,upper_bound,estimate_channel,range_method FROM resolved_listings"
            ).one()
        ) == (900, 850, 950, "validated", None)
        c.exec_driver_sql("CREATE OR REPLACE VIEW listings AS " + definition)
        c.exec_driver_sql("UPDATE occurrences SET living_area=999")
        assert (
            c.exec_driver_sql(
                "SELECT estimate_reason FROM resolved_listings"
            ).scalar_one()
            == "pending_computation"
        )
