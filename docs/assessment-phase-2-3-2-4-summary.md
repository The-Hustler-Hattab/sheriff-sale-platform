# County ingestion and enrichment implementation report

The pipeline now streams archived county assessments into the configured PostgreSQL schema, preserves dated changes and memberships, and links sheriff occurrences to county parcels with audited evidence. Revision `0004_enrichment` extends the installed `0003_assessment_architecture` revision. Development and verification used disposable PostgreSQL. Applying the migration, loading county data and running production matching remain operator actions.

## Measured results

| Measurement | Result |
| --- | ---: |
| November 30, 2026 original CSV | 435,386,690 bytes |
| Canonical parcels, assessment versions and memberships after first load | 584,996 each |
| Windows application, first load into disposable PostgreSQL 17 | 192.39 s, 3,041 rows/s |
| Production container, first load, application capped at two CPUs and 2 GiB | 217.24 s, 2,693 rows/s |
| Production container staging / merge / publication | 119.63 / 97.56 / 0.047 s |
| Peak sampled production application RSS | 165,470,208 bytes |
| Temporary PostgreSQL relations measured before commit | 357,130,240 bytes |
| Local extraction space on this uncompressed input | 0 bytes |
| Growth in permanent assessment relations and indexes | 566,697,984 bytes |
| Full repeat comparison in production image | 584,996 unchanged, zero inserts, zero updates |

The archived file's SHA-256 was `fbfca59d40e612f626fcec52f7f292a7d271efccf3a2bf562b1b67b04d18b457`. These measurements use the local test network. Application RSS excludes PostgreSQL memory. Temporary relation sizes exclude transient sort spill. Production network latency, remote disk throughput, WAL, backups and workload contention were outside the benchmark. [Processing and measurement details](assessment-bulk-loading.md)

The January 2027 official listing fixture supplied 392 sale records and 419 sheriff property rows. Across the full listing, 403 occurrences had candidates and 283 were approved. For its 400 upcoming active properties, there were 384 candidates (96%), 270 normalized approvals (67.5%) and 130 unresolved occurrences. Of those unresolved, five were ambiguous, three unmatched and 122 required review. No ZIP disagreements occurred in this fixture. In the upcoming population, 106 had address conflicts and four had municipality conflicts. A property can have more than one conflict.

Of the 269 approved residential properties, all had bedroom count, living area and year built. There were 268 with full-bath data, 266 with half-bath data and 265 with complete core attributes. Coverage on the user's production sheriff history will depend on its published documents. [Coverage definitions and explorer screenshot](property-enrichment.md)

## Implementation inventory

| Area | New files | Modified files |
| --- | --- | --- |
| Production assessment services, under `src/sheriff_pipeline/assessments/` | `csv_layout.py`, `identifiers.py`, `ingestion.py`, `enrichment.py`, `operations.py` | `analysis.py`, `matching.py`, `commands.py`, `decisions.py`, `models.py` |
| Schema and migration management | `src/sheriff_pipeline/migrations/versions/0004_enrichment.py` | `src/sheriff_pipeline/postgres.py`, `src/sheriff_pipeline/schema_move.py` |
| Local administration | `admin/pages/enriched.py` | `admin/app.py`, `admin/jobs.py`, `admin/pages/assessments.py` |
| Regression tests | `tests/test_assessment_ingestion.py` | `tests/test_postgres.py` |
| Documentation | This report, the implementation plan, the ingestion, bulk-loading, matching, enrichment and operations guides, and the explorer screenshot under `docs/images/` | `README.md`, `docs/database-schema.md` |

The production ingestion services use the 63 source-mapped attributes of the existing typed assessment contract, including decimal financial columns and fractional stories. PARID and ASOFDATE supply identity and observed date. The remaining 21 original columns remain archived. [Field mapping and PostgreSQL types](assessment-database-architecture.md)

## Verification and rollout

Ruff formatting and linting passed. Strict mypy passed across 59 source, admin and test files. The final pytest run passed all 55 tests in 110.17 seconds using disposable PostgreSQL for integration coverage.

The tests cover first publication, local completeness checks, invalid files, failed transactions, lock exclusion, disappearance and return, temporal backfills against the single-property reference, idempotent matching, stale evidence, manual decisions, reports and database-backed browser filters. The production image executed ingestion and matching with PostgreSQL COPY, SQLAlchemy and psycopg2. Edge verification exercised the populated cards, table, property detail, PDF provenance, persisted review and required write confirmation.

Use `assessments ingest`, `status`, `validate`, `match`, `match-status` and `enrichment-report` under the existing CLI. Ingestion and matching support `--dry-run`. Manual approval and correction remain outside the dashboard. The loader accepts the verified county layout and stops on incompatible historical files. Government-type and ward normalization is conservative, and the matching workflow sends substantive location disagreements to review. [Exact production commands and scheduling](assessment-enrichment-operations.md)
