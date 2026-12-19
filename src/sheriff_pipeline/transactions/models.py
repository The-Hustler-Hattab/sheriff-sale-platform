"""Typed permanent transaction provenance and event models."""

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    Identity,
    Index,
    Numeric,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from sheriff_pipeline.database import Base


class Resolution(StrEnum):
    """Confidence in event identity."""

    PROVISIONAL = "provisional"
    CONFIRMED = "confirmed"
    CONFLICTING = "conflicting"
    UNRESOLVED = "unresolved"


class Processing(StrEnum):
    """Lifecycle of an immutable release."""

    DOWNLOADED = "downloaded"
    PROCESSING = "processing"
    PROCESSED = "processed"
    FAILED = "failed"


class Eligibility(StrEnum):
    """Auditable market decision."""

    ELIGIBLE = "eligible"
    EXCLUDED = "excluded"
    REVIEW = "needs-review"


class TransactionSource(Base):
    """Persist transaction sources with independent provenance."""

    __tablename__ = "transaction_sources"
    __table_args__ = (
        UniqueConstraint("resource_id", "content_hash"),
        CheckConstraint("file_size>=0 AND processed_rows>=0 AND failed_rows>=0"),
        CheckConstraint("content_hash ~ '^[0-9a-f]{64}$'"),
    )
    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    dataset_id: Mapped[str] = mapped_column(Text)
    resource_id: Mapped[str] = mapped_column(Text)
    source_url: Mapped[str] = mapped_column(Text)
    original_filename: Mapped[str] = mapped_column(Text)
    storage_path: Mapped[str] = mapped_column(Text)
    content_hash: Mapped[str] = mapped_column(Text)
    file_size: Mapped[int] = mapped_column(BigInteger)
    modified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    downloaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    coverage_start: Mapped[date | None] = mapped_column()
    coverage_end: Mapped[date | None] = mapped_column()
    status: Mapped[Processing] = mapped_column(
        Enum(
            Processing,
            native_enum=False,
            create_constraint=True,
            name="tx_source_status",
        )
    )
    processed_rows: Mapped[int] = mapped_column(BigInteger, default=0)
    failed_rows: Mapped[int] = mapped_column(BigInteger, default=0)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error: Mapped[str | None] = mapped_column(Text)
    priority: Mapped[int] = mapped_column(default=0, server_default="0")
    processing_started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    processing_finished_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    rows: Mapped[list["TransactionSourceRow"]] = relationship(
        back_populates="source", lazy="raise"
    )


class PropertyTransaction(Base):
    """Persist property transactions with independent provenance."""

    __tablename__ = "property_transactions"
    __table_args__ = (
        Index("ix_tx_deed", "jurisdiction", "deed_book", "deed_page"),
        Index("ix_tx_date", "sale_date"),
        Index("ix_tx_resolution", "resolution"),
    )
    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    source: Mapped[TransactionSource] = relationship(lazy="raise")
    parcels: Mapped[list["TransactionParcel"]] = relationship(
        back_populates="transaction", lazy="raise"
    )
    jurisdiction: Mapped[str] = mapped_column(Text)
    deed_book: Mapped[str | None] = mapped_column(Text)
    deed_page: Mapped[str | None] = mapped_column(Text)
    sale_date: Mapped[date | None] = mapped_column()
    recording_date: Mapped[date | None] = mapped_column()
    consideration: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    instrument: Mapped[str | None] = mapped_column(Text)
    resolution: Mapped[Resolution] = mapped_column(
        Enum(
            Resolution, native_enum=False, create_constraint=True, name="tx_resolution"
        )
    )
    current_source_id: Mapped[int] = mapped_column(ForeignKey("transaction_sources.id"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class TransactionSourceRow(Base):
    """Persist transaction source rows with independent provenance."""

    __tablename__ = "transaction_source_rows"
    __table_args__ = (
        UniqueConstraint("source_id", "ordinal"),
        CheckConstraint("ordinal>0"),
        CheckConstraint("fingerprint ~ '^[0-9a-f]{64}$'"),
        Index("ix_tx_row_event", "transaction_id"),
        Index("ix_tx_fingerprint", "fingerprint"),
        Index("ix_tx_signature", "event_signature"),
    )
    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("transaction_sources.id"))
    source: Mapped[TransactionSource] = relationship(
        back_populates="rows", lazy="raise"
    )
    transaction: Mapped[PropertyTransaction | None] = relationship(lazy="raise")
    ordinal: Mapped[int] = mapped_column(BigInteger)
    fingerprint: Mapped[str] = mapped_column(Text)
    event_signature: Mapped[str | None] = mapped_column(Text)
    original_parid: Mapped[str] = mapped_column(Text)
    sale_date: Mapped[date | None] = mapped_column()
    recording_date: Mapped[date | None] = mapped_column()
    reported_consideration: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    deed_book: Mapped[str | None] = mapped_column(Text)
    deed_page: Mapped[str | None] = mapped_column(Text)
    instrument: Mapped[str | None] = mapped_column(Text)
    instrument_description: Mapped[str | None] = mapped_column(Text)
    validation_code: Mapped[str | None] = mapped_column(Text)
    validation_description: Mapped[str | None] = mapped_column(Text)
    original_fields: Mapped[dict[str, str | None]] = mapped_column(JSONB)
    transaction_id: Mapped[int | None] = mapped_column(
        ForeignKey("property_transactions.id")
    )
    findings: Mapped[list[str]] = mapped_column(JSONB, default=list)


class TransactionParcel(Base):
    """Persist transaction parcels with independent provenance."""

    __tablename__ = "transaction_parcels"
    __table_args__ = (
        UniqueConstraint("transaction_id", "original_parid"),
        CheckConstraint(
            "allocated_consideration IS NULL OR length(trim(allocation_evidence))>0 AND allocation_evidence IS NOT NULL"
        ),
        Index("ix_tx_parcel_property", "property_id", "transaction_id"),
        Index("ix_tx_parcel_raw", "original_parid"),
    )
    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    transaction_id: Mapped[int] = mapped_column(ForeignKey("property_transactions.id"))
    property_id: Mapped[int | None] = mapped_column(ForeignKey("properties.id"))
    transaction: Mapped[PropertyTransaction] = relationship(
        back_populates="parcels", lazy="raise"
    )
    original_parid: Mapped[str] = mapped_column(Text)
    resolved_parid: Mapped[str | None] = mapped_column(Text)
    method: Mapped[str | None] = mapped_column(Text)
    status: Mapped[Resolution] = mapped_column(
        Enum(
            Resolution,
            native_enum=False,
            create_constraint=True,
            name="tx_match_status",
        )
    )
    evidence: Mapped[dict[str, str]] = mapped_column(JSONB, default=dict)
    allocated_consideration: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    allocation_evidence: Mapped[str | None] = mapped_column(Text)


class TransactionClassification(Base):
    """Persist transaction classifications with independent provenance."""

    __tablename__ = "transaction_classifications"
    __table_args__ = (
        Index("ix_tx_class_latest", "transaction_id", "decided_at", "id"),
        Index("ix_tx_eligibility", "eligibility"),
    )
    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    transaction_id: Mapped[int] = mapped_column(ForeignKey("property_transactions.id"))
    source_row_id: Mapped[int] = mapped_column(ForeignKey("transaction_source_rows.id"))
    transaction: Mapped[PropertyTransaction] = relationship(lazy="raise")
    observation: Mapped[TransactionSourceRow] = relationship(lazy="raise")
    original_code: Mapped[str | None] = mapped_column(Text)
    original_description: Mapped[str | None] = mapped_column(Text)
    eligibility: Mapped[Eligibility] = mapped_column(
        Enum(
            Eligibility,
            native_enum=False,
            create_constraint=True,
            name="tx_eligibility",
        )
    )
    reason: Mapped[str] = mapped_column(Text)
    flags: Mapped[list[str]] = mapped_column(JSONB, default=list)
    rule_version: Mapped[str] = mapped_column(Text)
    reviewer: Mapped[str | None] = mapped_column(Text)
    verification_evidence: Mapped[str | None] = mapped_column(Text)
    dictionary_verified: Mapped[bool] = mapped_column(default=False)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    decided_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
