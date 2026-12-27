"""Enrich archived sale rows without rerunning property matching or publication."""

import argparse
import json
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from sheriff_pipeline.database import SaleRow, SourceDocument, _record_findings
from sheriff_pipeline.domain import LegalNotice, ParseResult
from sheriff_pipeline.parsing import PARSER_VERSION, parse_pdf
from sheriff_pipeline.postgres import (
    create_database_engine,
    exclusive_run,
    require_schema,
)
from sheriff_pipeline.settings import load_settings
from sheriff_pipeline.storage import LocalArchive


def coverage(row: SaleRow, notice: LegalNotice | None) -> Counter[str]:
    """Count fields independently of missing or withheld role text."""
    counts = Counter(
        {"sale_type": int(bool(row.sale_type)), "comments": int(bool(row.comments))}
    )
    for key in (
        "law_firm",
        "original_auction_date",
        "plaintiffs",
        "defendants",
        "attorneys",
        "flags",
        "printed_on",
        "review",
        "parser_version",
    ):
        counts[key] = int(bool(notice and getattr(notice, key)))
    counts["public_comments"] = int(bool(notice and notice.comments))
    return counts


def enrich(
    rows: list[SaleRow], parsed: ParseResult | None, apply: bool
) -> Counter[str]:
    """Only write uniquely matched records from a complete, validated PDF."""
    stats: Counter[str] = Counter(examined=len(rows))
    records = parsed.records if parsed and not parsed.has_errors else []
    matches = {(r.sale_date, r.sale_number, r.case_number): r.legal for r in records}
    if len(matches) != len(records) or any(
        (r.sale_date, r.sale_number, r.case_number) not in matches for r in rows
    ):
        matches.clear()
    for row in rows:
        old = LegalNotice.model_validate(row.legal) if row.legal else None
        new = matches.get((row.sale_date, row.sale_number, row.case_number))
        if new is None:
            stats["failed" if parsed else "unavailable"] += 1
        elif new != old:
            stats["enriched"] += 1
            if apply:
                row.legal = new.model_dump(mode="json")
        else:
            stats["unchanged"] += 1
        for phase, notice in (("before", old), ("after", new or old)):
            for key, count in coverage(row, notice).items():
                stats[f"{phase}.{key}"] += count
    return stats


def main() -> None:
    """Preview by default. Commit one verified document per transaction."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--document", type=int)
    parser.add_argument("--month")
    args = parser.parse_args()
    settings = load_settings()
    engine = create_database_engine(settings.database_url(), settings.database_schema())
    originals = settings.pdf_archive(settings.data_dir)
    archive = (
        {
            p.stem: p.relative_to(settings.data_dir)
            for p in (settings.data_dir / "raw" / "sheriff-sales").rglob("*.pdf")
        }
        if isinstance(originals, LocalArchive)
        else {}
    )
    total: Counter[str] = Counter(
        examined=0, failed=0, unavailable=0, enriched=0, unchanged=0
    )
    with engine.connect() as conn, exclusive_run(conn):
        require_schema(conn)
        ids = list(conn.scalars(select(SourceDocument.id).order_by(SourceDocument.id)))
        conn.commit()
        for identity in ids:
            if args.document is not None and identity != args.document:
                continue
            with Session(conn) as session, session.begin():
                doc = session.get(SourceDocument, identity)
                if not doc or (args.month and str(doc.sale_date)[:7] != args.month):
                    continue
                rows = list(
                    session.scalars(
                        select(SaleRow).where(SaleRow.source_document_id == identity)
                    )
                )
                if not rows:
                    continue
                key = Path(doc.storage_path)
                selected: Path | None = key
                if isinstance(originals, LocalArchive):
                    # Older notices may have an absolute path or only a digest match.
                    root = settings.data_dir.resolve()
                    stored = (root / doc.storage_path.replace(chr(92), "/")).resolve()
                    selected = (
                        stored.relative_to(root)
                        if stored.is_relative_to(root)
                        and stored.is_file()
                        and stored.suffix.lower() == ".pdf"
                        else archive.get(doc.content_hash)
                    )
                parsed = None
                if selected is not None:
                    try:
                        data = originals.read(
                            selected, doc.content_hash, doc.file_size_bytes
                        )
                        parsed = parse_pdf(data, doc.document_type, ocr=settings.ocr)
                    except FileNotFoundError:
                        pass
                    except ValueError:
                        parsed = ParseResult()
                stats = enrich(rows, parsed, args.apply)
                if args.apply and parsed and not stats["failed"] and stats["enriched"]:
                    _record_findings(
                        session,
                        doc,
                        parsed,
                        datetime.now(UTC),
                        PARSER_VERSION,
                        resolve_missing=False,
                    )
            total.update(stats)
            print(identity, dict(stats), flush=True)
    n = total["examined"]
    print(
        json.dumps(
            {
                "apply": args.apply,
                "counts": dict(total),
                "percent": {
                    k: round(100 * v / n, 2) for k, v in total.items() if n and "." in k
                },
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
