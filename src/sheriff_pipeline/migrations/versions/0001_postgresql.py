"""Create PostgreSQL storage for immutable source and sale snapshots."""

from alembic import op
from alembic.util import CommandError
from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Identity,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB

from sheriff_pipeline.postgres import DatabaseError, qualified_relation

revision: str = "0001_postgresql"
down_revision: str | None = None
branch_labels: tuple[str, ...] | None = None
depends_on: tuple[str, ...] | None = None


def upgrade() -> None:
    """Create the tracked application tables, indexes and current-state view."""
    schema = op.get_context().version_table_schema
    if not schema:
        raise DatabaseError("Alembic requires a configured PostgreSQL schema.")
    op.create_table(
        "source_documents",
        Column("id", BigInteger(), Identity(), primary_key=True),
        Column("source_url", Text(), nullable=False),
        Column("original_filename", Text(), nullable=False),
        Column(
            "document_type",
            Enum(
                "LISTINGS",
                "RESULTS",
                "BID_LISTS",
                "POSTPONEMENTS",
                "UNKNOWN",
                native_enum=False,
                create_constraint=True,
                name="ck_source_document_type",
            ),
            nullable=False,
        ),
        Column("sale_date", Date()),
        Column("published_at", DateTime(timezone=True)),
        Column("downloaded_at", DateTime(timezone=True), nullable=False),
        Column("content_hash", String(64), nullable=False),
        Column("file_size_bytes", BigInteger(), nullable=False),
        Column("page_count", Integer()),
        Column("storage_path", Text(), nullable=False),
        Column(
            "processing_status",
            Enum(
                "DOWNLOADED",
                "PROCESSED",
                "FAILED",
                native_enum=False,
                create_constraint=True,
                name="ck_source_processing_status",
            ),
            nullable=False,
        ),
        Column("parser_version", Text()),
        Column("records_extracted", Integer(), nullable=False, server_default="0"),
        Column("error_message", Text()),
        Column("created_at", DateTime(timezone=True), nullable=False),
        Column("updated_at", DateTime(timezone=True), nullable=False),
        Column("last_seen_at", DateTime(timezone=True), nullable=False),
        Column("is_current", Boolean(), nullable=False, server_default=text("false")),
        UniqueConstraint("source_url", "content_hash", name="uq_source_url_hash"),
        CheckConstraint("content_hash ~ '^[0-9a-f]{64}$'", name="ck_source_sha256"),
        CheckConstraint(
            "file_size_bytes >= 0 AND records_extracted >= 0", name="ck_source_counts"
        ),
        CheckConstraint("page_count >= 1", name="ck_source_pages"),
        CheckConstraint(
            "NOT is_current OR sale_date IS NOT NULL", name="ck_source_current_date"
        ),
        schema=schema,
    )
    op.create_index(
        "ix_source_documents_processing_status",
        "source_documents",
        ["processing_status"],
        schema=schema,
    )
    op.create_index(
        "one_current_source",
        "source_documents",
        ["source_url", "sale_date", "document_type"],
        unique=True,
        postgresql_where=text("is_current"),
        schema=schema,
    )
    op.create_index(
        "one_current_auction_report",
        "source_documents",
        ["sale_date", "document_type"],
        unique=True,
        postgresql_where=text(
            "is_current AND document_type IN ('LISTINGS', 'RESULTS')"
        ),
        schema=schema,
    )
    op.create_table(
        "sale_records",
        Column("id", BigInteger(), Identity(), primary_key=True),
        Column(
            "source_document_id",
            BigInteger(),
            ForeignKey(f"{schema}.source_documents.id"),
            nullable=False,
        ),
        Column("source_page_number", Integer(), nullable=False),
        Column("source_end_page_number", Integer(), nullable=False),
        Column("sale_number", Text(), nullable=False),
        Column("case_number", Text(), nullable=False),
        Column("sale_date", Date(), nullable=False),
        Column(
            "sale_type",
            Enum(
                "TAX_LIEN",
                "MUNICIPAL_LIEN",
                "EXECUTION",
                "MORTGAGE_FORECLOSURE",
                "OTHER",
                native_enum=False,
                create_constraint=True,
                name="ck_sale_type",
            ),
        ),
        Column("sale_type_original", Text()),
        Column(
            "sale_status",
            Enum(
                "ACTIVE",
                "POSTPONED",
                "CANCELED",
                "COMPLETED",
                "STAYED",
                "FORFEITED",
                "WITHDRAWN",
                "UNSOLD",
                native_enum=False,
                create_constraint=True,
                name="ck_sale_status",
            ),
        ),
        Column("sale_status_original", Text()),
        Column("postponed_to_date", Date()),
        Column("cost_and_tax_bid", Numeric(14, 2)),
        Column("number_of_tracts", Integer()),
        Column("sale_price", Numeric(14, 2)),
        Column("comments", Text()),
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
        schema=schema,
    )
    op.create_index(
        "ix_sale_records_source_document_id",
        "sale_records",
        ["source_document_id"],
        schema=schema,
    )
    op.create_table(
        "sale_properties",
        Column("id", BigInteger(), Identity(), primary_key=True),
        Column(
            "sale_record_id",
            BigInteger(),
            ForeignKey(f"{schema}.sale_records.id", ondelete="CASCADE"),
            nullable=False,
        ),
        Column("property_address", Text()),
        Column("city", Text()),
        Column("state", Text()),
        Column("zip_code", Text()),
        Column("municipality", Text()),
        Column("parcel_ids", JSONB(), nullable=False),
        CheckConstraint(
            "jsonb_typeof(parcel_ids) = 'array'", name="ck_property_parcel_array"
        ),
        schema=schema,
    )
    op.create_index(
        "ix_sale_properties_sale_record_id",
        "sale_properties",
        ["sale_record_id"],
        schema=schema,
    )
    op.create_table(
        "quarantine_records",
        Column("id", BigInteger(), Identity(), primary_key=True),
        Column(
            "source_document_id",
            BigInteger(),
            ForeignKey(f"{schema}.source_documents.id"),
            nullable=False,
        ),
        Column("source_page_number", Integer()),
        Column("record_index", Integer()),
        Column("reason", Text(), nullable=False),
        Column("payload", Text(), nullable=False),
        Column("parser_version", Text(), nullable=False),
        Column("blocking", Boolean(), nullable=False),
        Column("created_at", DateTime(timezone=True), nullable=False),
        Column("resolved_at", DateTime(timezone=True)),
        CheckConstraint("source_page_number >= 1", name="ck_quarantine_page"),
        schema=schema,
    )
    op.create_index(
        "ix_quarantine_records_source_document_id",
        "quarantine_records",
        ["source_document_id"],
        schema=schema,
    )
    dialect = op.get_context().dialect
    view = qualified_relation(dialect, schema, "current_sale_records")
    sales = qualified_relation(dialect, schema, "sale_records")
    sources = qualified_relation(dialect, schema, "source_documents")
    op.execute(f"""
        CREATE VIEW {view} AS
        SELECT r.* FROM {sales} r
        JOIN {sources} d ON d.id = r.source_document_id
        WHERE d.is_current
    """)


def downgrade() -> None:
    """Guard against destructive removal of the baseline schema."""
    raise CommandError(
        "Downgrading the PostgreSQL baseline would remove application data."
    )
