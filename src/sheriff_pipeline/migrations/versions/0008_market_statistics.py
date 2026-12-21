"""Store reproducible retrospective geographic sale summaries."""

from alembic import op

revision = "0008_market_statistics"
down_revision = "0007_sale_notice"
branch_labels: None = None
depends_on: None = None


def _schema() -> str:
    schema = op.get_context().version_table_schema
    assert schema is not None
    return op.get_bind().dialect.identifier_preparer.quote_identifier(schema)


def upgrade() -> None:
    """Keep immutable run provenance and one statistic per area and quarter."""
    schema = _schema()
    op.execute(f"""CREATE TABLE {schema}.market_statistic_runs (
        id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        event_hash text NOT NULL, centroid_hash text NOT NULL, statistics_hash text NOT NULL,
        method text NOT NULL, created_at timestamptz NOT NULL DEFAULT now(),
        UNIQUE(event_hash,centroid_hash,statistics_hash,method))""")
    op.execute(f"""CREATE TABLE {schema}.market_quarterly_statistics (
        run_id bigint NOT NULL REFERENCES {schema}.market_statistic_runs(id),
        geography text NOT NULL, area_id text NOT NULL, area_name text,
        sale_year smallint NOT NULL, sale_quarter text NOT NULL,
        transactions integer NOT NULL CHECK (transactions > 0),
        properties_sold integer NOT NULL CHECK (properties_sold BETWEEN 1 AND transactions),
        median_price numeric NOT NULL, average_price numeric NOT NULL,
        lower_quartile numeric NOT NULL, upper_quartile numeric NOT NULL,
        area_sample integer NOT NULL CHECK (area_sample BETWEEN 0 AND transactions),
        median_area numeric, median_ppsf numeric,
        PRIMARY KEY(run_id, geography,area_id,sale_quarter))""")


def downgrade() -> None:
    """Refuse to destroy historical runs."""
    schema = _schema()
    op.execute(f"""DO $$ BEGIN IF EXISTS (SELECT FROM {schema}.market_statistic_runs)
        THEN RAISE EXCEPTION 'Restore from backup to preserve market runs'; END IF; END $$""")
    op.execute(f"DROP TABLE {schema}.market_quarterly_statistics")
    op.execute(f"DROP TABLE {schema}.market_statistic_runs")
