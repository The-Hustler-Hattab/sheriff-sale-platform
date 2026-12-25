"""Record committed sheriff publications and their exact source snapshots."""

from alembic import op

revision = "0010_sheriff_sync"
down_revision = "0009_rolling_market"
branch_labels: None = None
depends_on: None = None


def _table() -> str:
    schema = op.get_context().version_table_schema
    assert schema is not None
    return (
        op.get_bind().dialect.identifier_preparer.quote_identifier(schema)
        + ".sheriff_sync_publications"
    )


def upgrade() -> None:
    """Create a publication checkpoint independent of the worker filesystem."""
    op.execute(f"""CREATE TABLE {_table()} (
        execution_id uuid PRIMARY KEY,
        completed_at timestamptz NOT NULL DEFAULT clock_timestamp(),
        source_ids bigint[] NOT NULL,
        report jsonb NOT NULL
    )""")
    op.execute(f"CREATE INDEX ON {_table()} (completed_at DESC)")


def downgrade() -> None:
    """Only remove an unused ledger."""
    op.execute(f"""DO $$ BEGIN IF EXISTS (SELECT FROM {_table()}) THEN
        RAISE EXCEPTION 'Preserve publication history before downgrade'; END IF; END $$""")
    op.execute(f"DROP TABLE {_table()}")
