"""Exercise the installed SAS worker with synthetic bytes and an in-memory HTTPS peer."""

import http.client
import io
from pathlib import Path
from unittest.mock import Mock, patch

from sheriff_pipeline.domain import DocumentType
from sheriff_pipeline.settings import Settings
from sheriff_pipeline.storage import archive_key, content_hash


def main() -> None:
    """Require conditional creation, full readback and an immutable duplicate."""
    data = b"%PDF-1.4\nsynthetic offline SAS image smoke\n%%EOF\n"
    digest = content_hash(data)
    key = archive_key(digest, DocumentType.UNKNOWN, None)
    objects: dict[str, bytes] = {}
    methods: list[str] = []
    connection = Mock()

    def request(
        method: str, target: str, *, body: bytes | None, headers: dict[str, str]
    ) -> None:
        path, _, query = target.partition("?")
        assert path == "/ingestion/" + key.as_posix()
        assert "sig=offline-fixture" in query
        assert headers["x-ms-version"] == "2023-11-03"
        methods.append(method)
        response_headers: dict[str, str] = {}
        if method == "PUT":
            assert headers["if-none-match"] == "*" and path not in objects
            assert headers["x-ms-blob-type"] == "BlockBlob" and body == data
            objects[path] = body
            status = 201
        else:
            assert method == "GET"
            status = 200 if path in objects else 404
            if status == 404:
                response_headers["x-ms-error-code"] = "BlobNotFound"
        connection.getresponse.return_value = Mock(
            status=status,
            getheader=response_headers.get,
            read=io.BytesIO(objects.get(path, b"")).read,
        )

    connection.request.side_effect = request
    fake = (
        "BlobEndpoint=https://sheriffsaleingest2026.blob.core.windows.net;"
        "SharedAccessSignature=sv=2023-11-03&sr=c&sp=rc&spr=https&se=2099-01-01T00:00:00Z&sig=offline-fixture"
    )
    with (
        patch.dict(
            "os.environ",
            {
                "AZURE_STORAGE_CONNECTION_STRING": fake,
                "SHERIFF_PDF_ARCHIVE": "azure",
                "SHERIFF_BLOB_AUTH": "sas-connection-string",
            },
            clear=True,
        ),
        patch.object(http.client, "HTTPSConnection", return_value=connection),
    ):
        for _ in range(2):
            Settings().pdf_archive(Path("/unused")).put(key, data, digest)
    assert methods == ["GET", "PUT", "GET", "GET"]
    print("PASS installed SAS worker conditional create, readback and duplicate")


if __name__ == "__main__":
    main()
