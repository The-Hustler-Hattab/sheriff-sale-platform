"""Exercise the Blob REST contract without credentials, Azure or live PDFs."""

from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import Mock
from uuid import UUID

import httpx
import pytest
from sqlalchemy import text
from test_pipeline import PDF_URL, _county_rows, _pdf

from sheriff_pipeline.archive_audit import audit_archives
from sheriff_pipeline.blob_archive import BlobArchive, FederatedIdentity
from sheriff_pipeline.database import Database, SourceDocument
from sheriff_pipeline.domain import Candidate, DocumentType
from sheriff_pipeline.pipeline import Config, Pipeline
from sheriff_pipeline.postgres import application_relation
from sheriff_pipeline.settings import ConfigurationError, Settings
from sheriff_pipeline.storage import (
    MAX_PDF_BYTES,
    LocalArchive,
    archive_key,
    content_hash,
)
from sheriff_pipeline.sync import SyncReport, save, sync_document


class StorageService:
    """A conditional create, GET, token exchange and lost-response test server."""

    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}
        self.lose_response: bool = False
        self.read_status: int = 200
        self.gets: int = 0

    def respond(self, request: httpx.Request) -> httpx.Response:
        if request.url.host == "login.microsoftonline.com":
            assert request.method == "POST"
            assert b"client_assertion=test-assertion" in request.content
            return httpx.Response(
                200, json={"access_token": "test-access", "expires_in": 3600}
            )
        assert request.url.host == "sheriffsaleingest2026.blob.core.windows.net"
        assert request.headers["Authorization"] == "Bearer test-access"
        key = request.url.path.removeprefix("/ingestion/")
        if request.method == "PUT":
            assert request.headers["If-None-Match"] == "*"
            assert request.headers["x-ms-blob-type"] == "BlockBlob"
            if key in self.objects:
                return httpx.Response(
                    412, headers={"x-ms-error-code": "ConditionNotMet"}
                )
            self.objects[key] = request.content
            if self.lose_response:
                self.lose_response = False
                raise httpx.ReadTimeout("lost acknowledgment")
            return httpx.Response(201)
        assert request.method == "GET"
        self.gets += 1
        if self.read_status != 200:
            return httpx.Response(self.read_status)
        if key not in self.objects:
            return httpx.Response(404, headers={"x-ms-error-code": "BlobNotFound"})
        return httpx.Response(200, content=self.objects[key])


@pytest.fixture
def remote(tmp_path: Path) -> tuple[BlobArchive, StorageService]:
    """Use a synthetic projected token and an in-process transport."""
    service = StorageService()
    path = tmp_path / "assertion"
    path.write_text("test-assertion")
    archive = BlobArchive(
        "sheriffsaleingest2026",
        "ingestion",
        FederatedIdentity(UUID(int=1), UUID(int=2), path),
        httpx.MockTransport(service.respond),
    )
    return archive, service


def test_archive_configuration(tmp_path: Path) -> None:
    assert isinstance(Settings().pdf_archive(tmp_path), LocalArchive)
    with pytest.raises(ConfigurationError):
        Settings.model_validate(
            {"SHERIFF_PDF_ARCHIVE": "azure", "AZURE_TENANT_ID": ""}
        ).pdf_archive(tmp_path)


def test_immutable_blob(
    remote: tuple[BlobArchive, StorageService], monkeypatch: pytest.MonkeyPatch
) -> None:
    archive, service = remote
    data = b"fixture PDF bytes"
    digest = content_hash(data)
    key = archive_key(digest, DocumentType.RESULTS, None)
    with pytest.raises(FileNotFoundError):
        archive.read(key, digest, len(data))
    service.lose_response = True
    with pytest.raises(OSError, match="transport"):
        archive.put(key, data, digest)
    archive.put(key, data, digest)
    archive.put(key, data, digest)
    assert archive.read(key, digest, len(data)) == data
    assert len(service.objects) == 1
    service.objects[key.as_posix()] = b"x" * len(data)
    with pytest.raises(ValueError, match="SHA-256"):
        archive.put(key, data, digest)
    assert service.objects[key.as_posix()] == b"x" * len(data)
    with pytest.raises(ValueError):
        archive.put(key, b"wrong input", digest)
    for bad_key in [
        key.with_name("different.pdf"),
        Path("../escape"),
        Path("/absolute"),
    ]:
        with pytest.raises(ValueError):
            archive.put(bad_key, data, digest)
    with pytest.raises(ValueError):
        archive.read(key, digest, MAX_PDF_BYTES + 1)
    monkeypatch.setattr("sheriff_pipeline.storage.MAX_PDF_BYTES", len(data) - 1)
    with pytest.raises(ValueError):
        archive.put(key, data, digest)
    service.objects[key.as_posix()] = data + b"too long"
    with pytest.raises(ValueError, match="size"):
        archive.read(key, digest, len(data))
    service.read_status = 403
    with pytest.raises(OSError, match="403"):
        archive.read(key, digest, len(data))


def test_remote_sync_reparse_and_rekey(
    tmp_path: Path,
    remote: tuple[BlobArchive, StorageService],
    postgres_database: Database,
) -> None:
    archive, service = remote
    data = _pdf([_county_rows()])
    digest = content_hash(data)
    candidate = Candidate.model_validate({"url": PDF_URL, "kind": "listings"})
    old = archive_key(digest, DocumentType.LISTINGS, None)
    archive.put(old, data, digest)
    doc = postgres_database.register(
        candidate, digest, len(data), old, datetime.now(UTC)
    )
    requests: list[bool] = []

    def county(req: httpx.Request) -> httpx.Response:
        conditional = "If-None-Match" in req.headers
        requests.append(conditional)
        return (
            httpx.Response(304)
            if conditional
            else httpx.Response(200, content=data, headers={"etag": "v1"})
        )

    with httpx.Client(transport=httpx.MockTransport(county)) as client:
        pipe = Pipeline(
            Config(tmp_path, ocr=False, originals=archive), client, postgres_database
        )

        with postgres_database.engine.begin() as c:
            validators = application_relation(c, "sheriff_http_validators")
            c.execute(
                text(
                    f"INSERT INTO {validators}(source_url,document_id,etag) VALUES (:url,:id,'v1')"
                ),
                {"url": PDF_URL, "id": doc.id},
            )
        preview = SyncReport(dry_run=True)
        assert sync_document(pipe, candidate, preview) == doc.id
        assert preview.records_detected == 1 and not preview.documents_failed
        assert list(service.objects) == [old.as_posix()]
        service.lose_response = True
        with pytest.raises(OSError):
            pipe.process(doc)
        tracked = postgres_database.find(PDF_URL, digest)
        assert tracked and tracked.storage_path == old.as_posix()
        pipe.process(doc)
        current = postgres_database.current_documents()[0]
        assert current.storage_path != old.as_posix()
        assert (
            current.storage_path in service.objects
            and old.as_posix() in service.objects
        )
        assert pipe.read_original(current) == data
        pipe.process(current, force=True)
        assert not pipe.report.documents_failed
        del service.objects[current.storage_path]
        assert sync_document(pipe, candidate, SyncReport(dry_run=False)) == doc.id
        assert requests == [True, False]
        assert service.objects[current.storage_path] == data
        with postgres_database.engine.connect() as connection:
            assert audit_archives(connection, tmp_path, originals=archive).verified == 1
            del service.objects[current.storage_path]
            assert audit_archives(
                connection, tmp_path, originals=archive
            ).missing_ids == [doc.id]
            imports = tmp_path / "imports"
            LocalArchive(imports).put(Path(current.storage_path), data, digest)
            preview_migration = audit_archives(
                connection, tmp_path, imports, originals=archive, dry_run=True
            )
            assert (
                preview_migration.ready_to_upload == 1
                and not preview_migration.restored
            )
            assert current.storage_path not in service.objects
            assert (
                audit_archives(
                    connection, tmp_path, imports, originals=archive
                ).restored
                == 1
            )
            assert (
                audit_archives(
                    connection, tmp_path, imports, originals=archive
                ).restored
                == 0
            )
            rollback_root = tmp_path / "rollback"
            assert (
                audit_archives(
                    connection, rollback_root, source_archive=archive
                ).restored
                == 1
            )
            assert audit_archives(connection, rollback_root).verified == 1
            service.objects[current.storage_path] = b"x" * len(data)
            assert audit_archives(
                connection, tmp_path, imports, originals=archive
            ).corrupt_ids == [doc.id]
        assert not (tmp_path / current.storage_path).exists()


def test_blob_verified_before_database_registration(
    tmp_path: Path,
    remote: tuple[BlobArchive, StorageService],
    postgres_database: Database,
) -> None:
    """Retry an orphaned create and reject a conflict before recording its source."""
    archive, service = remote
    data = _pdf([_county_rows()])
    digest = content_hash(data)
    candidate = Candidate.model_validate({"url": PDF_URL, "kind": "listings"})
    with httpx.Client(transport=httpx.MockTransport(service.respond)) as client:
        pipeline = Pipeline(
            Config(tmp_path, originals=archive), client, postgres_database
        )
        service.lose_response = True
        with pytest.raises(OSError):
            pipeline.accept_download(candidate, data)
        assert postgres_database.find(PDF_URL, digest) is None
        (key,) = service.objects
        service.objects[key] = b"x" * len(data)
        with pytest.raises(ValueError):
            pipeline.accept_download(candidate, data)
        assert postgres_database.find(PDF_URL, digest) is None
        assert service.objects[key] != data
        # Simulate independent remediation; the worker cannot overwrite the conflict.
        service.objects[key] = data
        doc = pipeline.accept_download(candidate, data)
        assert doc.storage_path == key
        assert pipeline.accept_download(candidate, data, incremental=True).id == doc.id
        assert not (tmp_path / doc.storage_path).exists()


def test_missing_assertion_is_not_a_missing_pdf(
    remote: tuple[BlobArchive, StorageService],
) -> None:
    archive, _ = remote
    assert isinstance(archive.auth, FederatedIdentity)
    archive.auth.assertion_file.unlink()
    digest = content_hash(b"x")
    with pytest.raises(OSError, match="assertion unavailable") as failure:
        archive.read(archive_key(digest, DocumentType.RESULTS, None), digest, 1)
    assert not isinstance(failure.value, FileNotFoundError)


@pytest.fixture
def token_archive(tmp_path: Path) -> tuple[BlobArchive, Path]:
    """Configure an explicit test mount independently of Azure or a database."""
    path = tmp_path / "access-token"
    settings = Settings.model_validate(
        {
            "SHERIFF_PDF_ARCHIVE": "azure",
            "SHERIFF_BLOB_AUTH": "access-token-file",
            "SHERIFF_BLOB_ACCESS_TOKEN_FILE": str(path),
        }
    )
    archive = settings.pdf_archive(tmp_path)
    assert isinstance(archive, BlobArchive)
    return archive, path


def test_token_rotation_after_create_and_expiry(
    token_archive: tuple[BlobArchive, Path],
    caplog: pytest.LogCaptureFixture,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A committed PUT survives an expired readback; retry verifies identical bytes."""
    archive, path = token_archive
    first, expired, renewed = (
        "fake-first-token",
        "fake-expired-token",
        "fake-rotated-token",
    )
    path.write_text(first + "\n", encoding="ascii")
    data = b"synthetic PDF"
    digest = content_hash(data)
    key = archive_key(digest, DocumentType.UNKNOWN, None)
    operations: list[str] = []
    stored: list[bytes] = []

    def respond(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "sheriffsaleingest2026.blob.core.windows.net"
        assert not request.url.query
        operations.append(request.method)
        auth = request.headers["Authorization"]
        if request.method == "PUT":
            assert request.headers["If-None-Match"] == "*"
            if stored:
                assert auth == f"Bearer {renewed}"
                return httpx.Response(
                    412, headers={"x-ms-error-code": "ConditionNotMet"}
                )
            assert auth == f"Bearer {first}"
            stored.append(request.content)
            replacement = path.with_suffix(".new")
            replacement.write_text(expired, encoding="ascii")
            replacement.replace(path)
            return httpx.Response(201)
        if auth == f"Bearer {expired}":
            return httpx.Response(401, text=expired)
        assert auth == f"Bearer {renewed}"
        if request.method == "HEAD":
            return httpx.Response(
                200, headers={"etag": '"fixture"', "x-ms-request-id": "test-id"}
            )
        return httpx.Response(200, content=stored[0])

    caplog.set_level("DEBUG")
    archive.transport = httpx.MockTransport(respond)
    with pytest.raises(OSError, match="HTTP 401") as failure:
        archive.put(key, data, digest)
    path.write_text(renewed, encoding="ascii")
    archive.put(key, data, digest)
    assert archive.head(key, digest) == ('"fixture"', "test-id")
    assert stored == [data] and operations == ["PUT", "GET", "PUT", "GET", "HEAD"]
    captured = capsys.readouterr()
    output = (
        caplog.text + captured.out + captured.err + str(failure.value) + repr(archive)
    )
    assert all(secret not in output for secret in (first, expired, renewed))


def test_token_denial_and_report_redaction(
    token_archive: tuple[BlobArchive, Path],
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Authorization errors never become missing files or leak into saved diagnostics."""
    archive, path = token_archive
    sentinel = "fake-do-not-log-this"
    path.write_text(sentinel, encoding="ascii")
    key = archive_key(content_hash(b"x"), DocumentType.UNKNOWN, None)

    def deny(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == f"Bearer {sentinel}"
        return httpx.Response(403, text=sentinel)

    archive.transport = httpx.MockTransport(deny)
    caplog.set_level("DEBUG")
    db = Mock(spec=Database)
    db.current_documents.return_value = [
        SourceDocument(
            id=7, storage_path=key.as_posix(), file_size_bytes=1, content_hash=key.stem
        )
    ]
    db.open_findings.return_value = []
    db.integrity_issues.return_value = []
    with httpx.Client(transport=archive.transport) as client:
        pipeline = Pipeline(Config(tmp_path, originals=archive), client, db)
        pipeline.validate()
    assert pipeline.report.diagnostics == [
        "Document 7: Archive authorization denied (HTTP 403). Check signed container and permissions"
    ]
    report = tmp_path / "report.json"
    save(report, pipeline.report.model_dump_json())
    for op in (
        lambda: archive.put(key, b"x", key.stem),
        lambda: archive.head(key, key.stem),
    ):
        with pytest.raises(OSError, match="HTTP 403") as failure:
            op()
        assert sentinel not in str(failure.value)
    captured = capsys.readouterr()
    assert (
        sentinel not in caplog.text + captured.out + captured.err + report.read_text()
    )


@pytest.mark.parametrize(
    "invalid",
    [
        None,
        b"",
        b"fake-secret\r\nInjected: fake-secret",
        b"Bearer fake-secret",
        b"\xff",
        b"A" * 65537,
    ],
)
def test_token_file_errors_fail_before_http(
    token_archive: tuple[BlobArchive, Path],
    invalid: bytes | None,
) -> None:
    archive, path = token_archive
    if invalid is not None:
        path.write_bytes(invalid)

    def unexpected(request: httpx.Request) -> httpx.Response:
        pytest.fail("Invalid or absent token must fail before network access")

    archive.transport = httpx.MockTransport(unexpected)
    digest = content_hash(b"x")
    with pytest.raises(
        OSError, match="archive access-token file|Archive access-token file"
    ) as failure:
        archive.read(archive_key(digest, DocumentType.UNKNOWN, None), digest, 1)
    assert not isinstance(failure.value, FileNotFoundError)
    assert "fake-secret" not in str(failure.value)


def test_auth_selection_is_explicit(tmp_path: Path) -> None:
    """The supplied-token switch is Azure-only and never falls back to federation."""
    settings = Settings.model_validate(
        {
            "SHERIFF_BLOB_AUTH": "access-token-file",
            "SHERIFF_BLOB_ACCESS_TOKEN_FILE": "relative",
            "AZURE_TENANT_ID": str(UUID(int=1)),
            "AZURE_CLIENT_ID": str(UUID(int=2)),
            "AZURE_FEDERATED_TOKEN_FILE": str(tmp_path / "unused"),
        }
    )
    assert isinstance(settings.pdf_archive(tmp_path), LocalArchive)
    with pytest.raises(ConfigurationError, match="absolute"):
        settings.blob_archive()


def test_token_transport_failure_and_redirect(
    token_archive: tuple[BlobArchive, Path], caplog: pytest.LogCaptureFixture
) -> None:
    """Keep credentials on the configured Storage origin, including on errors."""
    archive, path = token_archive
    sentinel = "fake-transport-only"
    path.write_text(sentinel, encoding="ascii")
    digest = content_hash(b"x")
    key = archive_key(digest, DocumentType.UNKNOWN, None)

    def redirect(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "sheriffsaleingest2026.blob.core.windows.net"
        return httpx.Response(
            307, headers={"location": "https://example.invalid/elsewhere"}
        )

    def fail(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadError(sentinel, request=request)

    caplog.set_level("DEBUG")
    archive.transport = httpx.MockTransport(redirect)
    with pytest.raises(OSError, match="HTTP 307"):
        archive.put(key, b"x", digest)
    archive.transport = httpx.MockTransport(fail)
    with pytest.raises(OSError, match="transport failure") as failure:
        archive.head(key, digest)
    assert sentinel not in str(failure.value) + caplog.text
