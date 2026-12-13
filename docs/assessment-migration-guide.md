# Applying the assessment architecture

Revision `0003_assessment_architecture` follows `0002_quality_findings`. It creates empty county relations within the configured schema. The migration needs schema CREATE, references to the existing sheriff tables, and permission to define the PL/pgSQL audit function. The history constraint uses PostgreSQL native range types. No extension installation or production data import is required.

1. Take a restorable database backup. Confirm the target, schema, existing revision and current sheriff counts. Set POSTGRES_URL and POSTGRES_SCHEMA through the existing environment.
2. Apply the migration once. Repeating the upgrade at head is safe.
3. Verify the revision, inventory, counts and integrity. Compare sheriff counts with the pre-upgrade output. The six assessment tables should initially be empty.

```powershell
uv run sheriff-pipeline db check
uv run sheriff-pipeline db status
uv run sheriff-pipeline db upgrade
uv run sheriff-pipeline db status
uv run sheriff-pipeline db validate
```

`uv run alembic upgrade head` is the equivalent migration entry point. Use one entry point. The schema-scoped version table should show `0003_assessment_architecture` with no pending revisions. The Database page reads live counts, sizes, indexes, relationships and the selected publication. The application will need SELECT on the new views and tables if using a separate administration role.

**Rollback rehearsal in a disposable database.** Point POSTGRES_URL and POSTGRES_SCHEMA explicitly at the disposable target first and verify them with db check. Run `uv run alembic downgrade 0002_quality_findings`, then `uv run alembic upgrade head`. Downgrade drops all assessment sources, memberships, versions, parcel links and decision history. It keeps the original sheriff tables and their current view. Restore from backup if populated assessment data must be recovered.

**Schema relocation.** Preview with `uv run sheriff-pipeline db migrate-schema --from-schema OLD --dry-run`. The relocation includes the audit function, tables, owned sequences, indexes and views. Conflicts prevent the transactional move. The legacy SQLite import still expects only the original four sheriff tables.
