"""Offline archive, read-only database and dashboard integration checks."""

from pathlib import Path

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import DBAPIError

from sheriff_pipeline.assessments.source import (
    AssessmentError,
    Catalog,
    Publisher,
    Resource,
    download,
)
from sheriff_pipeline.transactions.datastore import paginate
from sheriff_pipeline.transactions.snapshot import enforce_read_only


def test_sales_archive_reuse_and_rollback(tmp_path: Path) -> None:
    """Failed validation must preserve the last completed sales pointer."""
    resource = Resource(
        id="sales", name="sales", url="https://data.wprdc.org/example", format="CSV"
    )
    catalog = Catalog(
        id="sales-package",
        title="sales",
        organization=Publisher(title="County"),
        resources=[resource],
    )
    folder = tmp_path / "raw/transactions/combined"
    with httpx.Client(
        transport=httpx.MockTransport(
            lambda _: httpx.Response(
                200,
                headers={"content-type": "text/csv"},
                stream=httpx.ByteStream(b"PARID,PRICE\n001,2\n"),
            )
        )
    ) as client:
        first = download(
            client, tmp_path, catalog, resource, archive_folder=folder, retries=0
        )
        second = download(
            client, tmp_path, catalog, resource, archive_folder=folder, retries=0
        )
        assert first == second

        def reject(path: Path) -> None:
            raise AssessmentError("count mismatch")

        with pytest.raises(AssessmentError):
            download(
                client,
                tmp_path,
                catalog,
                resource,
                archive_folder=folder,
                retries=0,
                validate_file=reject,
            )
        assert (folder / "sales.latest").read_text() == first[1].sha256


def test_datastore_fallback(tmp_path: Path) -> None:
    """Stable pagination preserves response bytes and rejects a changing total."""
    resource = Resource(
        id="sales",
        name="sales",
        url="https://data.wprdc.org/example",
        format="CSV",
        last_modified=None,
    )
    from datetime import UTC, datetime

    resource.last_modified = datetime(2026, 1, 1, tzinfo=UTC)
    catalog = Catalog(
        id="sales-package",
        title="sales",
        organization=Publisher(title="County"),
        resources=[resource],
    )
    changing = False

    def respond(req: httpx.Request) -> httpx.Response:
        if req.url.path.endswith("package_show"):
            return httpx.Response(
                200, json={"success": True, "result": catalog.model_dump(mode="json")}
            )
        read = req.url.params["limit"] != "0"
        return httpx.Response(
            200,
            json={
                "success": True,
                "result": {
                    "total": 2 if changing and read else 1,
                    "fields": [{"id": "_id"}, {"id": "PARID"}],
                    "records": [{"_id": 1, "PARID": "001"}] if read else [],
                },
            },
        )

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        path = paginate(client, resource, catalog, tmp_path, 0)
        assert "001" in path.read_text() and (path.parent / "page-0.json").exists()
        changing = True
        with pytest.raises(AssessmentError):
            paginate(client, resource, catalog, tmp_path, 0)
        assert (tmp_path / "sales.latest").read_text() == path.parent.name


def test_read_only_guard(postgres_engine: Engine) -> None:
    """The disposable server rejects DDL in the same transaction used for export."""
    with postgres_engine.connect() as conn, conn.begin():
        enforce_read_only(conn)
        assert conn.scalar(text("SHOW transaction_isolation")) == "repeatable read"
        with pytest.raises(DBAPIError, match="read-only"):
            conn.execute(
                text("CREATE TABLE public.forbidden_transaction_test (id int)")
            )


def test_transaction_page_reruns(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Visiting and rerunning the page must leave the job queue empty."""
    pytest.importorskip("streamlit")
    from streamlit.testing.v1 import AppTest

    monkeypatch.setenv("SHERIFF_DATA_DIR", str(tmp_path))
    app = AppTest.from_string(
        "from admin.pages.transactions import explorer\nfrom admin.ui import Context\nfrom sheriff_pipeline.settings import load_settings\nexplorer(Context(load_settings(),True))"
    )
    app.run().run()
    assert not app.exception
    assert not list(tmp_path.rglob("state.json"))
