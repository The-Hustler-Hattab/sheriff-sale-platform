"""Verified DataStore fallback for an unavailable WPRDC dump."""

import csv
import json
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path

import httpx
from pydantic import BaseModel, Field

from sheriff_pipeline.assessments.csv_layout import file_hash
from sheriff_pipeline.assessments.source import (
    DATASTORE,
    Archive,
    AssessmentError,
    Catalog,
    Resource,
    atomic_text,
    discover,
)


class Column(BaseModel):
    """One CKAN column identifier."""

    id: str


class Page(BaseModel):
    """Frozen DataStore response with ordered IDs and nullable scalar values."""

    total: int = Field(ge=0)
    fields: list[Column]
    records: list[dict[str, str | int | float | bool | None]]


class Response(BaseModel):
    """CKAN success envelope."""

    success: bool
    result: Page


def fetch(
    client: httpx.Client, resource: Resource, offset: int, limit: int
) -> tuple[Page, bytes]:
    """Read an explicitly ordered page with its current total."""
    r = client.get(
        DATASTORE,
        params={
            "resource_id": resource.id,
            "sort": "_id asc",
            "offset": offset,
            "limit": limit,
            "include_total": "true",
        },
    )
    r.raise_for_status()
    body = Response.model_validate_json(r.content)
    if not body.success:
        raise AssessmentError("DataStore reported a failed query.")
    return body.result, r.content


def paginate(
    client: httpx.Client,
    resource: Resource,
    catalog: Catalog,
    folder: Path,
    retries: int,
) -> Path:
    """Require unchanged release metadata, ordered unique IDs and exact row reconciliation."""
    start = time.monotonic()
    with tempfile.TemporaryDirectory(dir=folder) as stage:
        version = Path(stage) / "complete"
        version.mkdir()
        path = version / "transactions.csv"
        first, _ = fetch(client, resource, 0, 0)
        headers = [f.id for f in first.fields]
        total = first.total
        previous = 0
        offset = 0
        hashes: dict[str, str] = {}
        with path.open("w", newline="", encoding="utf-8") as out:
            writer = csv.DictWriter(out, fieldnames=headers)
            writer.writeheader()
            while offset < total:
                for attempt in range(retries + 1):
                    try:
                        page, body = fetch(
                            client, resource, offset, min(5000, total - offset)
                        )
                        break
                    except httpx.HTTPError:
                        if attempt == retries:
                            raise
                        time.sleep(2**attempt)
                if (
                    page.total != total
                    or headers != [f.id for f in page.fields]
                    or not page.records
                ):
                    raise AssessmentError(
                        "DataStore changed or stopped during pagination."
                    )
                original = version / f"page-{offset}.json"
                original.write_bytes(body)
                hashes[original.name] = file_hash(original)
                for row in page.records:
                    key = row.get("_id")
                    if (
                        not isinstance(key, int)
                        or key <= previous
                        or set(row) != set(headers)
                    ):
                        raise AssessmentError(
                            "DataStore returned unstable row order or columns."
                        )
                    previous = key
                    writer.writerow(row)
                offset += len(page.records)
        current = discover(client, "real-estate-sales").resource(resource.id)
        if (
            not total
            or offset != total
            or current.last_modified is None
            or current.last_modified != resource.last_modified
            or fetch(client, resource, 0, 0)[0].total != total
        ):
            raise AssessmentError(
                "Cannot reconcile DataStore count and publication version."
            )
        digest = file_hash(path)
        archive = Archive(
            dataset_id=catalog.id,
            resource=resource,
            license_id=catalog.license_id,
            retrieved_at=datetime.now(UTC),
            sha256=digest,
            bytes=path.stat().st_size,
            original_filename="paginated DataStore responses",
            stored_filename=path.name,
            duration_seconds=time.monotonic() - start,
        )
        atomic_text(version / "metadata.json", archive.model_dump_json(indent=2))
        atomic_text(
            version / "validation.json",
            json.dumps({"headers": headers, "datastore_rows": total, "pages": hashes}),
        )
        dest = folder / digest
        if not dest.exists():
            version.rename(dest)
        atomic_text(folder / f"{resource.id}.latest", digest)
        return dest / path.name
