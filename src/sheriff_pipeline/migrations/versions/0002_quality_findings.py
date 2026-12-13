"""Classify findings and prevent duplicate open issues per PDF."""

from alembic import op
from alembic.util import CommandError
from sqlalchemy import Column, String, text

revision: str = "0002_quality_findings"
down_revision: str = "0001_postgresql"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    """Add quality classification without rewriting existing finding history."""
    schema = op.get_context().version_table_schema
    op.add_column(
        "quarantine_records",
        Column("category", String(18), nullable=False, server_default=text("'LEGACY'")),
        schema=schema,
    )
    op.add_column(
        "quarantine_records", Column("fingerprint", String(64)), schema=schema
    )
    op.create_check_constraint(
        "ck_finding_category",
        "quarantine_records",
        "category IN ('LEGACY', 'SOURCE_OMISSION', 'PARSER_FAILURE', 'VALIDATION_FAILURE', 'DOCUMENT_FAILURE')",
        schema=schema,
    )
    op.create_index(
        "uq_open_quarantine_fingerprint",
        "quarantine_records",
        ["source_document_id", "fingerprint"],
        unique=True,
        postgresql_where=text("resolved_at IS NULL AND fingerprint IS NOT NULL"),
        schema=schema,
    )


def downgrade() -> None:
    """Preserve the recorded classifications and occurrence identities."""
    raise CommandError("Downgrading would discard recorded quality classification.")
