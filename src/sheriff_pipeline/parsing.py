"""Coordinate-based parsing and quality validation of sheriff sale reports."""

import json
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from subprocess import TimeoutExpired

import pdfplumber
from pdfminer.pdfexceptions import PDFException
from pdfminer.psparser import PSException
from pdfplumber.pdf import PDF
from pydantic import ValidationError

from sheriff_pipeline.discovery import classify_label
from sheriff_pipeline.domain import (
    DocumentMetadata,
    DocumentType,
    Finding,
    FindingCategory,
    LegalNotice,
    ParseResult,
    Property,
    SaleRecord,
    SaleStatus,
    SaleType,
)
from sheriff_pipeline.pdf_pages import (
    Box,
    Row,
    Word,
    blank_countysuite_property_box,
    positioned_words,
    row_text,
    rows_of,
)

PARSER_VERSION = "1.2.0"
SALE_TOKEN = re.compile(r"\d+[A-Z]{3}\d{2}", re.I)
CASE_TOKEN = re.compile(r"[A-Z]{1,5}\s*-\s*\d{2,4}\s*-\s*[A-Z0-9]+", re.I)
PROPERTY_HEADER = re.compile(
    r"^Property\s+Municipality\s+Parcel\s*/\s*Tax\s*ID:?", re.I
)
DATE_HEADING = re.compile(
    r"^(?:(?:Date of|Scheduled)\s+(?:Sheriff.s\s+)?Sale|(?:Auction|Sale)\s+Date)\s*(?::\s*|\s+(?=\d|[A-Za-z]+(?:,|\s+\d)))(.+)$",
    re.I,
)
FOOTER = re.compile(r"Printed:|Teleosoft, Inc\.|Page\s+\d+\s+of\s+\d+", re.I)
FOOTER_PAGES = re.compile(r"Page\s+(\d+)\s+of\s+(\d+)", re.I)
LOCALITY = re.compile(r"^(.*?),?\s+([A-Z]{2})\s+(\d{5}(?:-\d{4})?)$", re.I)
MONEY = re.compile(r"\$?\s*(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d{2})?")
SOLD_STATUS = re.compile(
    r"^(third party|plt[ff] (?:overbid|cost(?:\s*&\s*tax)?)|sold(?: to (?:plaintiff|third party))?)\b",
    re.I,
)
EXACT_STATUS = {
    "active": SaleStatus.ACTIVE,
    "scheduled": SaleStatus.ACTIVE,
    "canceled": SaleStatus.CANCELED,
    "cancelled": SaleStatus.CANCELED,
    "completed": SaleStatus.COMPLETED,
    "money made": SaleStatus.COMPLETED,
    "stayed": SaleStatus.STAYED,
    "forfeited": SaleStatus.FORFEITED,
    "withdrawn": SaleStatus.WITHDRAWN,
    "unsold": SaleStatus.UNSOLD,
    "pp generally": SaleStatus.POSTPONED,
    "postponed generally": SaleStatus.POSTPONED,
    "postponed indefinitely": SaleStatus.POSTPONED,
}
ROWS_HEADER = re.compile(
    r"^Sale\s+Case\s+Number\s+Sale\s+Type\s+Status\s+Tracts\s+Cost\s*&\s*Tax\s+Bid\b",
    re.I,
)
COLUMNS = (0.0, 69.5, 147.0, 332.0, 467.0, 527.5, 658.0)
PROPERTY_COLUMNS = (452.0, 584.0, 665.0, 792.0)
SUMMARY_HEADING = re.compile(r"^Summary Count:.*\bTotal\b", re.I)
TABLE_HEADINGS = {
    "sale_number": r"(?<!\w)Sale\s+(?:Number|No\.?|#)(?!\w)",
    "case_number": r"(?<!\w)(?:Case|Docket)\s+(?:Number|No\.?|#)(?!\w)",
    "address": r"(?<!\w)(?:Property\s+Address|Address)(?!\w)",
    "municipality": r"(?<!\w)Municipality(?!\w)",
    "parcels": r"(?<!\w)(?:Parcel\s*(?:/\s*Tax)?\s*IDs?|Tax\s*ID)(?!\w)",
    "sale_type": r"(?<!\w)Sale\s+Type(?!\w)",
    "status": r"(?<!\w)(?:Sale\s+)?Status(?!\w)",
    "tracts": r"(?<!\w)Tracts(?!\w)",
    "cost_bid": r"(?<!\w)Cost\s*(?:&|and)\s*Tax\s+Bid(?!\w)",
    "price": r"(?<!\w)(?:Sale\s+Price|Winning\s+Bid)(?!\w)",
    "postponed": r"(?<!\w)(?:Postponed\s+To|New\s+Sale\s+Date)(?!\w)",
    "plaintiff": r"\bPlaintiffs?\b",
    "defendant": r"\bDefendants?\b",
    "attorney": r"\bAttorney\b",
    "firm": r"\bLaw Firm\b",
    "original": r"\bOriginal Auction Date\b",
    "comments": r"(?<!\w)(?:Comments|Remarks)(?!\w)",
}


class LayoutError(ValueError):
    """A sale region or supported layout could not be verified."""


@dataclass
class RawBlock:
    """A CountySuite sale block, possibly continued on subsequent pages."""

    page: int
    end_page: int
    rows: list[Row] = field(default_factory=list)

    def evidence(self) -> str:
        """Return the visual lines for later quarantine review."""
        return "\n".join(row_text(row) for row in self.rows)


@dataclass
class RawFields:
    """Unvalidated values read from a supported layout."""

    sale_number: str = ""
    case_number: str = ""
    sale_type: str = ""
    status: str = ""
    tracts: str = ""
    cost_bid: str = ""
    sale_price: str = ""
    postponed_to: str = ""
    properties: list[Property] = field(default_factory=list)
    comments: str = ""
    legal: LegalNotice | None = None
    property_header_top: float | None = None


def _auction_date(value: str) -> date:
    value = value.strip(" =")
    for pattern in (
        "%A, %B %d, %Y",
        "%B %d, %Y",
        "%b %d, %Y",
        "%m/%d/%Y",
        "%m-%d-%Y",
        "%Y-%m-%d",
    ):
        try:
            return datetime.strptime(value, pattern).date()
        except ValueError:
            continue
    raise ValueError(f"Invalid date {value!r}")


def _money(raw: str) -> Decimal | None:
    if not raw or raw.casefold() in {"n/a", "na", "-", "—"}:
        return None
    if MONEY.fullmatch(raw) is None:
        raise ValueError(f"Invalid monetary value {raw!r}")
    return Decimal(raw.replace(",", "").replace("$", "").strip())


def _status(raw: str) -> tuple[SaleStatus | None, date | None, Decimal | None]:
    if not raw:
        return None, None, None
    value = raw.casefold()
    if value in EXACT_STATUS:
        return EXACT_STATUS[value], None, None
    postponed = re.fullmatch(
        r"(?:postponed|pp)(?:\s*\(waived\))?\s+to\s*:?\s*(.+)", raw, re.I
    )
    if postponed:
        return SaleStatus.POSTPONED, _auction_date(postponed[1]), None
    sold = SOLD_STATUS.match(raw)
    if sold:
        price = raw[sold.end() :].strip().lstrip("-:–—").strip()
        return SaleStatus.COMPLETED, None, _money(price)
    raise ValueError(f"Unrecognized sale status {raw!r}")


def _sale_type(raw: str) -> SaleType | None:
    if "mortgage foreclosure" in raw.casefold():
        return SaleType.MORTGAGE_FORECLOSURE
    if "municipal lien" in raw.casefold():
        return SaleType.MUNICIPAL_LIEN
    if "tax lien" in raw.casefold():
        return SaleType.TAX_LIEN
    if raw.casefold() in {"real estate sale", "execution"}:
        return SaleType.EXECUTION
    return SaleType.OTHER if raw else None


def _parcel_ids(text: str) -> list[str]:
    if text.casefold() in {"", "n/a", "na", "none", "-", "—", "not available"}:
        return []
    # The county prints both hyphenated and compact identifiers. Keep unfamiliar
    # formats as written rather than interpreting them as numbers.
    text = re.sub(r"\s*-\s*", "-", text)
    return list(dict.fromkeys(part for part in re.split(r"[\n,;/&\s]+", text) if part))


def _properties(rows: list[Row]) -> list[Property]:
    properties: list[Property] = []
    street: list[str] = []
    municipality: list[str] = []
    parcels: list[str] = []
    city: str | None = None
    state: str | None = None
    zip_code: str | None = None

    def flush() -> None:
        if street or parcels or city:
            properties.append(
                Property(
                    property_address=" ".join(street) or None,
                    city=city,
                    state=state,
                    zip_code=zip_code,
                    municipality=" ".join(municipality) or None,
                    parcel_ids=list(dict.fromkeys(parcels)),
                )
            )

    for row in rows:
        address, municipality_part, parcel_part = _cells([row], PROPERTY_COLUMNS)
        match = LOCALITY.fullmatch(address)
        if city and address and match is None:
            flush()
            street, municipality, parcels = [], [], []
            city, state, zip_code = None, None, None
        if match:
            city, state, zip_code = (
                match[1].rstrip(",").strip(),
                match[2].upper(),
                match[3],
            )
        elif address:
            street.append(address)
        if municipality_part and municipality_part not in municipality:
            municipality.append(municipality_part)
        parcels.extend(_parcel_ids(parcel_part))
    flush()
    return properties


def _cells(rows: list[Row], bounds: tuple[float, ...]) -> list[str]:
    return [
        " ".join(filter(None, (row_text(row, left, right) for row in rows)))
        for left, right in zip(bounds[:-1], bounds[1:], strict=True)
    ]


PRIVATE = re.compile(
    r"@(?!POSTPONEDFROM\b)|https?://|\b(?:ssn|dob|born|birth|account|acct|routing|phone|tel|fax|email|sealed|redacted|confidential|social security|contact|call|cell)\b"
    r"|(?:\d[ .()/-]*){9,}|[\x00-\x08\x0b-\x1f]",
    re.I,
)


def _notice(rows: list[Row], data: list[Row], comments: list[str]) -> LegalNotice:
    notice = LegalNotice(parser_version=PARSER_VERSION)
    for left, right, group in (
        (0, 164, notice.plaintiffs),
        (164, 305, notice.attorneys),
        (305, 452, notice.defendants),
    ):
        value = " ".join(filter(None, (row_text(row, left, right) for row in rows)))
        if PRIVATE.search(value):
            notice.review = True
        elif value:
            group.extend(part.strip() for part in value.split(";") if part.strip())
    for label, value in zip(
        ("Svs", "3129.2", "3129.3", "OK"),
        _cells(data, (658, 685, 715, 745, 792)),
        strict=True,
    ):
        if value.upper() == "X":
            notice.flags.append(label)
        elif value:
            notice.review = True
    if PRIVATE.search("\n".join(comments)):
        notice.review = True
    elif comments:
        notice.comments = "\n".join(comments)
    return notice


def _county_fields(block: RawBlock) -> RawFields:
    data_rows: list[Row] = []
    property_groups: list[list[Row]] = []
    comments: list[str] = []
    header_tops: list[float] = []
    legal_rows: list[Row] = []
    roles = False
    in_comments = False
    for row in block.rows:
        line = row_text(row)
        if (
            comment := re.match(
                r"""^[“"']?Comments(?:\s*:\s*|\s+|$)(.*)$""", line, re.I
            )
        ) is not None:
            in_comments = True
            if comment[1]:
                comments.append(comment[1])
        elif PROPERTY_HEADER.match(row_text(row, PROPERTY_COLUMNS[0])):
            in_comments = False
            roles = (
                "Plaintiff(s):" in line
                and "Defendant(s):" in line
                and "Attorney for the Plaintiff:" in line
            )
            property_groups.append([])
            header_tops.append(row[0].top)
        elif in_comments:
            comments.append(line)
        elif property_groups:
            if roles:
                legal_rows.append(row)
            property_groups[-1].append(row)
        else:
            data_rows.append(row)
    if not property_groups:
        raise LayoutError("Missing Property / Municipality / Parcel header")
    sale, case, sale_type, status, tracts, bid = _cells(data_rows, COLUMNS)
    fields = RawFields(sale, case, sale_type, status, tracts, bid)
    fields.legal = _notice(legal_rows, data_rows, comments)
    fields.properties = [item for rows in property_groups for item in _properties(rows)]
    fields.comments = "\n".join(comments)
    if len(header_tops) == 1:
        fields.property_header_top = header_tops[0]
    return fields


def _checked_record(
    raw: RawFields, sale_date: date, page: int, end_page: int
) -> SaleRecord:
    issues: list[str] = []
    sale_number = raw.sale_number.upper().strip()
    case_number = re.sub(r"\s*-\s*", "-", raw.case_number.upper().strip())
    if not sale_number:
        issues.append("Missing sale number")
    elif not SALE_TOKEN.fullmatch(sale_number) and not sale_number.isdigit():
        issues.append(f"Invalid sale number {sale_number!r}")
    if not case_number:
        issues.append("Missing case number")
    elif not CASE_TOKEN.fullmatch(case_number):
        issues.append(f"Invalid case number {case_number!r}")
    if (
        not raw.status
        and not raw.cost_bid
        and not raw.sale_type
        and not raw.postponed_to
    ):
        issues.append("Incomplete record: missing sale detail")
    if issues:
        raise ValueError("; ".join(issues))
    status, postponed_to, sale_price = _status(raw.status)
    postponed_to = _auction_date(raw.postponed_to) if raw.postponed_to else postponed_to
    status = status or (SaleStatus.POSTPONED if postponed_to else None)
    if postponed_to is not None and postponed_to <= sale_date:
        raise ValueError(
            f"Postponement date {postponed_to} is not after auction date {sale_date}"
        )
    return SaleRecord(
        sale_number=sale_number,
        case_number=case_number,
        sale_date=sale_date,
        sale_type=_sale_type(raw.sale_type),
        sale_type_original=raw.sale_type or None,
        sale_status=status,
        sale_status_original=raw.status or None,
        postponed_to_date=postponed_to,
        properties=raw.properties,
        cost_and_tax_bid=_money(raw.cost_bid),
        number_of_tracts=int(raw.tracts) if raw.tracts else None,
        sale_price=_money(raw.sale_price) if raw.sale_price else sale_price,
        legal=raw.legal or _notice([], [], raw.comments.splitlines()),
        comments=raw.comments or None,
        source_page_number=page,
        source_end_page_number=end_page,
    )


@dataclass
class CountySuite:
    """Parse repeated record banners as vertical boundaries, including page continuations."""

    blocks: list[RawBlock] = field(default_factory=list)
    issues: list[Finding] = field(default_factory=list)
    independent_ids: Counter[int] = field(default_factory=Counter)

    def read(self, page: int, rows: list[Row]) -> None:
        """Read one body page and audit independent sale identifiers."""
        starts = sum(bool(ROWS_HEADER.match(row_text(row))) for row in rows)
        ids = sum(
            bool(SALE_TOKEN.fullmatch(row_text(row, *COLUMNS[:2]))) for row in rows
        )
        self.independent_ids[page] = ids
        leading: list[Row] = []
        previous = self.blocks[-1] if self.blocks else None
        started = False
        for row in rows:
            if ROWS_HEADER.match(row_text(row)):
                self.blocks.append(RawBlock(page, page))
                started = True
            elif not started:
                leading.append(row)
            else:
                self.blocks[-1].rows.append(row)
        allow_roles = bool(
            previous
            and any("Defendant(s):" in row_text(row) for row in previous.rows)
            and not any(row_text(row).startswith("Comments:") for row in previous.rows)
        )
        if (
            leading
            and previous
            and ids <= starts
            and _continuation(leading, allow_roles)
        ):
            previous.rows.extend(leading)
            previous.end_page = page
            leading = []
        if leading:
            self.issues.append(
                Finding(
                    "Unrecognized CountySuite body or orphaned record",
                    _evidence(leading),
                    page,
                    category=FindingCategory.PARSER_FAILURE,
                )
            )
        if ids > starts:
            self.issues.append(
                Finding(
                    f"Sale ID count {ids} exceeds {starts} record banners",
                    _evidence(rows),
                    page,
                    category=FindingCategory.DOCUMENT_FAILURE,
                )
            )


def _continuation(rows: list[Row], allow_roles: bool) -> bool:
    return all(
        re.match(r"^Comments\s*:", row_text(row), re.I)
        or PROPERTY_HEADER.match(row_text(row, PROPERTY_COLUMNS[0]))
        or row[0].x >= PROPERTY_COLUMNS[0]
        or (
            allow_roles
            and not SALE_TOKEN.fullmatch(row[0].text)
            and any(abs(row[0].x - x) < 2 for x in (17, 167, 308))
        )
        or 65 <= row[0].x <= 77
        for row in rows
    )


type TableColumns = dict[str, tuple[float, float]]


def _table_header(row: Row) -> TableColumns:
    line = row_text(row)
    word_offsets: dict[int, float] = {}
    offset = 0
    for word in row:
        word_offsets[offset] = word.x
        offset += len(word.text) + 1
    labels = sorted(
        (word_offsets[match.start()] - 3, name)
        for name, pattern in TABLE_HEADINGS.items()
        if (match := re.search(pattern, line, re.I)) and match.start() in word_offsets
    )
    names = {name for _, name in labels}
    if (
        not {"sale_number", "case_number"} <= names
        or not {"address", "parcels"} & names
    ):
        return {}
    ends = [left for left, _ in labels[1:]] + [float("inf")]
    return {
        name: (max(0, left), right)
        for (left, name), right in zip(labels, ends, strict=True)
    }


@dataclass
class TabularSale:
    """One row from a labeled summary, bid or postponement table."""

    page: int
    end_page: int
    fields: RawFields
    property_rows: list[Row] = field(default_factory=list)
    evidence: list[Row] = field(default_factory=list)


@dataclass
class SaleTable:
    """Read explicit column headings and retain wrapped values across page breaks."""

    columns: TableColumns = field(default_factory=dict)
    blocks: list[TabularSale] = field(default_factory=list)
    issues: list[Finding] = field(default_factory=list)

    def read(self, page: int, rows: list[Row]) -> None:
        """Read a table page, retaining fields by x coordinate."""
        for row in rows:
            if columns := _table_header(row):
                self.columns = columns
                continue
            values = {
                name: row_text(row, *bounds) for name, bounds in self.columns.items()
            }
            if not any(values.values()):
                self.issues.append(
                    Finding(
                        "Unrecognized table content",
                        row_text(row),
                        page,
                        category=FindingCategory.PARSER_FAILURE,
                    )
                )
                continue
            fields = RawFields(
                sale_number=values.get("sale_number", ""),
                case_number=values.get("case_number", ""),
                sale_type=values.get("sale_type", ""),
                status=values.get("status", ""),
                tracts=values.get("tracts", ""),
                cost_bid=values.get("cost_bid", ""),
                sale_price=values.get("price", ""),
                postponed_to=values.get("postponed", ""),
                comments=values.get("comments", ""),
            )
            populated = {name for name, value in values.items() if value}
            property_columns = {
                "address",
                "municipality",
                "parcels",
                "comments",
                "plaintiff",
                "defendant",
                "attorney",
                "firm",
            }
            if self.blocks and populated <= property_columns:
                block = self.blocks[-1]
                block.fields.comments = "\n".join(
                    filter(None, (block.fields.comments, fields.comments))
                )
            else:
                block = TabularSale(page, page, fields)
                self.blocks.append(block)
            legal = block.fields.legal or LegalNotice(parser_version=PARSER_VERSION)
            block.fields.legal = legal
            for key, group in (
                ("plaintiff", legal.plaintiffs),
                ("defendant", legal.defendants),
                ("attorney", legal.attorneys),
            ):
                if value := values.get(key):
                    if PRIVATE.search(value):
                        legal.review = True
                    elif group:
                        group[-1] += " " + value
                    else:
                        group.extend(
                            part.strip() for part in value.split(";") if part.strip()
                        )
            if firm := values.get("firm"):
                if PRIVATE.search(firm):
                    legal.review = True
                else:
                    legal.law_firm = " ".join(filter(None, (legal.law_firm, firm)))
            if original := values.get("original"):
                try:
                    legal.original_auction_date = _auction_date(original)
                except ValueError:
                    legal.review = True
            remarks = _notice([], [], block.fields.comments.splitlines())
            legal.comments = remarks.comments
            legal.review |= remarks.review
            block.end_page = page
            block.evidence.append(row)
            block.property_rows.append(
                [
                    Word(values[name], x, row[0].top)
                    for name, x in zip(
                        ("address", "municipality", "parcels"), PROPERTY_COLUMNS
                    )
                    if values.get(name)
                ]
            )


def _evidence(rows: list[Row]) -> str:
    return "\n".join(row_text(row) for row in rows)


def _normalized_rows(words: list[Word], width: float, height: float) -> list[Row]:
    # The record layout is landscape letter. Normalizing the width also keeps
    # columns aligned on rasterized pages and proportionally scaled editions.
    if width <= 0 or height <= 0:
        raise ValueError("Invalid PDF page dimensions")
    return rows_of(
        [
            Word(word.text, word.x * 792 / width, word.top * 612 / height)
            for word in words
        ]
    )


def _add_record(
    result: ParseResult,
    fields: RawFields,
    page: int,
    end_page: int,
    index: int,
    evidence: str,
    blank_box: Box | None = None,
) -> None:
    if result.sale_date is None:
        raise ValueError("Missing or invalid auction date")
    record = _checked_record(fields, result.sale_date, page, end_page)
    if record.legal:
        record.legal.printed_on = result.printed_on
        if record.legal.review:
            result.findings.append(
                Finding(
                    "Uncertain or sensitive sheriff notice withheld in part",
                    "",
                    page,
                    index,
                    blocking=False,
                    category=FindingCategory.VALIDATION_FAILURE,
                    sale_key=(record.sale_number, record.case_number),
                )
            )
    if not record.properties:
        if blank_box is None:
            raise LayoutError(
                "Missing property address and parcel ID without verified blank source cells"
            )
        key = (record.sale_number, record.case_number)
        result.confirmed_property_omissions.add(key)
        result.findings.append(
            Finding(
                "Source omits property address, municipality and parcel ID",
                json.dumps(
                    {
                        "layout": "CountySuite",
                        "pdf_bbox": blank_box,
                        "source_text": evidence,
                    }
                ),
                page,
                index,
                blocking=False,
                category=FindingCategory.SOURCE_OMISSION,
                sale_key=key,
            )
        )
    result.records.append(record)


def _finish(result: ParseResult, layout: CountySuite, document: PDF) -> None:
    result.findings.extend(layout.issues)
    result.records_detected = max(
        len(layout.blocks), sum(layout.independent_ids.values())
    )
    for index, block in enumerate(layout.blocks, 1):
        try:
            fields = _county_fields(block)
            blank_box: Box | None = None
            if (
                not fields.properties
                and fields.property_header_top is not None
                and block.page == block.end_page
            ):
                page = document.pages[block.page - 1]
                try:
                    blank_box = blank_countysuite_property_box(
                        page, fields.property_header_top
                    )
                finally:
                    page.close()
            _add_record(
                result,
                fields,
                block.page,
                block.end_page,
                index,
                block.evidence(),
                blank_box,
            )
        except (ValueError, ValidationError) as exc:
            category = (
                FindingCategory.PARSER_FAILURE
                if isinstance(exc, LayoutError)
                else FindingCategory.VALIDATION_FAILURE
            )
            result.findings.append(
                Finding(
                    str(exc), block.evidence(), block.page, index, category=category
                )
            )
    if not result.records_detected:
        result.findings.append(
            Finding(
                "Unexpected layout or empty PDF: no sale boundaries detected",
                category=FindingCategory.PARSER_FAILURE,
            )
        )
    _verify_record_keys(result)


def _finish_table(result: ParseResult, table: SaleTable) -> None:
    result.findings.extend(table.issues)
    result.records_detected = len(table.blocks)
    for index, block in enumerate(table.blocks, 1):
        try:
            block.fields.properties = _properties(block.property_rows)
            _add_record(
                result,
                block.fields,
                block.page,
                block.end_page,
                index,
                _evidence(block.evidence),
            )
        except (ValueError, ValidationError) as exc:
            result.findings.append(
                Finding(
                    str(exc),
                    _evidence(block.evidence),
                    block.page,
                    index,
                    category=FindingCategory.PARSER_FAILURE
                    if isinstance(exc, LayoutError)
                    else FindingCategory.VALIDATION_FAILURE,
                )
            )
    if not result.records_detected:
        result.findings.append(
            Finding(
                "Sale table has no records", category=FindingCategory.PARSER_FAILURE
            )
        )
    _verify_record_keys(result)


def _verify_record_keys(result: ParseResult) -> None:
    seen: dict[tuple[str, str], SaleRecord] = {}
    deduplicated: list[SaleRecord] = []
    for record in result.records:
        key = (record.sale_number, record.case_number)
        if (prior := seen.get(key)) is None:
            seen[key] = record
            deduplicated.append(record)
            continue
        metadata = {
            "properties",
            "source_page_number",
            "source_end_page_number",
            "comments",
        }
        known = [item.model_dump() for item in prior.properties]
        if (
            record.properties
            and prior.properties
            and record.model_dump(exclude=metadata)
            == prior.model_dump(exclude=metadata)
            and all(item.model_dump() not in known for item in record.properties)
        ):
            prior.properties.extend(record.properties)
            prior.source_end_page_number = record.source_end_page_number
            prior.comments = (
                "\n".join(filter(None, (prior.comments, record.comments))) or None
            )
        else:
            result.findings.append(
                Finding(
                    "Duplicate or conflicting sale record",
                    record.model_dump_json(),
                    record.source_page_number,
                    -len(result.findings) - 1,
                )
            )
    result.records = deduplicated


def _valid_signature(data: bytes) -> bool:
    return bool(re.match(rb"%PDF-\d\.\d\b", data[:16]) and b"%%EOF" in data[-4096:])


def inspect_pdf(path: Path, hint: DocumentType) -> DocumentMetadata:
    """Validate the original container and read early auction headers before extraction."""
    if not _valid_signature(path.read_bytes()):
        return DocumentMetadata(hint, error="Missing PDF signature or EOF marker")
    try:
        with pdfplumber.open(path) as document:
            page_count = len(document.pages)
            if not page_count:
                return DocumentMetadata(hint, error="PDF contains no pages")
            for page in document.pages[:3]:
                rows = _normalized_rows(
                    positioned_words(page, ocr=False), page.width, page.height
                )
                auction_date: date | None = None
                kind = hint
                for row in rows:
                    line = row_text(row)
                    if (match := DATE_HEADING.match(line)) and row[0].top < 85:
                        auction_date = _auction_date(match[1])
                    if _document_heading(line) and "PROPERTY LIST" not in line.upper():
                        kind = classify_label(line)
                if auction_date is not None:
                    return DocumentMetadata(kind, auction_date, page_count)
            return DocumentMetadata(hint, page_count=page_count)
    except (OSError, ValueError, PDFException, PSException) as exc:
        return DocumentMetadata(hint, error=f"Unable to inspect PDF: {exc}")


def _document_heading(line: str) -> bool:
    return line.upper().startswith(
        ("SHERIFF", "BID LIST", "SALE RESULTS", "POSTPONEMENT")
    ) and any(
        title in line.upper()
        for title in ("PROPERTY LIST", "SALE RESULTS", "BID LIST", "POSTPONEMENT")
    )


def parse_pdf(
    data: bytes, hint: DocumentType = DocumentType.UNKNOWN, *, ocr: bool = True
) -> ParseResult:
    """Parse a preserved source, reporting ambiguous layout and row errors."""
    result = ParseResult(kind=hint)
    if not _valid_signature(data):
        result.findings.append(
            Finding(
                "Missing PDF signature or EOF marker",
                category=FindingCategory.DOCUMENT_FAILURE,
            )
        )
        return result
    layout = CountySuite()
    table = SaleTable()
    dates: set[date] = set()
    printed_pages: dict[int, tuple[int, int]] = {}
    summary_counts: list[int] = []
    saw_body = False
    try:
        with pdfplumber.open(BytesIO(data)) as document:
            result.page_count = len(document.pages)
            for page in document.pages:
                try:
                    rows = _normalized_rows(
                        positioned_words(page, ocr=ocr), page.width, page.height
                    )
                    result.pages_processed += 1
                except (
                    OSError,
                    ValueError,
                    PDFException,
                    PSException,
                    TimeoutExpired,
                ) as exc:
                    result.findings.append(
                        Finding(
                            f"Unable to read page: {exc}",
                            page=page.page_number,
                            category=FindingCategory.DOCUMENT_FAILURE,
                        )
                    )
                    continue
                finally:
                    page.close()
                if (
                    rows
                    and row_text(rows[0]).strip().upper() == "DISCLAIMER"
                    and not saw_body
                ):
                    continue
                body: list[Row] = []
                expecting_summary = False
                summary_page = False
                for row in rows:
                    line = row_text(row)
                    if row[0].top < 55 and not any(
                        character.isalnum() for character in line
                    ):
                        continue
                    if (date_header := DATE_HEADING.match(line)) and row[0].top < 85:
                        try:
                            dates.add(_auction_date(date_header[1]))
                        except ValueError as exc:
                            result.findings.append(
                                Finding(str(exc), line, page.page_number)
                            )
                    elif row[0].top >= 550 and FOOTER.search(line):
                        if printed := re.search(
                            r"^(?:Printed:\s*)?(\d+/\d+/\d{4})", line
                        ):
                            result.printed_on = _auction_date(printed[1])
                        if sequence := FOOTER_PAGES.search(line):
                            printed_pages[page.page_number] = (
                                int(sequence[1]),
                                int(sequence[2]),
                            )
                    elif _document_heading(line):
                        title_type = classify_label(line)
                        if (
                            title_type != DocumentType.UNKNOWN
                            and "PROPERTY LIST" not in line.upper()
                        ):
                            result.kind = title_type
                    elif SUMMARY_HEADING.match(line):
                        expecting_summary = True
                    elif expecting_summary and re.fullmatch(r"\d+(?:\s+\d+)+", line):
                        summary_counts.append(int(line.split()[-1]))
                        expecting_summary = False
                        summary_page = True
                    else:
                        body.append(row)
                if expecting_summary:
                    result.findings.append(
                        Finding(
                            "Printed summary is missing a readable record count",
                            page=page.page_number,
                            category=FindingCategory.DOCUMENT_FAILURE,
                        )
                    )
                if body:
                    saw_body = True
                    if not layout.blocks and (
                        table.columns or any(_table_header(row) for row in body)
                    ):
                        table.read(page.page_number, body)
                    else:
                        layout.read(page.page_number, body)
                elif not summary_page:
                    result.findings.append(
                        Finding(
                            "Empty or unreadable sale page",
                            page=page.page_number,
                            category=FindingCategory.DOCUMENT_FAILURE,
                        )
                    )
            if len(dates) == 1:
                result.sale_date = next(iter(dates))
            else:
                result.findings.append(
                    Finding(
                        "Missing auction date"
                        if not dates
                        else "Conflicting auction dates",
                        ", ".join(map(str, sorted(dates))),
                        category=FindingCategory.DOCUMENT_FAILURE,
                    )
                )
            if table.columns:
                result.findings.extend(layout.issues)
                _finish_table(result, table)
            else:
                _finish(result, layout, document)
    except (OSError, ValueError, PDFException, PSException, TimeoutExpired) as exc:
        result.findings.append(
            Finding(
                f"Unable to read PDF: {exc}", category=FindingCategory.DOCUMENT_FAILURE
            )
        )
    if printed_pages:
        sequence_numbers = [page for page, _ in printed_pages.values()]
        expected = {total for _, total in printed_pages.values()}
        if expected != {len(sequence_numbers)} or sequence_numbers != list(
            range(1, len(sequence_numbers) + 1)
        ):
            result.findings.append(
                Finding(
                    "Printed page sequence indicates missing or reordered pages",
                    str(printed_pages),
                    category=FindingCategory.DOCUMENT_FAILURE,
                )
            )
    if summary_counts and (
        len(summary_counts) != 1 or summary_counts[0] != result.records_detected
    ):
        result.findings.append(
            Finding(
                f"Printed summary count {summary_counts} differs from {result.records_detected} detected sale records",
                category=FindingCategory.DOCUMENT_FAILURE,
            )
        )
    if any(
        record.sale_status == SaleStatus.COMPLETED for record in result.records
    ) and result.kind in (DocumentType.LISTINGS, DocumentType.UNKNOWN):
        result.kind = DocumentType.RESULTS
    if result.kind == DocumentType.UNKNOWN and result.records_detected:
        result.kind = DocumentType.LISTINGS
    return result
