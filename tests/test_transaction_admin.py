"""Administration confirmation and bounded transaction explorer interactions."""

import json
from datetime import date
from pathlib import Path

import pytest
from sqlalchemy.engine import Engine
from test_transaction_ingestion import initialize, sale, write_source

from sheriff_pipeline.postgres import configured_schema
from sheriff_pipeline.transactions.ingestion import ingest


def test_market_report_is_local_and_explains_samples(tmp_path: Path) -> None:
    """Report controls reveal evidence without launching database work."""
    pytest.importorskip("streamlit")
    from streamlit.testing.v1 import AppTest
    from test_transaction_market import clean_event

    from sheriff_pipeline.transactions.market_rules import classify

    folder = tmp_path / "reports/transactions/market-validation/fixture"
    (folder / "private").mkdir(parents=True)
    (folder / "summary.json").write_text(
        json.dumps(
            {
                "rule_version": "fixture-v2",
                "policy": "Fixture criteria",
                "dictionary_status": "Unverified dictionary",
                "sampling": "Deterministic fixture sample",
                "snapshot": {"at": "2026-12-14", "read_only": "on"},
            }
        )
    )
    (folder / "cohorts.json").write_text('[{"scope":"county","events":1}]')
    (folder / "eligible_quality.json").write_text('[{"events":1,"malformed_dates":0}]')
    sample = classify(clean_event(), date(2026, 12, 14)).model_dump(mode="json") | {
        "category": "apparently clean"
    }
    (folder / "private/samples.json").write_text(json.dumps([sample]))
    app = AppTest.from_string(
        f"from pathlib import Path\nfrom admin.pages.transaction_market import market_report\nmarket_report(Path({str(tmp_path)!r}))"
    ).run()
    assert not app.exception
    app.selectbox(key="market-audit-table").select("Existing eligible quality").run()
    app.toggle(key="market-private-evidence").set_value(True).run()
    assert not app.exception and len(app.dataframe) == 2
    assert app.dataframe[1].value.iloc[0]["category"] == "apparently clean"
    assert not (tmp_path / "admin-jobs").exists()


def test_transaction_controls_and_filters(
    postgres_engine: Engine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Form submissions filter events; reruns never trigger ingestion and writes require confirmation."""
    pytest.importorskip("streamlit")
    from streamlit.testing.v1 import AppTest

    from admin.jobs import JobError, JobManager, JobRequest, Operation
    from sheriff_pipeline.settings import load_settings

    initialize(postgres_engine)
    source = write_source(tmp_path / "sales.csv", [sale(FULL_ADDRESS="10 MAIN ST")])
    ingest(postgres_engine, tmp_path, source, expected=1)
    monkeypatch.setenv(
        "POSTGRES_URL", postgres_engine.url.render_as_string(hide_password=False)
    )
    monkeypatch.setenv("POSTGRES_SCHEMA", configured_schema(postgres_engine))
    monkeypatch.setenv("SHERIFF_DATA_DIR", str(tmp_path))
    app = AppTest.from_string(
        """
from admin.pages.transaction_ingestion import management,database_explorer
from admin.ui import Context
from sheriff_pipeline.settings import load_settings
context=Context(load_settings(),True)
management(context)
database_explorer(context)
""",
        default_timeout=20,
    ).run()
    assert not app.exception
    assert app.button(key="tx-TX_INGEST-launch").disabled
    app.text_input(key="tx-parcel").set_value("0001A00001000000")
    app.form_submit_button[0].click().run()
    assert not app.exception
    assert len(app.dataframe[0].value) == 1
    app.text_input(key="tx-parcel").set_value("unmatched-search")
    app.form_submit_button[0].click().run()
    assert not app.exception
    assert len(app.dataframe[0].value) == 0
    assert not (tmp_path / "admin-jobs").exists()
    request = JobRequest(
        operation=Operation.TX_INGEST,
        data_dir=tmp_path,
        transaction_path=source,
        expected_records=1,
    )
    assert request.arguments()[-2:] == ["--expected-records", "1"]
    with pytest.raises(JobError, match="Confirm"):
        JobManager(tmp_path).start(request, load_settings())
