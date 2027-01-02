"""Production release safeguards, with opt-in tests on the isolated PG18 fixture."""

import json
import os
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.exc import DBAPIError

from sheriff_avm.bundle import PIN, Scorer, package, sha, transfer
from sheriff_avm.worker import container_peak, run

FIXTURE = pytest.mark.skipif(
    os.getenv("AVM_RELEASE_TEST") != "1", reason="Requires disposable 55497 fixture"
)
BUNDLE = Path("data/avm/release54/inference.zip")


def test_container_peak(tmp_path: Path) -> None:
    """Support both Docker Desktop v1 and unified v2 without assuming Linux."""
    assert container_peak(tmp_path) is None
    (tmp_path / "memory").mkdir()
    (tmp_path / "memory/memory.max_usage_in_bytes").write_text("12345\n")
    assert container_peak(tmp_path) == 12345
    (tmp_path / "memory.peak").write_text("23456\n")
    assert container_peak(tmp_path) == 23456


def test_corruption_and_no_credentials(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Corruption and missing SAS must fail before any network activity."""
    bad = tmp_path / "bad.zip"
    bad.write_bytes(b"bad")
    with pytest.raises(ValueError, match="hash"):
        Scorer(bad)
    for key, upload in [("AVM_READ_SAS", False), ("AVM_CREATE_SAS", True)]:
        monkeypatch.delenv(key, raising=False)
        with pytest.raises(ValueError, match="Missing"):
            transfer(bad, upload)


def test_release_gates() -> None:
    """No push may publish ingestion or run a valuation deployment."""
    workflow = Path(".github/workflows/deploy-sheriff-ingestion.yml").read_text()
    assert "deploy:\n    if: github.event_name == 'workflow_dispatch'" in workflow
    assert (
        "if: github.event_name == 'workflow_dispatch'\n        id: publish" in workflow
    )
    valuation = Path(".github/workflows/deploy-sheriff-valuation.yml").read_text()
    assert "  push:" not in valuation and "deploy_suspended" in valuation
    job = Path("k8s/valuation.yaml").read_text()
    for required in (
        "suspend: true",
        "concurrencyPolicy: Forbid",
        "automountServiceAccountToken: false",
        "emptyDir:",
        "memory: 1Gi",
        "timeZone: America/New_York",
        "activeDeadlineSeconds: 1200",
    ):
        assert required in job
    assert "persistentVolumeClaim" not in job and "OWNER" not in job
    assert "spec.suspend=true" in Path("deploy/ingestion/deploy.sh").read_text()


@FIXTURE
def test_replay(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Repackage and repeat import with an independent Windows scoring pass."""
    path = tmp_path / "model.zip"
    package(path)
    assert sha(path.read_bytes()) == PIN
    scorer = Scorer(path)
    assert scorer.smoke() == Scorer(BUNDLE).smoke()
    monkeypatch.setenv(
        "AVM_DATABASE_URL", "postgresql+psycopg2://sheriff_avm@127.0.0.1:55497/postgres"
    )
    for full in (True, False):
        folder = tmp_path / str(full)
        folder.mkdir()
        run(folder, scorer, full, True)


@FIXTURE
def test_isolated_release() -> None:
    """Exercise privileges, tamper rejection, fallback, precedence and stale suppression."""
    owner = create_engine("postgresql+psycopg2://avmtest@127.0.0.1:55497/postgres")
    with owner.connect() as c:
        assert (
            c.exec_driver_sql("show server_version_num").scalar_one().startswith("18")
        )
        c.exec_driver_sql("set local sheriff.experimental='on'")
        assert (
            c.exec_driver_sql(
                "select count(*) from sheriff_avm_private.releases"
            ).scalar_one()
            == 1
        )
        assert (
            c.exec_driver_sql(
                "select count(*) from sheriff_sale_public.benchmark_members where run_id in (select run_id from sheriff_avm_private.releases)"
            ).scalar_one()
            == 2911
        )
        for role in ["sheriff_web", "sheriff_avm"]:
            assert not c.exec_driver_sql(
                "select has_function_privilege(%s,'sheriff_avm_private.choose(uuid)','EXECUTE') or has_table_privilege(%s,'sheriff_sale_public.benchmark_channel','UPDATE')",
                (role, role),
            ).scalar_one()
        assert not c.exec_driver_sql(
            "select has_function_privilege('sheriff_web','sheriff_avm_private.stage(text,text,jsonb,boolean)','EXECUTE')"
        ).scalar_one()
        query = "select model_version,estimate,estimate_reason from sheriff_sale_public.avm_release_listings where listing_id=1"
        original = c.exec_driver_sql(query).one()
        assert original.model_version.startswith("allegheny_residential_xgb")
        c.exec_driver_sql("select sheriff_avm_private.choose(null)")
        assert c.exec_driver_sql(query).one().model_version.startswith("countywide_ols")
        c.exec_driver_sql(
            "select sheriff_avm_private.choose(run_id) from sheriff_avm_private.releases"
        )
        assert c.exec_driver_sql(query).one() == original
        c.exec_driver_sql(
            "update sheriff_sale_public.rolling_market_listings set bedrooms=99 where listing_id=1"
        )
        assert c.exec_driver_sql(query).one().estimate is None
        c.exec_driver_sql(
            "update sheriff_sale_public.rolling_market_listings set estimate_channel='validated',model_version='validated_fixture',estimate=123 where listing_id=1"
        )
        assert c.exec_driver_sql(query).one().estimate == 123
        c.rollback()
    worker = create_engine("postgresql+psycopg2://sheriff_avm@127.0.0.1:55497/postgres")
    with worker.connect() as c:
        snapshot = c.exec_driver_sql(
            "select digest from sheriff_avm_private.pending"
        ).scalar_one()
        rows = [
            dict(r)
            for r in c.exec_driver_sql(
                "select property_id id,point,lo,hi,reason,evidence_quality quality,comp_count n from sheriff_avm_private.cached"
            ).mappings()
        ]
        rows[0]["point"] = 1
        with pytest.raises(DBAPIError, match="Prediction mismatch"):
            c.exec_driver_sql(
                "select sheriff_avm_private.stage(%s,%s,%s::jsonb,true)",
                (snapshot, PIN, json.dumps(rows, default=str)),
            )
    with owner.connect() as c:
        c.exec_driver_sql("set local sheriff.experimental='on'")
        assert c.exec_driver_sql(query).one() == original
        assert (
            c.exec_driver_sql(
                "select count(*) from sheriff_avm_private.history"
            ).scalar_one()
            == 1
        )
