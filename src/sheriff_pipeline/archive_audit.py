"""Inventory database-tracked archives on the worker volume without downloading files."""

from hashlib import file_digest
from pathlib import Path

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.engine import Connection

from sheriff_pipeline.database import SourceDocument
from sheriff_pipeline.storage import Original, archive_location, restore


class ArchiveAudit(BaseModel):
    """Size requirement and document IDs requiring restoration from a trusted backup."""

    registered: int = 0
    expected_bytes: int = 0
    verified: int = 0
    restored: int = 0
    missing_ids: list[int] = Field(default_factory=list)
    corrupt_ids: list[int] = Field(default_factory=list)


def intact(path: Path, size: int, digest: str) -> bool:
    """Validate an original using bounded reads."""
    if path.stat().st_size != size:
        return False
    with path.open("rb") as source:
        return file_digest(source, "sha256").hexdigest() == digest


def audit_archives(
    c: Connection, root: Path, imports: Path | None = None
) -> ArchiveAudit:
    """Compare immutable original lengths and SHA-256 digests in bounded memory."""
    report = ArchiveAudit()
    stmt = select(
        SourceDocument.id,
        SourceDocument.storage_path,
        SourceDocument.file_size_bytes,
        SourceDocument.content_hash,
    ).order_by(SourceDocument.id)
    for doc_id, key, size, digest in c.execute(stmt.execution_options(yield_per=100)):
        report.registered += 1
        report.expected_bytes += size
        try:
            path = archive_location(root, Path(key))
            if path.is_file() and intact(path, size, digest):
                report.verified += 1
                continue
            if imports is not None:
                source = archive_location(imports, Path(key))
                if source.is_file() and intact(source, size, digest):
                    restore(root, Original(source, digest, size), Path(key))
                    report.restored += 1
                    report.verified += 1
                    continue
            if not path.exists():
                report.missing_ids.append(doc_id)
                continue
        except (OSError, ValueError):
            pass
        report.corrupt_ids.append(doc_id)
    return report
