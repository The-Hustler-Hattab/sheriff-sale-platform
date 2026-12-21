"""Preserve versioned legal evidence per source sale."""

from alembic import op
from sqlalchemy import text

revision = "0007_sale_notice"
down_revision = "0006_transaction_ingestion"
branch_labels: None = None
depends_on: None = None


def _ddl(sql: str) -> None:
    schema = op.get_context().version_table_schema
    assert schema is not None
    quoted = op.get_bind().dialect.identifier_preparer.quote_identifier(schema)
    op.execute(text(sql.replace("app_schema_token", quoted)))


def upgrade() -> None:
    """Leave legacy records unchanged until re-extraction."""
    _ddl(
        "ALTER TABLE app_schema_token.sale_records ADD COLUMN legal jsonb CHECK (jsonb_typeof(legal)='object')"
    )


def downgrade() -> None:
    """Avoid silently deleting enriched data."""
    _ddl("""DO $guard$ BEGIN
        IF EXISTS (SELECT FROM app_schema_token.sale_records WHERE legal IS NOT NULL)
        THEN RAISE EXCEPTION 'Restore snapshot to preserve enriched sales';
        END IF;
        ALTER TABLE app_schema_token.sale_records DROP COLUMN legal;
    END $guard$""")
