"""Domain values for source documents, extracted records and quality findings."""

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum

from pydantic import BaseModel, Field, FiniteFloat, HttpUrl


class DocumentType(StrEnum):
    """Kind of sheriff sale report."""

    LISTINGS = "listings"
    RESULTS = "results"
    BID_LISTS = "bid-lists"
    POSTPONEMENTS = "postponements"
    UNKNOWN = "unknown"


class ProcessingStatus(StrEnum):
    """Outcome of the latest processing attempt."""

    DOWNLOADED = "downloaded"
    PROCESSED = "processed"
    FAILED = "failed"


class SaleStatus(StrEnum):
    """Normalized status printed by the sheriff."""

    ACTIVE = "ACTIVE"
    POSTPONED = "POSTPONED"
    CANCELED = "CANCELED"
    COMPLETED = "COMPLETED"
    STAYED = "STAYED"
    FORFEITED = "FORFEITED"
    WITHDRAWN = "WITHDRAWN"
    UNSOLD = "UNSOLD"


class SaleType(StrEnum):
    """Normalized sheriff sale or lien type."""

    TAX_LIEN = "TAX_LIEN"
    MUNICIPAL_LIEN = "MUNICIPAL_LIEN"
    EXECUTION = "EXECUTION"
    MORTGAGE_FORECLOSURE = "MORTGAGE_FORECLOSURE"
    OTHER = "OTHER"


class FindingCategory(StrEnum):
    """Origin of a quality finding."""

    LEGACY = "legacy"
    SOURCE_OMISSION = "source_omission"
    PARSER_FAILURE = "parser_failure"
    VALIDATION_FAILURE = "validation_failure"
    DOCUMENT_FAILURE = "document_failure"


type SaleKey = tuple[str, str]


class Candidate(BaseModel):
    """Public source link and optional attachment publication time."""

    url: HttpUrl
    kind: DocumentType = DocumentType.UNKNOWN
    published_at: datetime | None = None


@dataclass(frozen=True)
class DocumentMetadata:
    """Classification and date established during preliminary PDF validation."""

    kind: DocumentType
    sale_date: date | None = None
    page_count: int | None = None
    error: str | None = None


class Property(BaseModel):
    """One address and its identifiers as printed in the PDF."""

    property_address: str | None = None
    city: str | None = None
    state: str | None = None
    zip_code: str | None = None
    municipality: str | None = None
    parcel_ids: list[str] = Field(default_factory=list)


class LegalNotice(BaseModel):
    """Published role groups within one immutable source sale."""

    plaintiffs: list[str] = Field(default_factory=list)
    defendants: list[str] = Field(default_factory=list)
    attorneys: list[str] = Field(default_factory=list)
    law_firm: str | None = None
    original_auction_date: date | None = None
    flags: list[str] = Field(default_factory=list)
    comments: str | None = None
    printed_on: date | None = None
    parser_version: str
    review: bool = False


class SaleRecord(BaseModel):
    """Validated representation of a single sale block."""

    sale_number: str = Field(min_length=1)
    case_number: str = Field(min_length=1)
    sale_date: date
    sale_type: SaleType | None = None
    sale_type_original: str | None = None
    sale_status: SaleStatus | None = None
    sale_status_original: str | None = None
    postponed_to_date: date | None = None
    properties: list[Property] = Field(default_factory=list)
    cost_and_tax_bid: Decimal | None = Field(
        default=None, ge=0, max_digits=14, decimal_places=2
    )
    number_of_tracts: int | None = Field(default=None, ge=0)
    sale_price: Decimal | None = Field(
        default=None, ge=0, max_digits=14, decimal_places=2
    )
    comments: str | None = None
    legal: LegalNotice | None = None
    source_page_number: int = Field(ge=1)
    source_end_page_number: int = Field(ge=1)


@dataclass(frozen=True)
class Finding:
    """Evidence for a failed row, page, or document check."""

    reason: str
    payload: str = ""
    page: int | None = None
    record_index: int | None = None
    blocking: bool = True
    category: FindingCategory = FindingCategory.VALIDATION_FAILURE
    sale_key: SaleKey | None = None


@dataclass
class ParseResult:
    """Extracted candidates and quality findings for one immutable PDF."""

    kind: DocumentType = DocumentType.UNKNOWN
    sale_date: date | None = None
    page_count: int = 0
    printed_on: date | None = None
    pages_processed: int = 0
    records_detected: int = 0
    records: list[SaleRecord] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)
    confirmed_property_omissions: set[SaleKey] = field(default_factory=set)

    @property
    def has_errors(self) -> bool:
        """Whether publication must be withheld."""
        return any(finding.blocking for finding in self.findings)


class RunReport(BaseModel):
    """Counters emitted for every ingestion run."""

    documents_discovered: int = 0
    documents_downloaded: int = 0
    documents_skipped: int = 0
    documents_processed: int = 0
    documents_failed: int = 0
    archive_available: bool | None = None
    pages_processed: int = 0
    records_detected: int = 0
    records_successfully_extracted: int = 0
    records_quarantined: int = 0
    quality_findings: int = 0
    quality_warnings: int = 0
    records_inserted: int = 0
    records_updated: int = 0
    extraction_success_percentage: FiniteFloat | None = None
    execution_duration_seconds: FiniteFloat = 0
    peak_memory_bytes: int = 0
    diagnostics: list[str] = Field(default_factory=list)
