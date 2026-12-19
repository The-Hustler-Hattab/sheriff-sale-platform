"""Official CKAN metadata and streaming content-addressed archives."""

import hashlib
import logging
import os
import re
import tempfile
import time
from collections.abc import Callable
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from urllib.parse import unquote, urlsplit

import httpx
from pydantic import BaseModel, Field, ValidationError, field_validator

CATALOG = "https://data.wprdc.org/api/3/action/package_show"
DATASTORE = "https://data.wprdc.org/api/3/action/datastore_search"
DATASET = "https://data.wprdc.org/dataset/property-assessments"
LOG = logging.getLogger(__name__)


class AssessmentError(ValueError):
    """An assessment operation could not safely complete."""


class Kind(StrEnum):
    """Role of an official assessment resource."""

    BULK = "current_bulk"
    API = "current_api"
    HISTORY = "historical"
    GUIDE = "documentation"
    DICTIONARY = "dictionary"
    OTHER = "supplementary"


class Resource(BaseModel):
    """Source metadata with optional fields where CKAN supplies them."""

    id: str
    name: str
    description: str = ""
    url: str
    format: str = ""
    created: datetime | None = None
    last_modified: datetime | None = None
    size: int | None = None
    record_count: int | None = None
    datastore_active: bool = False

    @field_validator("created", "last_modified")
    @classmethod
    def utc_timestamp(cls, value: datetime | None) -> datetime | None:
        """Interpret CKAN's offset-free timestamps as UTC."""
        return value.replace(tzinfo=value.tzinfo or UTC) if value else None

    @property
    def year(self) -> int | None:
        """Extract an explicitly named historical year."""
        match = re.search(r"\b(20\d\d)\b", self.name)
        return int(match[1]) if match else None

    @property
    def kind(self) -> Kind:
        """Classify the published resource label, format and historical marker."""
        name = self.name.casefold()
        if "dictionary" in name:
            return Kind.DICTIONARY
        if "guide" in name:
            return Kind.GUIDE
        if self.year is not None and "assessment" in name:
            return Kind.HISTORY
        if "deprecated" in name:
            return Kind.OTHER
        if self.datastore_active and "api version" in name:
            return Kind.API
        if (
            self.format.upper() in {"CSV", "ZIP", "GZ", "GZIP"}
            and "for downloads" in name
        ):
            return Kind.BULK
        return Kind.OTHER

    def documented(self) -> dict[str, object]:
        """Include derived classifications in the catalog report."""
        return {**self.model_dump(mode="json"), "kind": self.kind, "year": self.year}


class Publisher(BaseModel):
    """Catalog organization."""

    title: str


class Extra(BaseModel):
    """A labeled CKAN package extension."""

    key: str
    value: str


class ETLObservation(BaseModel):
    """Optional resource-level metrics reported by WPRDC."""

    lines_loaded: int | None = None


class Catalog(BaseModel):
    """Official package metadata."""

    id: str
    title: str
    organization: Publisher
    license_id: str | None = None
    license_title: str | None = None
    license_url: str | None = None
    data_steward_name: str | None = None
    data_steward_email: str | None = None
    frequency_data_change: str | None = None
    frequency_publishing: str | None = None
    temporal_coverage: str | None = None
    metadata_modified: datetime | None = None
    extras: list[Extra] = Field(default_factory=list)
    resources: list[Resource]
    retrieved_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    def resource(
        self, resource_id: str | None = None, year: int | None = None
    ) -> Resource:
        """Select an explicit file or the single advertised current bulk export."""
        if resource_id:
            candidates = [item for item in self.resources if item.id == resource_id]
        elif year is not None:
            candidates = [
                item
                for item in self.resources
                if item.kind == Kind.HISTORY and item.year == year
            ]
        else:
            candidates = [item for item in self.resources if item.kind == Kind.BULK]
        if len(candidates) != 1:
            raise AssessmentError(
                "Select a resource ID from assessments discover. The requested file is absent or ambiguous."
            )
        if year is not None and candidates[0].year != year:
            raise AssessmentError("The resource does not advertise the requested year.")
        return candidates[0]

    def report(self) -> dict[str, object]:
        """Generate public catalog metadata for local storage."""
        return {
            **self.model_dump(mode="json", exclude={"resources", "extras"}),
            "source": DATASET,
            "resources": [item.documented() for item in self.resources],
        }


class CatalogResponse(BaseModel):
    """Validate the CKAN action envelope."""

    success: bool
    result: Catalog


class Archive(BaseModel):
    """Integrity and request validators for one installed download."""

    dataset_id: str
    resource: Resource
    license_id: str | None = None
    retrieved_at: datetime
    sha256: str
    bytes: int
    original_filename: str
    stored_filename: str
    etag: str | None = None
    last_modified: str | None = None
    duration_seconds: float


def http_client(timeout: float) -> httpx.Client:
    """Use finite timeouts and preserve the publisher's transmitted bytes."""
    return httpx.Client(
        follow_redirects=True,
        timeout=httpx.Timeout(timeout, connect=min(timeout, 15)),
        headers={
            "User-Agent": "AlleghenySheriffSalePipeline/0.1",
            "Accept-Encoding": "identity",
        },
    )


def discover(client: httpx.Client, package: str = "property-assessments") -> Catalog:
    """Retrieve official resources and optional catalog-reported resource counts."""
    try:
        response = client.get(CATALOG, params={"id": package})
        response.raise_for_status()
        envelope = CatalogResponse.model_validate_json(response.content)
        if not envelope.success:
            raise AssessmentError("WPRDC did not return a successful CKAN response.")
        catalog = envelope.result
        for extra in catalog.extras:
            if extra.key != "etl_by_resource":
                continue
            try:
                from pydantic import TypeAdapter

                observations = TypeAdapter(dict[str, ETLObservation]).validate_json(
                    extra.value
                )
            except ValidationError:
                continue
            for resource in catalog.resources:
                if item := observations.get(resource.id):
                    resource.record_count = item.lines_loaded
        return catalog
    except (httpx.HTTPError, ValidationError) as exc:
        raise AssessmentError(
            "Could not retrieve or validate WPRDC assessment metadata."
        ) from exc


def atomic_text(path: Path, content: str) -> None:
    """Atomically replace a small report or version pointer."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=path.parent, delete=False
    ) as temp:
        temporary = Path(temp.name)
        temp.write(content)
    try:
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def resource_root(root: Path, resource: Resource) -> Path:
    """Organize raw resources by catalog role."""
    branch = root / "raw" / "assessments"
    if resource.kind == Kind.HISTORY:
        return branch / "historical" / str(resource.year)
    if resource.kind in (Kind.GUIDE, Kind.DICTIONARY, Kind.OTHER):
        return branch / "documentation"
    return branch / "current"


def compact_filename(url: str) -> str:
    """Read a safe final URL path component for source provenance."""
    name = Path(unquote(urlsplit(url).path)).name
    return name or "assessment"


def newest(
    root: Path, resource: Resource | None = None, *, archive_folder: Path | None = None
) -> tuple[Path, Archive] | None:
    """Resolve a constrained version pointer to a completed archive."""
    folder = archive_folder or (
        resource_root(root, resource)
        if resource
        else root / "raw" / "assessments" / "current"
    )
    if resource and not re.fullmatch(r"[a-zA-Z0-9_-]+", resource.id):
        raise AssessmentError("The selected CKAN resource identifier is invalid.")
    pointer = folder / (f"{resource.id}.latest" if resource else "latest")
    if not pointer.is_file():
        return None
    digest = pointer.read_text(encoding="utf-8").strip()
    if not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise AssessmentError("The local assessment archive pointer is invalid.")
    version = folder / digest
    metadata = Archive.model_validate_json((version / "metadata.json").read_bytes())
    path = version / metadata.stored_filename
    if (
        path.resolve().parent != version.resolve()
        or not path.is_file()
        or path.stat().st_size != metadata.bytes
        or digest != metadata.sha256
    ):
        raise AssessmentError("The local assessment archive is incomplete.")
    return path, metadata


def _stream(
    response: httpx.Response, target: Path, resource: Resource
) -> tuple[str, int, str]:
    response.raise_for_status()
    if response.status_code != 200:
        raise AssessmentError("The source returned only a partial or empty resource.")
    mime = response.headers.get("content-type", "").split(";")[0].strip().lower()
    if mime not in {
        "text/csv",
        "text/plain",
        "application/csv",
        "application/octet-stream",
        "application/zip",
        "application/x-zip-compressed",
        "application/gzip",
        "application/x-gzip",
        "application/pdf",
        "application/vnd.ms-excel",
    }:
        raise AssessmentError(
            "The assessment server returned an unexpected content type."
        )
    digest = hashlib.sha256()
    size = 0
    with target.open("wb") as output:
        for chunk in response.iter_raw(1024 * 1024):
            if size == 0:
                first = chunk[:512].lstrip(b"\xef\xbb\xbf \t\r\n").lower()
                if first.startswith((b"<", b"{")) or not first:
                    raise AssessmentError(
                        "The assessment server returned markup or an invalid download."
                    )
                if chunk.startswith(b"PK\x03\x04"):
                    suffix = ".zip"
                elif chunk.startswith(b"\x1f\x8b"):
                    suffix = ".gz"
                elif chunk.startswith(b"%PDF-"):
                    suffix = ".pdf"
                elif (
                    b"," in chunk[:65536]
                    or b";" in chunk[:65536]
                    or b"\t" in chunk[:65536]
                ):
                    suffix = ".csv"
                else:
                    raise AssessmentError(
                        "The download signature does not identify CSV, ZIP, gzip, or PDF."
                    )
            digest.update(chunk)
            output.write(chunk)
            size += len(chunk)
        output.flush()
        os.fsync(output.fileno())
    length = response.headers.get("Content-Length")
    if (
        not size
        or (length and int(length) != size)
        or (resource.size and resource.size != size)
    ):
        raise AssessmentError(
            "The downloaded byte count does not match the HTTP or CKAN metadata."
        )
    return digest.hexdigest(), size, suffix


def download(
    client: httpx.Client,
    root: Path,
    catalog: Catalog,
    resource: Resource,
    *,
    retries: int,
    force: bool = False,
    archive_folder: Path | None = None,
    validate_file: Callable[[Path], None] | None = None,
) -> tuple[Path, Archive]:
    """Stream, validate and finalize an official archive, reusing identical bytes."""
    if (
        archive_folder is None and resource.kind in (Kind.API, Kind.OTHER)
    ) or resource.format.upper() not in {
        "CSV",
        "ZIP",
        "GZ",
        "GZIP",
        "PDF",
    }:
        raise AssessmentError("Choose a downloadable CSV, ZIP, gzip, or PDF resource.")
    if (
        urlsplit(resource.url).scheme != "https"
        or urlsplit(resource.url).hostname != "data.wprdc.org"
    ):
        raise AssessmentError(
            "The file must be served by the official WPRDC HTTPS catalog."
        )
    folder = archive_folder or resource_root(root, resource)
    folder.mkdir(parents=True, exist_ok=True)
    previous = newest(root, resource, archive_folder=archive_folder)
    headers: dict[str, str] = {}
    if previous and not force:
        if previous[1].etag:
            headers["If-None-Match"] = previous[1].etag
        if previous[1].last_modified:
            headers["If-Modified-Since"] = previous[1].last_modified
    start = time.monotonic()
    for attempt in range(retries + 1):
        delay = float(2**attempt)
        try:
            with tempfile.TemporaryDirectory(
                prefix=".download-", dir=folder
            ) as working:
                staging = Path(working)
                with client.stream("GET", resource.url, headers=headers) as response:
                    if response.status_code == 304 and previous:
                        return previous
                    if value := response.headers.get("retry-after"):
                        if value.isascii() and value.isdigit():
                            delay = min(120.0, max(delay, float(value)))
                    digest, size, suffix = _stream(
                        response, staging / "incoming", resource
                    )
                    if validate_file:
                        validate_file(staging / "incoming")
                    version = folder / digest
                    archive = Archive(
                        dataset_id=catalog.id,
                        resource=resource,
                        license_id=catalog.license_id,
                        retrieved_at=datetime.now(UTC),
                        sha256=digest,
                        bytes=size,
                        original_filename=compact_filename(str(response.url)),
                        stored_filename=f"transactions{suffix}"
                        if archive_folder
                        else f"assessment{suffix}",
                        etag=response.headers.get("etag"),
                        last_modified=response.headers.get("last-modified"),
                        duration_seconds=round(time.monotonic() - start, 3),
                    )
                if not version.exists():
                    completed = staging / "completed"
                    completed.mkdir()
                    (staging / "incoming").rename(completed / archive.stored_filename)
                    atomic_text(
                        completed / "metadata.json", archive.model_dump_json(indent=2)
                    )
                    try:
                        completed.rename(version)
                    except OSError:
                        if not version.is_dir():
                            raise
                atomic_text(folder / f"{resource.id}.latest", digest)
                if resource.kind == Kind.BULK:
                    atomic_text(folder / "latest", digest)
                final = newest(root, resource, archive_folder=archive_folder)
                if final is None:
                    raise AssessmentError(
                        "The completed archive could not be reopened."
                    )
                return final
        except (httpx.TransportError, httpx.HTTPStatusError, AssessmentError) as exc:
            if isinstance(
                exc, httpx.HTTPStatusError
            ) and exc.response.status_code not in {408, 429, 500, 502, 503, 504}:
                raise AssessmentError(
                    f"WPRDC download failed with HTTP {exc.response.status_code}."
                ) from None
            if attempt >= retries:
                raise AssessmentError(
                    f"Assessment download could not complete ({type(exc).__name__})."
                ) from exc
            LOG.warning(
                "Assessment download retry %d after %s", attempt + 1, type(exc).__name__
            )
            time.sleep(delay)
    raise AssessmentError("Assessment download did not complete.")
