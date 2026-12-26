"""Track HTTP revision validators and immutable report deliveries."""

from alembic import op

revision = "0011_blob_sync"
down_revision = "0010_sheriff_sync"
branch_labels: None = None
depends_on: None = None


def _schema() -> str:
    schema = op.get_context().version_table_schema
    assert schema is not None
    return op.get_bind().dialect.identifier_preparer.quote_identifier(schema)


def upgrade() -> None:
    """Create narrowly scoped operational tables without changing source data."""
    s = _schema()
    op.execute(f"""CREATE TABLE {s}.sheriff_http_validators (
        source_url text PRIMARY KEY,
        document_id bigint NOT NULL REFERENCES {s}.source_documents(id),
        etag text, last_modified text, blob_etag text, blob_uri text)""")
    op.execute(f"""CREATE TABLE {s}.sheriff_sync_reports (
        execution_id uuid PRIMARY KEY, object_key text UNIQUE NOT NULL,
        payload text NOT NULL, ready boolean NOT NULL, delivered_at timestamptz)""")


def downgrade() -> None:
    """Refuse to discard operational evidence."""
    for table in ("sheriff_http_validators", "sheriff_sync_reports"):
        relation = f"{_schema()}.{table}"
        op.execute(f"""DO $$ BEGIN IF EXISTS (SELECT FROM {relation}) THEN
            RAISE EXCEPTION 'Retain synchronization history before downgrade';
        END IF; END $$""")
        op.execute(f"DROP TABLE {relation}")
