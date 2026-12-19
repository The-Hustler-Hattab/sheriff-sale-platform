"""Add ingestion provenance and source-aware current decisions."""

from alembic import op
from sqlalchemy import text

revision = "0006_transaction_ingestion"
down_revision = "0005_transactions"
branch_labels: None = None
depends_on: None = None


def _ddl(sql: str) -> None:
    schema = op.get_context().version_table_schema
    assert schema is not None
    quoted = op.get_bind().dialect.identifier_preparer.quote_identifier(schema)
    op.execute(text(sql.replace("app_schema_token", quoted)))


def upgrade() -> None:
    """Retain source precedence and index corroborated observation signatures."""
    _ddl(
        "ALTER TABLE app_schema_token.transaction_sources ADD COLUMN priority integer NOT NULL DEFAULT 0, ADD COLUMN processing_started_at timestamptz, ADD COLUMN processing_finished_at timestamptz"
    )
    _ddl(
        "ALTER TABLE app_schema_token.transaction_source_rows ADD COLUMN event_signature text"
    )
    _ddl(
        "CREATE INDEX ix_tx_signature ON app_schema_token.transaction_source_rows(event_signature)"
    )
    _ddl(
        "CREATE OR REPLACE VIEW app_schema_token.current_property_transactions AS SELECT t.*,c.eligibility,c.reason,c.rule_version,c.dictionary_verified,c.reviewer,c.verification_evidence FROM app_schema_token.property_transactions t LEFT JOIN LATERAL (SELECT c.* FROM app_schema_token.transaction_classifications c JOIN app_schema_token.transaction_source_rows r ON r.id=c.source_row_id WHERE c.transaction_id=t.id AND r.source_id=t.current_source_id ORDER BY c.decided_at DESC,c.id DESC LIMIT 1) c ON true"
    )
    _ddl(
        "CREATE OR REPLACE VIEW app_schema_token.market_transaction_candidates AS SELECT * FROM app_schema_token.current_property_transactions t WHERE eligibility='ELIGIBLE' AND resolution IN ('PROVISIONAL','CONFIRMED') AND (SELECT count(*) FROM app_schema_token.transaction_parcels p WHERE p.transaction_id=t.id)<=1"
    )


def downgrade() -> None:
    """Restore the previous view and remove ingestion-only metadata."""
    _ddl(
        "CREATE OR REPLACE VIEW app_schema_token.market_transaction_candidates AS SELECT * FROM app_schema_token.current_property_transactions WHERE eligibility='ELIGIBLE' AND resolution IN ('PROVISIONAL','CONFIRMED')"
    )
    _ddl(
        "CREATE OR REPLACE VIEW app_schema_token.current_property_transactions AS SELECT t.*,c.eligibility,c.reason,c.rule_version,c.dictionary_verified,c.reviewer,c.verification_evidence FROM app_schema_token.property_transactions t LEFT JOIN LATERAL (SELECT * FROM app_schema_token.transaction_classifications c WHERE c.transaction_id=t.id ORDER BY c.decided_at DESC,c.id DESC LIMIT 1) c ON true"
    )
    _ddl(
        "ALTER TABLE app_schema_token.transaction_source_rows DROP COLUMN event_signature"
    )
    _ddl(
        "ALTER TABLE app_schema_token.transaction_sources DROP COLUMN priority, DROP COLUMN processing_started_at, DROP COLUMN processing_finished_at"
    )
