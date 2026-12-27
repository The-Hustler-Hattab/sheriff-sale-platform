"""End-to-end worker regression tests with isolated PostgreSQL and official-format PDFs."""

import base64
import os
import subprocess
import sys
from collections.abc import Callable, Iterator
from datetime import date
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.engine import Connection, Engine
from test_assessment_ingestion import A, export
from test_pipeline import _county_rows, _pdf

from sheriff_pipeline import sync
from sheriff_pipeline.archive_audit import audit_archives
from sheriff_pipeline.assessments.ingestion import ingest
from sheriff_pipeline.database import Database
from sheriff_pipeline.discovery import SALE_PAGE, BrowserMode
from sheriff_pipeline.pipeline import Config
from sheriff_pipeline.postgres import (
    application_relation,
    configured_schema,
    exclusive_run,
)
from sheriff_pipeline.settings import Settings
from sheriff_pipeline.sync import SyncReport, synchronize
from sheriff_pipeline.sync_publication import SyncError, auction_today, publish


@pytest.fixture
def worker(
    postgres_database: Database, schema_engines: Callable[[], Engine], tmp_path: Path
) -> Iterator[tuple[Settings, str]]:
    """Install the real projections and restrictive worker grants as a disposable DBA."""
    engine = postgres_database.engine
    source = configured_schema(engine)
    public = configured_schema(schema_engines())
    role = "sync_test_" + uuid4().hex
    with engine.begin() as c:
        c.exec_driver_sql(f"CREATE ROLE {role}")
        for script in sorted(
            Path("deploy/public-platform").glob("[0-9][0-9][0-9]-*.sql")
        ):
            sql = (
                script.read_text()
                .replace("sheriff_sale_platform", f'"{source}"')
                .replace("sheriff_sale_public", f'"{public}"')
            )
            c.exec_driver_sql(sql, execution_options={"no_parameters": True})
        sql = (
            Path("deploy/ingestion/worker-grants.sql")
            .read_text()
            .replace("sheriff_sale_platform", f'"{source}"')
            .replace(f"""'"{source}"'""", f"'{source}'")
            .replace("sheriff_sale_public", f'"{public}"')
            .replace("sheriff_sync;", role + ";")
            .replace("TO sheriff_sync'", f"TO {role}'")
            .replace("to_regrole('sheriff_sync')", f"to_regrole('{role}')")
            .replace(
                "DATABASE llc",
                "DATABASE "
                + engine.dialect.identifier_preparer.quote_identifier(
                    engine.url.database or "postgres"
                ),
            )
        )
        c.exec_driver_sql(sql, execution_options={"no_parameters": True})
    try:
        with engine.connect() as c:
            ingest(
                c, export(tmp_path, 1, [(A, "3")], street="MICHIGAN RD"), dry_run=False
            )
        settings = Settings.model_validate(
            {
                "POSTGRES_SCHEMA": source,
                "POSTGRES_URL": engine.url.update_query_dict(
                    {"options": f"-c role={role}"}
                ).render_as_string(hide_password=False),
            }
        )
        yield settings, public
    finally:
        with engine.begin() as c:
            c.exec_driver_sql(f"DROP OWNED BY {role}")
            c.exec_driver_sql(f"DROP ROLE {role}")


@pytest.mark.postgres
def test_sync_lifecycle(
    worker: tuple[Settings, str],
    postgres_database: Database,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Exercise dry run, lock, calendar, revisions, rollback, offline preservation and retry."""
    settings, public = worker
    config = Config(tmp_path, browser=BrowserMode.NEVER, ocr=False)
    payload = _pdf([_county_rows()])
    original = payload
    version = "first"
    extra: dict[str, tuple[str, bytes]] = {}
    online = True
    calls: list[str] = []

    def respond(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        if not online:
            return httpx.Response(503)
        if str(request.url) == SALE_PAGE:
            return httpx.Response(
                200,
                text='<h3>Results &amp; Sale Information</h3><h4>Sale Listings</h4><a href="/current.pdf">PDF</a>'
                + "".join(
                    f'<h4>{kind}</h4><a href="{path}">PDF</a>'
                    for path, (kind, _) in extra.items()
                ),
            )
        if request.url.path in extra:
            if request.headers.get("If-None-Match") == request.url.path:
                return httpx.Response(304)
            return httpx.Response(
                200,
                content=extra[request.url.path][1],
                headers={"etag": request.url.path},
            )
        if request.headers.get("If-None-Match") == version:
            return httpx.Response(304)
        return httpx.Response(200, content=payload, headers={"etag": version})

    def run(*, preview: bool = False, auction: bool = False) -> SyncReport:
        with httpx.Client(transport=httpx.MockTransport(respond)) as client:
            code = synchronize(
                settings,
                config,
                dry_run=preview,
                auction_day=auction,
                client=client,
                public=public,
            )
        report = SyncReport.model_validate_json(
            capsys.readouterr().out.strip().splitlines()[-1]
        )
        assert code == int(report.status == "failed")
        return report

    def published() -> str:
        with postgres_database.engine.connect() as c:
            return str(
                c.scalar(text(f'SELECT status FROM "{public}".rolling_market_listings'))
            )

    assert run(auction=True).status == "skipped_non_auction_day"
    with postgres_database.engine.connect() as c, exclusive_run(c):
        assert run().status == "skipped_lock_held"
    assert not calls
    assert run(preview=True).status == "preview"
    assert not postgres_database.current_documents()
    first = run()
    assert first.status == "success", first
    assert first.listings_inserted == 1 and first.listings_updated == 0
    assert len(first.refreshed_views) == 6 and first.parcel_matches == 1
    assert published() == "ACTIVE"
    with postgres_database.engine.connect() as c:
        assert auction_today(c, public, date(2027, 1, 4))
    same = run()
    assert (
        same.unchanged_documents == 1
        and not same.documents_downloaded
        and not same.refreshed_views
    )
    archived = tmp_path / postgres_database.current_documents()[0].storage_path
    archived.unlink()
    assert run().documents_downloaded == 1 and archived.read_bytes() == original
    extra["/postponed.pdf"] = (
        "Postponements",
        _pdf([_county_rows("Postponed to 2/1/2027")]),
    )
    postponement = run()
    assert postponement.status_changes == 1 and postponement.listings_updated == 1
    assert published() == "POSTPONED"
    with postgres_database.engine.connect() as c:
        assert auction_today(c, public, date(2027, 2, 1))
    staging = tmp_path / "transfer"
    key = str(archived.relative_to(tmp_path))
    copy = staging / key
    copy.parent.mkdir(parents=True)
    copy.write_bytes(original)
    archived.write_bytes(b"corrupt")
    with postgres_database.engine.connect() as c:
        assert len(audit_archives(c, tmp_path).corrupt_ids) == 1
        assert audit_archives(c, tmp_path, staging).restored == 1
    payload = _pdf([_county_rows("Canceled")])
    version = "revised"
    real_publish = publish

    def fail(c: Connection, public: str, views: list[str]) -> None:
        real_publish(c, public, views)
        raise SyncError("Simulated failure before publication commit")

    with monkeypatch.context() as m:
        m.setattr(sync, "publish", fail)
        failed = run()
        assert failed.status == "failed" and failed.revised_documents == 1
    assert published() == "POSTPONED"
    retry = run()
    assert (
        retry.status == "success"
        and retry.documents_downloaded == 0
        and retry.status_changes == 1
    )
    assert published() == "CANCELED"
    payload, version = original, "reverted"
    assert run().unchanged_documents == 2
    assert published() == "CANCELED"
    extra["/results.pdf"] = ("Sale Results", _pdf([_county_rows("Completed")]))
    result = run()
    assert result.status == "success" and result.new_auction_results == 1
    assert published() == "COMPLETED"
    payload, version = b"not PDF", "malformed"
    assert run().status == "failed"
    online = False
    assert run().status == "failed"
    assert published() == "COMPLETED"
    with postgres_database.engine.begin() as c:
        sql = (
            Path("deploy/ingestion/rollback-publication.sql")
            .read_text()
            .replace("sheriff_sale_public", f'"{public}"')
        )
        c.exec_driver_sql(sql, execution_options={"no_parameters": True})
    assert published() == "COMPLETED"
    assert run().stage == "preflight"


def test_sync_database_failure_redacted(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Connection failures persist a report without leaking the connection string."""
    settings = Settings.model_validate(
        {
            "POSTGRES_SCHEMA": "sheriff_sale_platform",
            "POSTGRES_URL": SecretStr(
                "postgresql+psycopg2://worker:private-sentinel@127.0.0.1:1/unavailable"
            ),
        }
    )
    assert synchronize(settings, Config(tmp_path), dry_run=True, auction_day=False) == 1
    output = capsys.readouterr().out
    assert "private-sentinel" not in output and "psycopg2://" not in output
    assert (
        SyncReport.model_validate_json(output.strip().splitlines()[-1]).status
        == "failed"
    )


@pytest.mark.postgres
def test_independent_worker_containers(
    worker: tuple[Settings, str], postgres_database: Database
) -> None:
    """Two clean containers reuse verified remote state and recover a report-only failure."""
    image = os.getenv("TEST_SHERIFF_IMAGE")
    if not image:
        pytest.skip("Set TEST_SHERIFF_IMAGE to the locally built worker image")
    settings, public = worker
    url = settings.database_url()
    assert url.host in {"localhost", "127.0.0.1"}
    linux = sys.platform == "linux"
    host = "127.0.0.1" if linux else "host.docker.internal"
    role = url.query["options"]
    assert isinstance(role, str) and role.startswith("-c role=sync_test_")
    with postgres_database.engine.begin() as c:
        table = application_relation(c, "fixture_objects")
        c.exec_driver_sql(
            f"CREATE TABLE {table}(key text primary key,body bytea not null)"
        )
        c.exec_driver_sql(
            f"GRANT SELECT,INSERT ON {table} TO "
            + c.dialect.identifier_preparer.quote_identifier(
                role.removeprefix("-c role=")
            )
        )
    env = {
        **os.environ,
        "POSTGRES_URL": url.set(host=host).render_as_string(hide_password=False),
        "POSTGRES_SCHEMA": settings.database_schema(),
        "FIXTURE_PUBLIC": public,
    }
    script = Path("tests/fixtures/blob_container_worker.py").resolve()
    cmd = [
        "docker",
        "run",
        "--rm",
        "-i",
        "--read-only",
        "--tmpfs",
        "/data:uid=10001,gid=10001",
        "--tmpfs",
        "/tmp",
        *(["--network", "host"] if linux else []),
        "-v",
        f"{script}:/fixture.py:ro",
        "-e",
        "POSTGRES_URL",
        "-e",
        "POSTGRES_SCHEMA",
        "-e",
        "FIXTURE_PUBLIC",
        "-e",
        "FAIL_REPORT",
        "-e",
        "RETRY_REPORT",
        "--entrypoint",
        "/app/.venv/bin/python",
        image,
        "/fixture.py",
    ]
    pdf = base64.b64encode(_pdf([_county_rows()]))

    def run(**extra: str) -> subprocess.CompletedProcess[bytes]:
        return subprocess.run(
            cmd,
            input=pdf,
            capture_output=True,
            env={**env, **extra},
            timeout=90,
            check=False,
        )

    first = run(FAIL_REPORT="1")
    assert first.returncode == 1, first.stderr
    changed = SyncReport.model_validate_json(first.stdout.splitlines()[-1])
    assert (
        changed.publication_status == "published"
        and changed.report_upload_status == "failed"
    ), changed
    assert run(RETRY_REPORT=str(changed.execution_id)).returncode == 0
    second = run()
    assert second.returncode == 0, second.stdout + second.stderr
    same = SyncReport.model_validate_json(second.stdout.splitlines()[-1])
    assert same.report_upload_status == "delivered" and same.unchanged_documents == 1
    assert (
        same.objects_downloaded == 0
        and same.documents_downloaded == 0
        and same.azure_requests == 1
    )
    print("changed", changed.model_dump_json(), "unchanged", same.model_dump_json())
