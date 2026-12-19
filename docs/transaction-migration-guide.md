# Transaction migration guide

Review the configured PostgreSQL target and back up the application schema before applying the migration. Phase 3.2 creates empty structures. Apply and verify from the repository root.

```powershell
uv run sheriff-pipeline db check
uv run sheriff-pipeline db status
uv run sheriff-pipeline db upgrade
uv run sheriff-pipeline db validate
uv run sheriff-pipeline db status
```

The migration targets POSTGRES_SCHEMA, including quoted names. Existing migrations are unchanged. Repeated upgrades are idempotent through Alembic revision tracking. Database administration includes the new tables and views in inventories, privileges and schema moves. Existing SQLite import remains limited to the original sheriff tables.

Downgrading to 0004_enrichment drops the transaction views and tables and loses their contents. Exercise this only on disposable databases or with explicit backup and approval. The automated test uses an isolated schema on a separately configured TEST_POSTGRES_URL.

Production migration application is a user action. The dashboard only reads the schema and explains pending migration or empty ingestion states.

## Verification on December 14, 2026

The complete suite passed 101 tests in 111.24 seconds using PostgreSQL 17.12 on a disposable loopback database and cached official PDF fixtures. This includes schema initialization, ORM/Alembic compatibility, existing data preservation, schema moves, SQLite import regression coverage, repeated upgrade, downgrade and re-upgrade, overlapping observations, monetary precision, classification history and the three-parcel deed example.

Ruff formatting and lint passed. Strict mypy passed across 81 application, test and administration files. The live Streamlit agent API rendered the architecture panel. A separate read-only AppTest against the disposable benchmark database verified the empty canonical-transactions state and reruns.

The million-row synthetic source-observation benchmark used 390,307,840 bytes including indexes. Insert-select took 33.745 seconds, and an indexed source/ordinal lookup took 0.060 ms execution time. See the bulk-loading proposal for the fixture and limits.

Production migration application remains pending. Classification history is append-only through the service API, while database owners retain direct repair privileges. Phase 3.3 must implement publication orchestration and restricted ingestion-role privileges before production loading.
