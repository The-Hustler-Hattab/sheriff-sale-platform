"""Transactional PostgreSQL storage for source versions, sales and quarantine."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from urllib.parse import unquote, urlsplit

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    Identity,
    Index,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    case,
    func,
    select,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, insert
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, relationship
from sqlalchemy.sql import ColumnElement

from sheriff_pipeline.domain import (
    Candidate,
    DocumentMetadata,
    DocumentType,
    Finding,
    FindingCategory,
    ParseResult,
    ProcessingStatus,
    Property,
    SaleKey,
    SaleStatus,
    SaleType,
)
from sheriff_pipeline.postgres import application_relation


class Base(DeclarativeBase):
    """Schema-neutral metadata mapped to the configured namespace by each engine."""


FULL_REPORTS = {DocumentType.LISTINGS, DocumentType.RESULTS}


class SourceDocument(Base):
    """One immutable content version at an official source URL."""

    __tablename__ = "source_documents"
    __table_args__ = (
        UniqueConstraint("source_url", "content_hash", name="uq_source_url_hash"),
        Index("ix_source_documents_processing_status", "processing_status"),
        CheckConstraint("content_hash ~ '^[0-9a-f]{64}$'", name="ck_source_sha256"),
        CheckConstraint(
            "file_size_bytes >= 0 AND records_extracted >= 0", name="ck_source_counts"
        ),
        CheckConstraint("page_count >= 1", name="ck_source_pages"),
        CheckConstraint(
            "NOT is_current OR sale_date IS NOT NULL", name="ck_source_current_date"
        ),
        Index(
            "one_current_source",
            "source_url",
            "sale_date",
            "document_type",
            unique=True,
            postgresql_where=text("is_current"),
        ),
        Index(
            "one_current_auction_report",
            "sale_date",
            "document_type",
            unique=True,
            postgresql_where=text(
                "is_current AND document_type IN ('LISTINGS', 'RESULTS')"
            ),
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    source_url: Mapped[str] = mapped_column(Text)
    original_filename: Mapped[str] = mapped_column(Text)
    document_type: Mapped[DocumentType] = mapped_column(
        Enum(
            DocumentType,
            native_enum=False,
            create_constraint=True,
            name="ck_source_document_type",
        )
    )
    sale_date: Mapped[date | None]
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    downloaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    content_hash: Mapped[str] = mapped_column(String(64))
    file_size_bytes: Mapped[int] = mapped_column(BigInteger)
    page_count: Mapped[int | None]
    storage_path: Mapped[str] = mapped_column(Text)
    processing_status: Mapped[ProcessingStatus] = mapped_column(
        Enum(
            ProcessingStatus,
            native_enum=False,
            create_constraint=True,
            name="ck_source_processing_status",
        ),
    )
    parser_version: Mapped[str | None] = mapped_column(Text)
    records_extracted: Mapped[int] = mapped_column(default=0, server_default=text("0"))
    error_message: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    is_current: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("false")
    )
    sales: Mapped[list[SaleRow]] = relationship(back_populates="source_document")
    quarantine: Mapped[list[QuarantineRow]] = relationship(
        back_populates="source_document"
    )


class SaleRow(Base):
    """Validated sale in a specific document snapshot."""

    __tablename__ = "sale_records"
    __table_args__ = (
        Index("ix_sale_records_source_document_id", "source_document_id"),
        UniqueConstraint(
            "source_document_id",
            "sale_number",
            "case_number",
            name="uq_sale_source_number_case",
        ),
        CheckConstraint(
            "source_page_number >= 1 AND source_end_page_number >= source_page_number",
            name="ck_sale_pages",
        ),
        CheckConstraint(
            "cost_and_tax_bid >= 0 AND sale_price >= 0 AND number_of_tracts >= 0",
            name="ck_sale_amounts",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    source_document_id: Mapped[int] = mapped_column(ForeignKey("source_documents.id"))
    source_page_number: Mapped[int]
    source_end_page_number: Mapped[int]
    sale_number: Mapped[str] = mapped_column(Text)
    case_number: Mapped[str] = mapped_column(Text)
    sale_date: Mapped[date]
    sale_type: Mapped[SaleType | None] = mapped_column(
        Enum(SaleType, native_enum=False, create_constraint=True, name="ck_sale_type")
    )
    sale_type_original: Mapped[str | None] = mapped_column(Text)
    sale_status: Mapped[SaleStatus | None] = mapped_column(
        Enum(
            SaleStatus, native_enum=False, create_constraint=True, name="ck_sale_status"
        )
    )
    sale_status_original: Mapped[str | None] = mapped_column(Text)
    postponed_to_date: Mapped[date | None]
    cost_and_tax_bid: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    number_of_tracts: Mapped[int | None]
    sale_price: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    legal: Mapped[dict[str, object] | None] = mapped_column(JSONB(none_as_null=True))
    comments: Mapped[str | None] = mapped_column(Text)
    source_document: Mapped[SourceDocument] = relationship(back_populates="sales")
    properties: Mapped[list[PropertyRow]] = relationship(
        back_populates="sale", passive_deletes=True
    )


class PropertyRow(Base):
    """Address and parcel identifiers of one property in a sale."""

    __tablename__ = "sale_properties"
    __table_args__ = (
        Index("ix_sale_properties_sale_record_id", "sale_record_id"),
        CheckConstraint(
            "jsonb_typeof(parcel_ids) = 'array'", name="ck_property_parcel_array"
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    sale_record_id: Mapped[int] = mapped_column(
        ForeignKey("sale_records.id", ondelete="CASCADE")
    )
    property_address: Mapped[str | None] = mapped_column(Text)
    city: Mapped[str | None] = mapped_column(Text)
    state: Mapped[str | None] = mapped_column(Text)
    zip_code: Mapped[str | None] = mapped_column(Text)
    municipality: Mapped[str | None] = mapped_column(Text)
    parcel_ids: Mapped[list[str]] = mapped_column(JSONB)
    sale: Mapped[SaleRow] = relationship(back_populates="properties")


class QuarantineRow(Base):
    """An unresolved or historical parsing finding with its original context."""

    __tablename__ = "quarantine_records"
    __table_args__ = (
        Index("ix_quarantine_records_source_document_id", "source_document_id"),
        CheckConstraint("source_page_number >= 1", name="ck_quarantine_page"),
        Index(
            "uq_open_quarantine_fingerprint",
            "source_document_id",
            "fingerprint",
            unique=True,
            postgresql_where=text("resolved_at IS NULL AND fingerprint IS NOT NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    source_document_id: Mapped[int] = mapped_column(ForeignKey("source_documents.id"))
    source_page_number: Mapped[int | None]
    record_index: Mapped[int | None]
    reason: Mapped[str] = mapped_column(Text)
    payload: Mapped[str] = mapped_column(Text)
    parser_version: Mapped[str] = mapped_column(Text)
    blocking: Mapped[bool] = mapped_column(Boolean)
    category: Mapped[FindingCategory] = mapped_column(
        Enum(
            FindingCategory,
            native_enum=False,
            create_constraint=True,
            name="ck_finding_category",
        ),
        server_default=text("'LEGACY'"),
    )
    fingerprint: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    source_document: Mapped[SourceDocument] = relationship(back_populates="quarantine")


@dataclass(frozen=True)
class Publication:
    """Database outcome for the processed document."""

    applied: bool = True
    inserted: int = 0
    updated: int = 0


class Database:
    """Store originals and publish only whole, validated sale snapshots."""

    def __init__(self, engine: Engine) -> None:
        """Bind the verified PostgreSQL engine to the repository."""
        self.engine: Engine = engine

    @contextmanager
    def _writer(self) -> Iterator[Session]:
        with Session(self.engine, expire_on_commit=False) as session, session.begin():
            yield session

    def get(self, document_id: int) -> SourceDocument | None:
        """Return source metadata for local processing."""
        with Session(self.engine) as session:
            return session.get(SourceDocument, document_id)

    def find(self, url: str, digest: str) -> SourceDocument | None:
        """Look up an already archived version."""
        with Session(self.engine) as session:
            return session.scalar(
                select(SourceDocument).where(
                    SourceDocument.source_url == url,
                    SourceDocument.content_hash == digest,
                )
            )

    def register(
        self,
        candidate: Candidate,
        digest: str,
        size: int,
        storage_path: Path,
        observed_at: datetime,
        metadata: DocumentMetadata | None = None,
    ) -> SourceDocument:
        """Record a preserved version or refresh the latest observation of existing bytes."""
        url = str(candidate.url)
        statement = insert(SourceDocument).values(
            source_url=url,
            original_filename=unquote(urlsplit(url).path.rsplit("/", 1)[-1])
            or "document.pdf",
            document_type=metadata.kind if metadata else candidate.kind,
            sale_date=metadata.sale_date if metadata else None,
            page_count=metadata.page_count if metadata else None,
            published_at=candidate.published_at,
            downloaded_at=observed_at,
            last_seen_at=observed_at,
            content_hash=digest,
            file_size_bytes=size,
            storage_path=storage_path.as_posix(),
            processing_status=ProcessingStatus.DOWNLOADED,
            created_at=observed_at,
            updated_at=observed_at,
        )
        updates: dict[str, ColumnElement[object]] = {
            "last_seen_at": func.greatest(
                SourceDocument.last_seen_at, statement.excluded.last_seen_at
            ),
            "published_at": func.coalesce(
                statement.excluded.published_at, SourceDocument.published_at
            ),
        }
        if metadata:
            for name in ("storage_path", "document_type", "sale_date", "page_count"):
                updates[name] = case(
                    (
                        SourceDocument.processing_status == ProcessingStatus.DOWNLOADED,
                        statement.excluded[name],
                    ),
                    else_=SourceDocument.__table__.c[name],
                )
        upsert = statement.on_conflict_do_update(
            constraint="uq_source_url_hash", set_=updates
        ).returning(SourceDocument)
        with self._writer() as session:
            return session.scalars(upsert).one()

    def pending(self, *, include_failures: bool = False) -> Sequence[SourceDocument]:
        """List downloaded originals awaiting extraction."""
        statuses = [ProcessingStatus.DOWNLOADED]
        if include_failures:
            statuses.append(ProcessingStatus.FAILED)
        with Session(self.engine) as session:
            return session.scalars(
                select(SourceDocument)
                .where(SourceDocument.processing_status.in_(statuses))
                .order_by(SourceDocument.downloaded_at)
            ).all()

    def current_documents(self) -> Sequence[SourceDocument]:
        """List published sources for integrity validation."""
        with Session(self.engine) as session:
            return session.scalars(
                select(SourceDocument).where(SourceDocument.is_current)
            ).all()

    def open_findings(self) -> Sequence[QuarantineRow]:
        """Return every unresolved quality finding."""
        with Session(self.engine) as session:
            return session.scalars(
                select(QuarantineRow).where(QuarantineRow.resolved_at.is_(None))
            ).all()

    def integrity_issues(self) -> list[str]:
        """Return referential integrity and published snapshot count discrepancies."""
        with self.engine.connect() as connection:
            return integrity_issues(connection)

    def activate_cached(self, document_id: int) -> None:
        """Restore a previously validated snapshot if it is served again at the URL."""
        with self._writer() as session:
            doc = session.get(SourceDocument, document_id)
            if doc and doc.processing_status == ProcessingStatus.PROCESSED:
                prior = _current(
                    session, doc.source_url, doc.sale_date, doc.document_type
                )
                if prior and prior.id != doc.id and _is_newer(doc, prior):
                    # Apply the same lower-count guard used for newly parsed revisions.
                    if (
                        doc.records_extracted >= prior.records_extracted * 0.85
                        and not _property_losses(
                            _snapshot_properties(session, prior.id),
                            _snapshot_properties(session, doc.id),
                        )
                    ):
                        prior.is_current = False
                        session.flush()
                        doc.is_current = True

    def store_metadata(self, document_id: int, parsed: ParseResult, path: Path) -> None:
        """Partition an out-of-year source without publishing its records."""
        with self._writer() as session:
            doc = session.get(SourceDocument, document_id)
            if doc and doc.processing_status == ProcessingStatus.DOWNLOADED:
                doc.document_type = parsed.kind
                doc.sale_date = parsed.sale_date
                doc.page_count = parsed.page_count or None
                doc.storage_path = path.as_posix()
                doc.updated_at = datetime.now(UTC)

    def save_attempt(
        self,
        document_id: int,
        parsed: ParseResult,
        path: Path,
        version: str,
        *,
        force: bool = False,
    ) -> Publication:
        """Quarantine a failed attempt or atomically publish a complete snapshot."""
        now = datetime.now(UTC)
        with self._writer() as session:
            document = session.get(SourceDocument, document_id, with_for_update=True)
            if document is None:
                raise ValueError(f"Unknown source document {document_id}")
            if document.processing_status == ProcessingStatus.PROCESSED and not force:
                return Publication(applied=False)
            prior = _current(
                session, document.source_url, parsed.sale_date, parsed.kind
            )
            if (
                force
                and document.is_current
                and (
                    document.sale_date != parsed.sale_date
                    or document.document_type != parsed.kind
                )
            ):
                parsed.findings.append(
                    Finding(
                        "Reprocessing changed the identity of a published auction report",
                        category=FindingCategory.DOCUMENT_FAILURE,
                    )
                )
            eligible = prior is not None and (
                prior.id == document.id or _is_newer(document, prior)
            )
            if eligible and parsed.printed_on and prior and prior.id != document.id:
                previous_print = session.scalar(
                    select(func.max(SaleRow.legal["printed_on"].astext)).where(
                        SaleRow.source_document_id == prior.id
                    )
                )
                if previous_print and parsed.printed_on.isoformat() < previous_print:
                    eligible = False
            if (
                not parsed.has_errors
                and prior
                and eligible
                and len(parsed.records) < prior.records_extracted * 0.85
            ):
                parsed.findings.append(
                    Finding(
                        f"Unexpectedly low extraction count: {len(parsed.records)} vs published {prior.records_extracted}",
                        category=FindingCategory.DOCUMENT_FAILURE,
                    )
                )
            if not parsed.has_errors:
                _protect_snapshot(
                    session, document, prior if eligible else None, parsed
                )
            _record_findings(session, document, parsed, now, version)
            document.processing_status = (
                ProcessingStatus.FAILED
                if parsed.has_errors
                else ProcessingStatus.PROCESSED
            )
            document.parser_version = version
            document.updated_at = now
            document.error_message = (
                "\n".join(
                    dict.fromkeys(f.reason for f in parsed.findings if f.blocking)
                )
                or None
            )
            # A failed forced reparse leaves the prior published rows and metadata intact.
            if not parsed.has_errors or not document.is_current:
                document.document_type = parsed.kind
                document.sale_date = parsed.sale_date
                document.page_count = parsed.page_count or None
                document.storage_path = path.as_posix()
                document.records_extracted = len(parsed.records)
            if parsed.has_errors:
                return Publication()
            return _publish(
                session, document, prior, parsed, promote=prior is None or eligible
            )


def _current(
    session: Session, url: str, sale_date: date | None, kind: DocumentType
) -> SourceDocument | None:
    statement = select(SourceDocument).where(
        SourceDocument.sale_date == sale_date,
        SourceDocument.document_type == kind,
        SourceDocument.is_current,
    )
    if kind not in FULL_REPORTS:
        statement = statement.where(SourceDocument.source_url == url)
    return session.scalar(statement)


def _is_newer(document: SourceDocument, prior: SourceDocument) -> bool:
    if document.source_url == prior.source_url:
        return (document.last_seen_at, document.id) > (prior.last_seen_at, prior.id)
    if (
        document.published_at
        and prior.published_at
        and document.published_at != prior.published_at
    ):
        return document.published_at > prior.published_at
    return (document.downloaded_at, document.id) > (prior.downloaded_at, prior.id)


def _finding_fingerprint(finding: Finding) -> str:
    location = (
        finding.sale_key
        if finding.sale_key is not None
        else (finding.page, finding.record_index)
    )
    key = (finding.category, finding.blocking, finding.reason, location)
    return hashlib.sha256(json.dumps(key).encode("utf-8")).hexdigest()


def _record_findings(
    session: Session,
    document: SourceDocument,
    parsed: ParseResult,
    now: datetime,
    version: str,
    *,
    resolve_missing: bool = True,
) -> None:
    observed = {_finding_fingerprint(finding): finding for finding in parsed.findings}
    unresolved = session.scalars(
        select(QuarantineRow)
        .where(
            QuarantineRow.source_document_id == document.id,
            QuarantineRow.resolved_at.is_(None),
        )
        .order_by(QuarantineRow.id)
    )
    for row in unresolved:
        if row.fingerprint in observed:
            del observed[row.fingerprint]
        elif (
            row.fingerprint is None
            and (
                same := next(
                    (
                        key
                        for key, finding in observed.items()
                        if finding.reason == row.reason
                        and finding.blocking == row.blocking
                        and finding.page == row.source_page_number
                        and finding.record_index == row.record_index
                    ),
                    None,
                )
            )
            is not None
        ):
            finding = observed.pop(same)
            row.fingerprint = same
            row.category = finding.category
        elif resolve_missing and not parsed.has_errors:
            row.resolved_at = now
    for key, finding in observed.items():
        session.add(
            QuarantineRow(
                source_document_id=document.id,
                source_page_number=finding.page,
                record_index=finding.record_index,
                reason=finding.reason,
                payload=finding.payload,
                parser_version=version,
                blocking=finding.blocking,
                category=finding.category,
                fingerprint=key,
                created_at=now,
            )
        )


type PropertyCoverage = tuple[frozenset[str], frozenset[str], frozenset[str]]


def _coverage(properties: Sequence[Property | PropertyRow]) -> PropertyCoverage:
    return (
        frozenset(
            p.property_address.strip().casefold()
            for p in properties
            if p.property_address and p.property_address.strip()
        ),
        frozenset(
            parcel.strip()
            for p in properties
            for parcel in p.parcel_ids
            if parcel.strip()
        ),
        frozenset(
            p.municipality.strip().casefold()
            for p in properties
            if p.municipality and p.municipality.strip()
        ),
    )


def _snapshot_properties(
    session: Session, document_id: int
) -> dict[SaleKey, PropertyCoverage]:
    groups: dict[SaleKey, list[PropertyRow]] = {}
    for number, case_number, prop in session.execute(
        select(SaleRow.sale_number, SaleRow.case_number, PropertyRow)
        .outerjoin(PropertyRow, PropertyRow.sale_record_id == SaleRow.id)
        .where(SaleRow.source_document_id == document_id)
    ).tuples():
        group = groups.setdefault((number, case_number), [])
        if prop is not None:
            group.append(prop)
    return {key: _coverage(properties) for key, properties in groups.items()}


def _property_losses(
    prior: dict[SaleKey, PropertyCoverage],
    current: dict[SaleKey, PropertyCoverage],
    *,
    same_pdf: bool = False,
) -> set[SaleKey]:
    return {
        key
        for key in prior.keys() & current.keys()
        if any(
            (not left <= right) if same_pdf else len(left) > len(right)
            for left, right in zip(prior[key], current[key], strict=True)
        )
    }


def _protect_snapshot(
    session: Session,
    document: SourceDocument,
    prior: SourceDocument | None,
    parsed: ParseResult,
) -> None:
    records = {
        (record.sale_number, record.case_number): record for record in parsed.records
    }
    coverage = {key: _coverage(record.properties) for key, record in records.items()}
    stored = _snapshot_properties(session, document.id)
    missing = stored.keys() - records.keys()
    if missing:
        parsed.findings.append(
            Finding(
                f"Reprocessing omitted {len(missing)} previously extracted sales from the same PDF",
                json.dumps(sorted(missing)),
                category=FindingCategory.DOCUMENT_FAILURE,
            )
        )
    losses = _property_losses(stored, coverage, same_pdf=True)
    if prior is not None and prior.id != document.id:
        same_pdf = prior.content_hash == document.content_hash
        older = _snapshot_properties(session, prior.id)
        if same_pdf and (old_missing := older.keys() - records.keys()):
            parsed.findings.append(
                Finding(
                    f"Identical PDF omitted {len(old_missing)} previously published sales",
                    json.dumps(sorted(old_missing)),
                    category=FindingCategory.DOCUMENT_FAILURE,
                )
            )
        earlier_losses = _property_losses(older, coverage, same_pdf=same_pdf)
        losses.update(
            earlier_losses
            if same_pdf
            else earlier_losses - parsed.confirmed_property_omissions
        )
    for key in sorted(losses):
        record = records[key]
        parsed.findings.append(
            Finding(
                "Publication would lose previously available property information without verified source changes",
                record.model_dump_json(),
                record.source_page_number,
                category=FindingCategory.PARSER_FAILURE,
                sale_key=key,
            )
        )


def _sync_properties(
    session: Session, row: SaleRow, properties: list[Property]
) -> None:
    existing = list(
        session.scalars(
            select(PropertyRow)
            .where(PropertyRow.sale_record_id == row.id)
            .order_by(PropertyRow.id)
        )
    )
    for prop in properties:
        match = next(
            (
                item
                for item in existing
                if Property.model_validate(item, from_attributes=True) == prop
            ),
            None,
        )
        if match is None:
            session.add(PropertyRow(sale_record_id=row.id, **prop.model_dump()))
        else:
            existing.remove(match)
    for removed in existing:
        session.delete(removed)


def _publish(
    session: Session,
    document: SourceDocument,
    prior: SourceDocument | None,
    parsed: ParseResult,
    *,
    promote: bool,
) -> Publication:
    current_keys: set[tuple[str, str]] = set()
    if prior:
        current_keys = {
            (sale_number, case_number)
            for sale_number, case_number in session.execute(
                select(SaleRow.sale_number, SaleRow.case_number).where(
                    SaleRow.source_document_id == prior.id
                )
            ).tuples()
        }
    existing = {
        (row.sale_number, row.case_number): row
        for row in session.scalars(
            select(SaleRow).where(SaleRow.source_document_id == document.id)
        )
    }
    for record in parsed.records:
        key = (record.sale_number, record.case_number)
        row = existing.pop(key, None)
        values = record.model_dump(exclude={"properties", "legal"})
        values["legal"] = record.legal.model_dump(mode="json") if record.legal else None
        if row is None:
            row = SaleRow(source_document_id=document.id, **values)
            session.add(row)
            session.flush()
        else:
            for name, value in values.items():
                setattr(row, name, value)
        _sync_properties(session, row, record.properties)
    for removed in existing.values():
        session.delete(removed)
    if promote:
        if prior and prior.id != document.id:
            prior.is_current = False
            session.flush()
        document.is_current = True
        updated = sum(
            (record.sale_number, record.case_number) in current_keys
            for record in parsed.records
        )
        return Publication(inserted=len(parsed.records) - updated, updated=updated)
    return Publication()


def integrity_issues(connection: Connection) -> list[str]:
    """Check relationships and the current-sale view inside the caller's transaction."""
    sources = application_relation(connection, "source_documents")
    sales = application_relation(connection, "sale_records")
    properties = application_relation(connection, "sale_properties")
    quarantine = application_relation(connection, "quarantine_records")
    current = application_relation(connection, "current_sale_records")
    errors = [
        f"Foreign key violation in {relation}: ID {row_id}"
        for relation, row_id in connection.execute(
            text(f"""
            SELECT 'sale_records', r.id FROM {sales} r
            LEFT JOIN {sources} d ON d.id = r.source_document_id WHERE d.id IS NULL
            UNION ALL
            SELECT 'sale_properties', p.id FROM {properties} p
            LEFT JOIN {sales} r ON r.id = p.sale_record_id WHERE r.id IS NULL
            UNION ALL
            SELECT 'quarantine_records', q.id FROM {quarantine} q
            LEFT JOIN {sources} d ON d.id = q.source_document_id WHERE d.id IS NULL
        """)
        )
    ]
    differences = connection.scalar(
        text(f"""
        WITH expected AS (
            SELECT to_jsonb(r) - 'legal' FROM {sales} r JOIN {sources} d ON d.id = r.source_document_id
            WHERE d.is_current
        ), actual AS (SELECT to_jsonb(c) FROM {current} c)
        SELECT (SELECT count(*) FROM (TABLE expected EXCEPT ALL TABLE actual) missing)
             + (SELECT count(*) FROM (TABLE actual EXCEPT ALL TABLE expected) extra)
    """)
    )
    if differences:
        errors.append(
            f"Current sale view differs from the published snapshots in {differences} row(s)"
        )
    count = func.count(SaleRow.id)
    rows = connection.execute(
        select(SourceDocument.id, SourceDocument.records_extracted, count)
        .outerjoin(SaleRow, SaleRow.source_document_id == SourceDocument.id)
        .where(SourceDocument.is_current)
        .group_by(SourceDocument.id)
        .having(count != SourceDocument.records_extracted)
    )
    errors.extend(
        f"Document {doc_id}: expected {expected} sale rows, found {actual}"
        for doc_id, expected, actual in rows
    )
    return errors
