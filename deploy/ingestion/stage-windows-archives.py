"""Pack verified database-tracked Windows PDFs for transfer to a migration pod."""

import argparse
import io
import tarfile
from pathlib import Path

from sqlalchemy import select, text

from sheriff_pipeline.database import SourceDocument
from sheriff_pipeline.postgres import create_database_engine
from sheriff_pipeline.settings import load_settings
from sheriff_pipeline.storage import LocalArchive, archive_key


def main() -> None:
    """Create a new archive containing only verified canonical source files."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument(
        "--supplement-from",
        type=Path,
        help="Verified recovery tree for missing originals",
    )
    args = parser.parse_args()
    settings = load_settings()
    engine = create_database_engine(settings.database_url(), settings.database_schema())
    archive = LocalArchive(args.root)
    supplement = LocalArchive(args.supplement_from) if args.supplement_from else None
    packed: set[str] = set()
    try:
        with engine.connect() as c, tarfile.open(args.output, "x:gz") as out:
            c.execute(text("SET TRANSACTION READ ONLY"))
            for row in c.execute(
                select(
                    SourceDocument.id,
                    SourceDocument.storage_path,
                    SourceDocument.content_hash,
                    SourceDocument.file_size_bytes,
                    SourceDocument.document_type,
                    SourceDocument.sale_date,
                )
            ):
                path = Path(row.storage_path)
                key = path.as_posix()
                if key in packed:
                    continue
                if path != archive_key(
                    row.content_hash, row.document_type, row.sale_date
                ):
                    raise ValueError(f"Review noncanonical key for document {row.id}")
                try:
                    data = archive.read(path, row.content_hash, row.file_size_bytes)
                except FileNotFoundError:
                    if supplement is None:
                        print(f"Missing Windows source for document {row.id}")
                        continue
                    data = supplement.read(path, row.content_hash, row.file_size_bytes)
                entry = tarfile.TarInfo(key)
                entry.size = len(data)
                out.addfile(entry, io.BytesIO(data))
                packed.add(key)
        print(f"Packed {len(packed)} verified keys")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
