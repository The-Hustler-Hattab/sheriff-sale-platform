"""Immutable geographic release catalog and hash-verified offline cache."""

import json
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx
from pydantic import BaseModel

from sheriff_pipeline.assessments.csv_layout import file_hash


class Release(BaseModel):
    """Source and redistribution metadata for one archived layer."""

    filename: str
    organization: str
    vintage: str
    url: str
    license: str
    attribution: str
    sha256: str
    crs: str
    retrieved_at: datetime


def releases() -> list[Release]:
    """Load the catalog distributed with the pipeline."""
    from pydantic import TypeAdapter

    return TypeAdapter(list[Release]).validate_json(
        Path(__file__).with_name("geographic_releases.json").read_bytes()
    )


def download(raw: Path) -> None:
    """Reuse verified inputs and reject changed source bytes until a new vintage is reviewed."""
    raw.mkdir(parents=True, exist_ok=True)
    for release in releases():
        path = raw / release.filename
        if path.exists() and file_hash(path) == release.sha256:
            continue
        with TemporaryDirectory(dir=raw) as directory:
            stage = Path(directory) / release.filename
            with (
                httpx.stream(
                    "GET", release.url, timeout=90, follow_redirects=True
                ) as response,
                stage.open("wb") as stream,
            ):
                response.raise_for_status()
                for block in response.iter_bytes():
                    stream.write(block)
            if file_hash(stage) != release.sha256:
                raise ValueError(
                    f"Provider bytes changed for {release.filename}. Review a new release before replacing this archive."
                )
            stage.replace(path)
            path.with_suffix(".metadata.json").write_text(
                json.dumps(
                    {
                        **release.model_dump(mode="json"),
                        "retrieved_at": datetime.now(UTC).isoformat(),
                    }
                ),
                encoding="utf-8",
            )
