"""Validate network downloads and preserve versioned original documents."""

import hashlib
import os
import re
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date
from pathlib import Path, PureWindowsPath
from typing import Protocol

import httpx

from sheriff_pipeline.discovery import official_url
from sheriff_pipeline.domain import DocumentType

MAX_PDF_BYTES = 64 * 1024 * 1024


def download_pdf(client: httpx.Client, url: str, origin: str) -> bytes:
    """Fetch bounded content from an official HTTPS URL."""
    data, _ = fetch_pdf(client, url, origin, {})
    if data is None:
        raise ValueError("Unexpected response without PDF bytes")
    return data


def fetch_pdf(
    client: httpx.Client, url: str, origin: str, headers: dict[str, str]
) -> tuple[bytes | None, dict[str, str]]:
    """Stream a size-limited PDF or accept a conditional cache hit."""
    for _ in range(6):
        if not official_url(url, origin):
            raise ValueError(f"Unexpected PDF origin: {url}")
        with client.stream(
            "GET", url, follow_redirects=False, headers=headers
        ) as response:
            if response.status_code == 304 and headers:
                return None, headers
            if response.next_request is not None:
                url = str(response.next_request.url)
                continue
            response.raise_for_status()
            content = bytearray()
            for chunk in response.iter_bytes():
                content.extend(chunk)
                if len(content) > MAX_PDF_BYTES:
                    raise ValueError(
                        "Source document exceeds the 64 MiB download limit"
                    )
            validators = {}
            for field, condition in (
                ("etag", "If-None-Match"),
                ("last-modified", "If-Modified-Since"),
            ):
                if value := response.headers.get(field):
                    validators[condition] = value
            return bytes(content), validators
    raise ValueError("PDF exceeded the redirect limit")


def content_hash(data: bytes) -> str:
    """Return the hex SHA-256 used for version identity."""
    return hashlib.sha256(data).hexdigest()


@contextmanager
def stage_original(root: Path, data: bytes) -> Iterator[Path]:
    """Persist a download before opening it, then clean up its staging copy."""
    if len(data) > MAX_PDF_BYTES:
        raise ValueError("Source document exceeds the 64 MiB limit")
    directory = root / "raw" / "sheriff-sales" / "_incoming"
    directory.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=directory) as staging:
        path = Path(staging) / "original.pdf"
        with path.open("wb") as output:
            output.write(data)
            output.flush()
            os.fsync(output.fileno())
        yield path


def archive_key(digest: str, kind: DocumentType, sale_date: date | None) -> Path:
    """Build the portable database key for a parsed auction partition."""
    partition = f"{sale_date:%Y/%m}" if sale_date else "_undated"
    if not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise ValueError("Invalid SHA-256 archive key")
    return Path("raw", "sheriff-sales", partition, kind.value, f"{digest}.pdf")


class PdfArchive(Protocol):
    """Read verified originals and durably publish bytes before database registration."""

    def read(self, key: Path, digest: str, size: int) -> bytes: ...
    def put(self, key: Path, data: bytes, digest: str) -> None: ...


def verify_bytes(data: bytes, digest: str, size: int) -> bytes:
    """Reject oversized or mismatched originals before accepting a reference."""
    if len(data) > MAX_PDF_BYTES or len(data) != size or content_hash(data) != digest:
        raise ValueError("Stored PDF size or SHA-256 mismatch")
    return data


def archive_location(root: Path, relative: Path) -> Path:
    """Resolve a portable archive key without trusting absolute or escaping DB paths."""
    if PureWindowsPath(relative).drive or PureWindowsPath(relative).root:
        raise ValueError("Archive key must be relative to the data directory")
    target = (root / str(relative).replace(chr(92), "/")).resolve()
    if not target.is_relative_to(root.resolve()) or target == root.resolve():
        raise ValueError("Archive key escapes the data directory")
    return target


@dataclass(frozen=True)
class LocalArchive:
    """PVC archive with atomic replacement for repair of damaged local originals."""

    root: Path

    def read(self, key: Path, digest: str, size: int) -> bytes:
        """Verify both the recorded size and the complete file digest."""
        with archive_location(self.root, key).open("rb") as source:
            if size > MAX_PDF_BYTES or os.fstat(source.fileno()).st_size != size:
                raise ValueError("Stored PDF size or SHA-256 mismatch")
            return verify_bytes(source.read(size + 1), digest, size)

    def put(self, key: Path, data: bytes, digest: str) -> None:
        """Publish verified bytes atomically, retaining the local repair behavior."""
        verify_bytes(data, digest, len(data))
        target = archive_location(self.root, key)
        try:
            self.read(key, digest, len(data))
            return
        except (FileNotFoundError, ValueError):
            pass
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=target.parent) as temporary:
            staged = Path(temporary) / "original.pdf"
            with staged.open("wb") as output:
                output.write(data)
                output.flush()
                os.fsync(output.fileno())
            staged.replace(target)
