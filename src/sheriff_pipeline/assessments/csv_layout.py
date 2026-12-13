"""Production-safe archive layout and streaming file helpers."""

import csv
import gzip
import hashlib
import io
import shutil
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from zipfile import ZipFile

from sheriff_pipeline.assessments.source import AssessmentError

REQUIRED = {"PARID"}


@dataclass(frozen=True)
class Layout:
    """Observed text layout and untouched source column order."""

    columns: list[str]
    encoding: str
    delimiter: str
    quote: str
    compression: str
    size_bytes: int


def file_hash(path: Path) -> str:
    """Hash source bytes with bounded memory."""
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


@contextmanager
def csv_payload(path: Path, temporary: Path) -> Iterator[tuple[Path, str]]:
    """Unpack one CSV payload locally and preserve the original archive."""
    if path.suffix.lower() == ".gz":
        extracted = temporary / "assessment.csv"
        with gzip.open(path, "rb") as source, extracted.open("wb") as target:
            shutil.copyfileobj(source, target, 1024 * 1024)
        yield extracted, "gzip"
    elif path.suffix.lower() == ".zip":
        with ZipFile(path) as archive:
            members = [
                item
                for item in archive.infolist()
                if not item.is_dir() and Path(item.filename).suffix.lower() == ".csv"
            ]
            if len(members) != 1:
                raise AssessmentError(
                    "The ZIP contains multiple or no CSV versions. Select one historical CSV explicitly."
                )
            extracted = temporary / "assessment.csv"
            with archive.open(members[0]) as source, extracted.open("wb") as target:
                shutil.copyfileobj(source, target, 1024 * 1024)
        yield extracted, "zip"
    else:
        yield path, "none"


def inspect_layout(path: Path, compression: str) -> Layout:
    """Read the original header, reporting duplicate headers before DuckDB renames them."""
    with path.open("rb") as source:
        sample = source.read(256 * 1024)
    encoding = "utf-8-sig" if sample.startswith(b"\xef\xbb\xbf") else "utf-8"
    if sample.startswith((b"\xff\xfe", b"\xfe\xff")):
        encoding = "utf-16"
    try:
        text = sample.decode(encoding, "strict")
    except UnicodeDecodeError as exc:
        if exc.end == len(sample) and encoding.startswith("utf-8"):
            text = sample[: exc.start].decode(encoding, "strict")
        else:
            raise AssessmentError(
                "The CSV is not UTF-8 or BOM-marked UTF-16. Transcode a derived copy explicitly."
            ) from exc
    if not text or text.lstrip().startswith("<"):
        raise AssessmentError("The selected file is not a CSV export.")
    first_line = text.splitlines()[0]
    delimiter = max((",", ";", "\t", "|"), key=first_line.count)
    header = next(csv.reader(io.StringIO(first_line), delimiter=delimiter, strict=True))
    if any(not item.strip() for item in header) or len(
        {item.casefold() for item in header}
    ) != len(header):
        raise AssessmentError("The export contains empty or duplicate column headers.")
    if set(header) & {"_source_row"}:
        raise AssessmentError("The export contains an internally reserved field.")
    if missing := REQUIRED - set(header):
        raise AssessmentError(
            f"Required CSV fields missing: {', '.join(sorted(missing))}."
        )
    return Layout(header, encoding, delimiter, '"', compression, path.stat().st_size)
