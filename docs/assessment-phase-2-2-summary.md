# Phase 2.2 implementation report

Revision `0003_assessment_architecture` extends `0002_quality_findings` in the configured PostgreSQL schema. The migration creates six empty tables, four views, indexes, foreign keys, a temporal exclusion constraint and an audit trigger function. It adds no rows to sheriff tables. Install it with the [migration guide](assessment-migration-guide.md).

| Table | Identity and relationships | Main integrity rule |
| --- | --- | --- |
| assessment_source_documents | BIGINT identity and unique resource ID plus file hash | Only a successful dated export can be current. The publication service serializes selection and rejects older replacements. |
| properties | BIGINT identity and unique text county PARID | Exactly 16 uppercase letters or digits, including leading zeros and alphanumeric suffixes. |
| property_assessments | BIGINT identity, parcel FK and source FK | Consecutive business changes have nonoverlapping half-open date intervals. One open interval per parcel. |
| assessment_observations | Composite source FK and parcel FK primary key | One membership per file and parcel regardless of how often the file is retried. |
| sale_property_parcels | BIGINT identity, live and original sheriff identity, PDF, approved parcel and county evidence | Original array position is unique per sheriff property. Approved identities require membership in the cited county export. |
| parcel_match_history | BIGINT identity, occurrence FK, old and new parcel FKs and evidence source FK | Automatic database audit writes share the decision transaction. Updates, deletes and truncation are rejected. |

The [architecture dictionary](assessment-database-architecture.md) lists column types, source mappings, nullability, keys, constraints, every purposeful index and sample queries. Sixty-three typed business fields cover geography, classification, physical characteristics, separate county/local/base-year financial concepts and the last reported transaction. The archive retains the entire export.

**Read models.** `current_property_assessments` selects eligible members of the current county file. `current_enriched_sale_properties` preserves unmatched published sheriff properties. `upcoming_enriched_sale_properties` adds the active listing and New York date filters. `parcel_matches_requiring_review` exposes unresolved evidence and original sheriff identifiers. Aggregate auction amounts at sale grain to avoid counting a multi-parcel sale more than once.

**Historical and operational behavior.** The [assessment history strategy](assessment-history-strategy.md) explains backfills, reversions, missing membership, deterministic fingerprints, the storage estimates and the measured lookup. The [matching lifecycle](parcel-matching-data-model.md) explains approvals, manual corrections and the preserved origin after sheriff reprocessing. PostgreSQL schema relocation includes all new relations and the audit function. The legacy SQLite importer retains its original source contract. Database validation checks membership dates and compares current parcel dispositions with their latest audit events.

**Administration.** The Database page includes exact counts, table sizes, relationships, indexes, Alembic state and a Phase 2.3 empty state. Architecture and Data Dictionary expose the relationships and definitions in Learning Mode. Decisions and migrations run outside these read-only displays.

**Phase 2.3 handoff.** Build a staged, set-based county loader with transaction-bound publication. Reconcile source counts and hashes and measure WAL, index size and storage using representative full-width rows before production rollout. Same-day conflicting observations require explicit adjudication. Parcel retirement, subdivision and consolidation need separate evidence. Population, automatic matching, transaction integration and valuation are later-phase work.

## Verification

- Ruff formatting and lint passed. Strict mypy passed for all 51 checked source, dashboard and test files.
- All 49 tests passed in 106.99 seconds with the disposable PostgreSQL 17 instance and the local official sheriff PDFs. The populated migration test compared every column of every sheriff row across upgrade and downgrade. Integration tests exercised schema isolation, SQLite import, temporal backfills, status constraints, decision immutability, replacement through the normal sheriff publisher, enriched views, read-only dashboard queries and the Phase 2.1 analytical workflow.
- Direct Alembic downgrade and upgrade succeeded on a separate disposable browser database. The CLI returned a passing validation with zero issues. Edge rendered the Database, Architecture and Data Dictionary pages against the local read-only dashboard.
- The production image built and executed the database CLI with networking disabled. The typed history service imported with both Streamlit and DuckDB absent.
- The warm exact-PARID lookup through the current assessment view took 0.117 ms execution on 10,000 sparse test parcels. Membership occupied 1,146,880 bytes including indexes, projecting to approximately 67 MB per comparable county export. [Benchmark details and limitations](assessment-history-strategy.md)

Production data and schema were untouched. Apply the revision separately after taking a restorable backup.
