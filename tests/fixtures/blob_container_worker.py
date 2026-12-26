"""Container acceptance fixture. PostgreSQL backs a simulated external blob service."""

import base64
import os
import sys
from pathlib import Path

import httpx
from sqlalchemy import create_engine, text

from sheriff_pipeline.blob_archive import AccessTokenFile, BlobArchive
from sheriff_pipeline.discovery import SALE_PAGE, BrowserMode
from sheriff_pipeline.pipeline import Config
from sheriff_pipeline.settings import Settings
from sheriff_pipeline.storage import content_hash
from sheriff_pipeline.sync import synchronize


def main() -> int:
    """Run the installed production synchronizer with deterministic external services."""
    settings = Settings()
    payload = base64.b64decode(sys.stdin.buffer.read())
    token = Path("/tmp/fake-token")
    token.write_text("offline-fixture")
    backend = create_engine(settings.database_url())
    table = (
        backend.dialect.identifier_preparer.quote_identifier(settings.database_schema())
        + ".fixture_objects"
    )

    def blob(request: httpx.Request) -> httpx.Response:
        key = request.url.path
        with backend.begin() as c:
            if request.method == "PUT":
                assert request.headers["if-none-match"] == "*"
                if key.endswith(".json") and os.getenv("FAIL_REPORT") == "1":
                    return httpx.Response(503)
                inserted = c.execute(
                    text(
                        f"INSERT INTO {table} VALUES (:key,:body) ON CONFLICT DO NOTHING"
                    ),
                    {"key": key, "body": request.content},
                ).rowcount
                return httpx.Response(
                    201 if inserted else 412,
                    headers={"x-ms-error-code": "ConditionNotMet"},
                )
            stored = c.scalar(
                text(f"SELECT body FROM {table} WHERE key=:key"), {"key": key}
            )
            if stored is None:
                return httpx.Response(404, headers={"x-ms-error-code": "BlobNotFound"})
            body = bytes(stored)
            return httpx.Response(
                200,
                headers={"etag": content_hash(body)},
                content=body if request.method == "GET" else b"",
            )

    def county(request: httpx.Request) -> httpx.Response:
        if str(request.url) == SALE_PAGE:
            return httpx.Response(
                200,
                text='<h3>Results &amp; Sale Information</h3><h4>Sale Listings</h4><a href="/current.pdf">PDF</a>',
            )
        if request.headers.get("If-None-Match") == "fixture":
            return httpx.Response(304)
        return httpx.Response(200, content=payload, headers={"etag": "fixture"})

    archive = BlobArchive(
        "fixturetest", "ingestion", AccessTokenFile(token), httpx.MockTransport(blob)
    )
    if retry := os.getenv("RETRY_REPORT"):
        from uuid import UUID

        from sheriff_pipeline.postgres import create_database_engine
        from sheriff_pipeline.sync import deliver_report

        engine = create_database_engine(
            settings.database_url(), settings.database_schema()
        )
        deliver_report(engine, archive, UUID(retry))
        engine.dispose()
        return 0
    assert not list(Path("/data").iterdir())
    config = Config(
        Path("/data"), browser=BrowserMode.NEVER, ocr=False, originals=archive
    )
    with httpx.Client(transport=httpx.MockTransport(county)) as client:
        return synchronize(
            settings,
            config,
            dry_run=False,
            auction_day=False,
            client=client,
            public=os.environ["FIXTURE_PUBLIC"],
        )


if __name__ == "__main__":
    sys.exit(main())
