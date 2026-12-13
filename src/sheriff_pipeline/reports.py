"""Write durable JSON reports without leaving partial files."""

import tempfile
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from pydantic import BaseModel


def publish_report(root: Path, report: BaseModel, *, prefix: str = "") -> Path:
    """Print the report and atomically store it under the configured data directory."""
    encoded = report.model_dump_json(indent=2)
    reports = root / "reports"
    reports.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S.%fZ")
    path = reports / f"{prefix}{timestamp}-{uuid4().hex[:8]}.json"
    with tempfile.TemporaryDirectory(dir=reports) as directory:
        temporary = Path(directory) / "report.json"
        temporary.write_text(encoded + "\n", encoding="utf-8")
        temporary.replace(path)
    print(encoded)
    return path
