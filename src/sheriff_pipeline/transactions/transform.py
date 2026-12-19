"""Bounded, lossless transaction observation parsing and immutable input selection."""

import csv
import json
import shutil
import tempfile
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

from pydantic import BaseModel

from sheriff_pipeline.assessments.csv_layout import file_hash, inspect_layout
from sheriff_pipeline.assessments.source import Archive
from sheriff_pipeline.transactions.fields import REQUIRED
from sheriff_pipeline.transactions.services import business_fingerprint
from sheriff_pipeline.transactions.source import COMBINED

SAFE_FIELDS = set(
    "_id PARID FULL_ADDRESS PROPERTYHOUSENUM PROPERTYFRACTION PROPERTYADDRESSDIR PROPERTYADDRESSSTREET PROPERTYADDRESSSUF PROPERTYADDRESSUNITDESC PROPERTYUNITNO PROPERTYCITY PROPERTYSTATE PROPERTYZIP SCHOOLCODE SCHOOLDESC MUNICODE MUNIDESC RECORDDATE SALEDATE PRICE DEEDBOOK DEEDPAGE SALECODE SALEDESC INSTRTYP INSTRTYPDESC".split()
)


class Validation(BaseModel):
    """Download-time count evidence, more specific than CKAN catalog estimates."""

    datastore_rows: int


@dataclass(frozen=True)
class SourceInput:
    """Verified source bytes and precedence evidence."""

    path: Path
    digest: str
    resource: str
    url: str
    observed: datetime
    modified: datetime | None
    priority: int
    expected: int | None


def select_input(
    path: Path, root: Path, expected: int | None, *, dry_run: bool
) -> SourceInput:
    """Verify archived originals; local publication requires independent completeness."""
    path = path.resolve(strict=True)
    digest = file_hash(path)
    metadata = path.parent / "metadata.json"
    if metadata.exists():
        archive = Archive.model_validate_json(metadata.read_bytes())
        if digest != archive.sha256 or path.stat().st_size != archive.bytes:
            raise ValueError("Transaction archive hash or size mismatch.")
        if archive.resource.size is not None and archive.resource.size != archive.bytes:
            raise ValueError("Transaction archive differs from publisher byte size.")
        validation = path.parent / "validation.json"
        count = (
            Validation.model_validate_json(validation.read_bytes()).datastore_rows
            if validation.exists()
            else archive.resource.record_count
        )
        if expected is not None and count is not None and expected != count:
            raise ValueError("Expected records disagree with archived validation.")
        if (
            not dry_run
            and expected is None
            and count is None
            and archive.resource.size is None
        ):
            raise ValueError(
                "Publication requires an archived record count, publisher byte size, or independent --expected-records count."
            )
        return SourceInput(
            path,
            digest,
            archive.resource.id,
            archive.resource.url,
            archive.retrieved_at,
            archive.resource.last_modified,
            2 if archive.resource.id == COMBINED else 1,
            expected or count,
        )
    if not dry_run and (expected is None or expected < 1):
        raise ValueError(
            "Local publication requires --expected-records from an independent complete-source count."
        )
    origin = path.as_uri()
    if not dry_run:
        destination = root / "raw/transactions/local" / digest / path.name
        destination.parent.mkdir(parents=True, exist_ok=True)
        if not destination.exists():
            with tempfile.NamedTemporaryFile(
                dir=destination.parent, delete=False
            ) as stream:
                temporary = Path(stream.name)
            try:
                shutil.copyfile(path, temporary)
                if file_hash(temporary) != digest:
                    raise ValueError("Local source changed during archival.")
                temporary.replace(destination)
            finally:
                temporary.unlink(missing_ok=True)
        if file_hash(destination) != digest:
            raise ValueError("Local transaction archive changed during copying.")
        path = destination
    return SourceInput(
        path, digest, "local", origin, datetime.now(UTC), None, 0, expected
    )


def parsed_date(value: str | None, field: str, findings: list[str]) -> date | None:
    """Preserve malformed date evidence without guessing formats."""
    if not value or not value.strip():
        return None
    try:
        result = date.fromisoformat(value.strip())
        if result.isoformat() != value.strip():
            raise ValueError
        return result
    except ValueError:
        findings.append(f"invalid {field}")
        return None


def parsed_price(value: str | None, findings: list[str]) -> Decimal | None:
    """Reject nonfinite, overflowing or sub-cent prices instead of rounding."""
    if not value or not value.strip():
        return None
    try:
        price = Decimal(value.strip())
        if (
            not price.is_finite()
            or abs(price) >= Decimal("10000000000000000")
            or price != price.quantize(Decimal("0.01"))
        ):
            raise InvalidOperation
        return price.quantize(Decimal("0.01"))
    except InvalidOperation:
        findings.append("invalid PRICE")
        return None


def observations(path: Path, compression: str) -> Iterator[tuple[object, ...]]:
    """Yield typed observations with raw values and stable signatures, never owner names."""
    layout = inspect_layout(path, compression)
    if REQUIRED - set(layout.columns) or set(layout.columns) - SAFE_FIELDS:
        raise ValueError(
            "Transaction header has missing required or unsupported fields; review the data dictionary."
        )
    with path.open(encoding=layout.encoding, newline="") as source:
        reader = csv.reader(source, delimiter=layout.delimiter)
        next(reader)
        for ordinal, values in enumerate(reader, 1):
            if len(values) != len(layout.columns):
                raise ValueError(f"Wrong field count at transaction row {ordinal}.")
            raw: dict[str, str | None] = dict(zip(layout.columns, values, strict=True))
            fields = {k: v.strip() if v else None for k, v in raw.items()}
            findings: list[str] = []
            sold = parsed_date(fields.get("SALEDATE"), "SALEDATE", findings)
            recorded = parsed_date(fields.get("RECORDDATE"), "RECORDDATE", findings)
            amount = parsed_price(fields.get("PRICE"), findings)
            book, page = fields.get("DEEDBOOK"), fields.get("DEEDPAGE")
            valid_ref = bool(book and page and book.strip("0") and page.strip("0"))
            parid = fields.get("PARID") or ""
            signature = {
                "jurisdiction": "Allegheny",
                "book": book,
                "page": page,
                "sold": str(sold),
                "recorded": str(recorded),
                "price": str(amount),
                "instrument": fields.get("INSTRTYP"),
            }
            if (
                not valid_ref
                or sold is None
                or recorded is None
                or amount is None
                or not fields.get("INSTRTYP")
            ):
                signature["uncertain_parcel"] = parid
                signature["unparsed_sale"] = (
                    fields.get("SALEDATE") if sold is None else None
                )
                signature["unparsed_recording"] = (
                    fields.get("RECORDDATE") if recorded is None else None
                )
                signature["unparsed_price"] = (
                    fields.get("PRICE") if amount is None else None
                )
            yield (
                ordinal,
                business_fingerprint(raw),
                business_fingerprint(signature),
                parid,
                sold,
                recorded,
                amount,
                book,
                page,
                fields.get("INSTRTYP"),
                fields.get("INSTRTYPDESC"),
                fields.get("SALECODE"),
                fields.get("SALEDESC"),
                json.dumps(raw),
                json.dumps(findings),
                valid_ref,
            )
