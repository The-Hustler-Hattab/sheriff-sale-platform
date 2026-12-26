"""Offline wire-level checks of the SAS worker and its single-request upload contract."""

import http.client
import io
import logging
from unittest.mock import Mock
from urllib.parse import parse_qsl, urlsplit

import httpx
import pytest

from sheriff_pipeline.blob_sas import credential_health
from sheriff_pipeline.domain import DocumentType
from sheriff_pipeline.settings import Settings
from sheriff_pipeline.storage import (
    MAX_PDF_BYTES,
    archive_key,
    content_hash,
    download_pdf,
)

ENDPOINT = "BlobEndpoint=https://sheriffsaleingest2026.blob.core.windows.net;"
QUERY = "sv=2023-11-03&sr=c&sp=rc&spr=https&se=2099-01-01T00%3A00%3A00Z&sig="
ENV = "AZURE_STORAGE_CONNECTION_STRING"


@pytest.mark.parametrize("size", [17, MAX_PDF_BYTES])
def test_sas_wire_contract(
    size: int, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Observe the actual HTTP target, body, headers and order, even at the size limit."""
    monkeypatch.setenv(ENV, ENDPOINT + "SharedAccessSignature=" + QUERY + "fake-first")
    monkeypatch.setenv("SHERIFF_BLOB_AUTH", "sas-connection-string")
    monkeypatch.setenv("SHERIFF_PDF_ARCHIVE", "azure")
    archive = Settings().blob_archive()
    source = "https://sheriffalleghenycounty.com/files/synthetic.pdf"

    def county(request: httpx.Request) -> httpx.Response:
        chunks = (
            b"X" * min(1 << 20, size - offset) for offset in range(0, size, 1 << 20)
        )
        return httpx.Response(
            200, headers={"Transfer-Encoding": "chunked"}, content=chunks
        )

    with httpx.Client(transport=httpx.MockTransport(county)) as client:
        data = download_pdf(client, source, source)
    assert len(data) == size
    digest = content_hash(data)
    key = archive_key(digest, DocumentType.RESULTS, None)
    connection = Mock()
    monkeypatch.setattr(http.client, "HTTPSConnection", Mock(return_value=connection))

    def respond(
        status: int, body: bytes = b"", headers: dict[str, str] | None = None
    ) -> Mock:
        return Mock(
            status=status, read=io.BytesIO(body).read, getheader=(headers or {}).get
        )

    connection.getresponse.side_effect = [
        respond(404, headers={"x-ms-error-code": "BlobNotFound"}),
        respond(201),
        respond(200, data),
        respond(200, data),
        respond(200, b"Y" * size),
        respond(403, b"sig=fake-second"),
        respond(200, headers={"etag": '"0xABC"'}),
    ]
    caplog.set_level(logging.DEBUG)
    archive.put(key, data, digest)
    monkeypatch.setenv(ENV, ENDPOINT + "SharedAccessSignature=" + QUERY + "fake-second")
    fresh = Settings().blob_archive()
    fresh.put(key, data, digest)
    with pytest.raises(ValueError, match="SHA-256"):
        fresh.put(key, data, digest)
    with pytest.raises(OSError, match="HTTP 403") as denied:
        fresh.put(key, data, digest)
    assert fresh.head(key, digest) == ('"0xABC"', None)
    calls = connection.request.call_args_list
    assert [call.args[0] for call in calls] == [
        "GET",
        "PUT",
        "GET",
        "GET",
        "GET",
        "GET",
        "HEAD",
    ]
    for index, call in enumerate(calls):
        target = urlsplit(call.args[1])
        assert target.path == "/ingestion/" + key.as_posix()
        params = dict(parse_qsl(target.query))
        assert params["sig"] == ("fake-first" if index < 3 else "fake-second")
        assert params["api-version"] == "2023-11-03"
        assert not {"comp", "blockid"} & params.keys()
        assert call.kwargs["headers"]["x-ms-version"] == "2023-11-03"
        assert "authorization" not in call.kwargs["headers"]
    put = calls[1].kwargs
    assert put["body"] == data
    assert put["headers"]["if-none-match"] == "*"
    assert put["headers"]["x-ms-blob-type"] == "BlockBlob"
    assert put["headers"]["content-length"] == str(size)
    assert "transfer-encoding" not in put["headers"]
    connection.request.side_effect = OSError("https://fake/?sig=fake-second")
    with pytest.raises(OSError, match="transport failure") as interrupted:
        fresh.read(key, digest, size)
    for marker in ("fake-first", "fake-second", "sig=", "SharedAccessSignature"):
        assert marker not in caplog.text + str(denied.value) + str(
            interrupted.value
        ) + repr(fresh)


@pytest.mark.parametrize(
    "value",
    [
        "",
        "AccountKey=fake",
        QUERY.replace("sp=rc", "sp=rcw"),
        QUERY.replace("sr=c", "sr=b"),
        QUERY.replace("2099", "2001"),
        QUERY + "fake&comp=block&sig=",
    ],
)
def test_sas_invalid_fails_before_connection(
    value: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(
        ENV, ENDPOINT + "SharedAccessSignature=" + value + "private-marker"
    )
    monkeypatch.setenv("SHERIFF_BLOB_AUTH", "sas-connection-string")
    connection = Mock()
    monkeypatch.setattr(http.client, "HTTPSConnection", connection)
    with pytest.raises(OSError, match="invalid") as exc:
        Settings().blob_archive().head(
            archive_key("a" * 64, DocumentType.RESULTS, None), "a" * 64
        )
    connection.assert_not_called()
    assert "private-marker" not in str(exc.value)


@pytest.mark.parametrize(
    ("field", "replacement", "message"),
    [
        ("sheriffsaleingest2026", "anotheraccount", "storage account"),
        ("2099", "2000", "expired"),
        ("&sig=", "&st=2098-01-01T00%3A00%3A00Z&sig=", "not yet valid"),
        ("sp=rc", "sp=rcl", "permissions"),
    ],
)
def test_credential_diagnostics(
    monkeypatch: pytest.MonkeyPatch, field: str, replacement: str, message: str
) -> None:
    """Health checks expose safe, actionable reasons without making an HTTP request."""
    value = ENDPOINT + "SharedAccessSignature=" + QUERY + "sensitive-marker"
    monkeypatch.setenv(ENV, value.replace(field, replacement))
    with pytest.raises(OSError, match=message) as failure:
        credential_health("sheriffsaleingest2026")
    assert "sensitive-marker" not in str(failure.value)
