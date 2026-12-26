"""Verify and restore database-tracked sheriff PDF originals."""

from pathlib import Path

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.engine import Connection

from sheriff_pipeline.database import SourceDocument
from sheriff_pipeline.storage import LocalArchive, PdfArchive


class ArchiveAudit(BaseModel):
    """Size requirement and document IDs requiring restoration from a trusted backup."""

    registered: int = 0
    expected_bytes: int = 0
    verified: int = 0
    restored: int = 0
    missing_ids: list[int] = Field(default_factory=list)
    corrupt_ids: list[int] = Field(default_factory=list)


def audit_archives(
    c: Connection,
    root: Path,
    imports: Path | None = None,
    *,
    originals: PdfArchive | None = None,
    source_archive: PdfArchive | None = None,
) -> ArchiveAudit:
    """Compare immutable original lengths and SHA-256 digests in bounded memory."""
    report = ArchiveAudit()
    target = originals or LocalArchive(root)
    source = LocalArchive(imports) if imports is not None else source_archive
    stmt = select(
        SourceDocument.id,
        SourceDocument.storage_path,
        SourceDocument.file_size_bytes,
        SourceDocument.content_hash,
    ).order_by(SourceDocument.id)
    for doc_id, key, size, digest in c.execute(stmt.execution_options(yield_per=100)):
        report.registered += 1
        report.expected_bytes += size
        relative = Path(key)
        try:
            target.read(relative, digest, size)
        except FileNotFoundError:
            issues = report.missing_ids
        except ValueError:
            issues = report.corrupt_ids
        else:
            report.verified += 1
            continue
        if source is not None:
            try:
                data = source.read(relative, digest, size)
                target.put(relative, data, digest)
            except (FileNotFoundError, ValueError):
                pass
            else:
                report.restored += 1
                report.verified += 1
                continue
        issues.append(doc_id)
    return report
