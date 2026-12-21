"""Preserve immutable rolling residential market releases and validation evidence."""

from alembic import op

revision = "0009_rolling_market"
down_revision = "0008_market_statistics"
branch_labels: None = None
depends_on: None = None


def _schema() -> str:
    value = op.get_context().version_table_schema
    assert value is not None
    return op.get_bind().dialect.identifier_preparer.quote_identifier(value)


def upgrade() -> None:
    """Create additive run and metric storage."""
    schema = _schema()
    op.execute(f"""CREATE TABLE {schema}.rolling_market_runs (
        id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,digest text UNIQUE NOT NULL,
        cutoff date NOT NULL,method text NOT NULL,manifest jsonb NOT NULL,
        created_at timestamptz NOT NULL DEFAULT now())""")
    op.execute(f"""CREATE TABLE {schema}.rolling_market_metrics (
        run_id bigint NOT NULL REFERENCES {schema}.rolling_market_runs(id),
        cutoff date NOT NULL,months smallint NOT NULL CHECK(months IN(12,24,36)),
        level text NOT NULL,code text NOT NULL,evidence jsonb NOT NULL,
        PRIMARY KEY(run_id,cutoff,months,level,code))""")


def downgrade() -> None:
    """Preserve populated releases during rollback."""
    s = _schema()
    op.execute(f"""DO $$ BEGIN IF EXISTS(SELECT FROM {s}.rolling_market_runs)
        THEN RAISE EXCEPTION 'Restore backup to preserve market history'; END IF; END $$""")
    op.execute(f"DROP TABLE {s}.rolling_market_metrics")
    op.execute(f"DROP TABLE {s}.rolling_market_runs")
