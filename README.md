# Allegheny County sheriff sale ingestion

The pipeline discovers county PDFs, archives the original bytes by SHA-256, and publishes validated sale snapshots to PostgreSQL. The [Sheriff’s Sales page](https://sheriffalleghenycounty.com/sheriffs-sales/) is the primary source. Historical backfill also uses the county’s [public WordPress media endpoint](https://sheriffalleghenycounty.com/wp-json/wp/v2/media?mime_type=application%2Fpdf) and selects the year from the auction date printed in each PDF.

## Property research

Open **Property research** on a listing or **Research tools** on a result or map popup for county records, GIS, directions, Street View, flood maps and real estate providers. Downloads include the same destinations and link types. The [operations guide](docs/property-research-links.md) covers development migration, authorized mappings and provider settings. The [coverage report](docs/property-research/coverage.md) includes measured availability, screenshots and sample exports.

## Investor benchmarks and downloads

The investor dashboard can display a versioned experimental residential market benchmark and historical error range beside published county records. Visitors can download all matches, the current page or a selection in Excel or CSV. This release populated the local development publication. The private Pipeline operations page manages experimental scoring and release.

[Development coverage and examples](docs/valuation/valuation-audit.md) · [Methodology and historical errors](docs/valuation/methodology.md) · [Download guide](docs/valuation/exports.md) · [Operator runbook and model replacement](docs/valuation/operations.md)

## PostgreSQL setup and SQLite migration

Install [uv](https://docs.astral.sh/uv/getting-started/installation/) and run `uv sync` from the project root. Set `POSTGRES_URL` to the existing PostgreSQL database and add `POSTGRES_SCHEMA=sheriff_sale_platform` to `.env`. Both settings are required for database operations. Environment variables take precedence over `.env`. Percent-encode reserved characters in the URL username and password.

The database name comes from the URL. The schema selects a namespace within that database and supports names with hyphens. Tables, views, sequences, and Alembic history use this namespace. The database role needs database CREATE permission if the schema is absent, or schema CREATE and USAGE to initialize an existing schema. A schema move requires ownership of the application tables and view in the source, plus permission to create objects in the destination. Use a direct PostgreSQL connection or a session-mode pooler for advisory locks.

For a fresh installation, check the configured database, initialize the schema, and preview the SQLite import.

```sh
uv run sheriff-pipeline db check
uv run sheriff-pipeline db status
uv run sheriff-pipeline db upgrade
uv run sheriff-pipeline db migrate-sqlite --dry-run
uv run sheriff-pipeline db migrate-sqlite
uv run sheriff-pipeline db validate
```

`uv run alembic upgrade head` is equivalent to `db upgrade`. Schema changes run explicitly, and ingestion checks the current Alembic revision at startup.

For an existing PostgreSQL installation, run `db check` to find candidate legacy schemas. Move the existing objects before initializing an empty destination. Substitute the actual legacy schema name for `public` if needed.

```sh
uv run sheriff-pipeline db migrate-schema --from-schema public --dry-run
uv run sheriff-pipeline db migrate-schema --from-schema public
uv run sheriff-pipeline db upgrade
uv run sheriff-pipeline db validate
```

The preview reports object and sequence collisions before making changes. A successful move retains the original tables, indexes, identity sequences, view, and Alembic revision. It verifies the catalog identities, row counts, and current-sale view before committing. If the old schema contains unrelated objects, they stay in place.

The import reads `$SHERIFF_DATA_DIR/sheriff-sales.sqlite3` by default. Use `--source <path>` to select a different file. Finish any outstanding SQLite ingestion before taking the final migration snapshot. Keep the archived PDFs in the same data directory so the stored relative paths still resolve.

A dry run reports rows it would insert, rows already present, and conflicts. Resolve conflicts before importing. The real import preserves IDs, timestamps, status labels, hashes, monetary values, history, and quarantine. It verifies every imported row and its current-view membership before committing. Exact matches are skipped on a retry. The SQLite file stays available for reference.

Migration reports are saved under `reports/migration-*.json` within the data directory. `db validate` checks PostgreSQL relationships and the current-sales view. The top-level `validate` command also checks published originals on disk and reports outstanding quarantine findings. The [data dictionary](docs/database-schema.md) describes the underlying tables.

## Ingestion commands

```sh
uv run sheriff-pipeline discover
uv run sheriff-pipeline download
uv run sheriff-pipeline ingest
uv run sheriff-pipeline backfill --year 2025
uv run sheriff-pipeline parse --file /data/example.pdf
uv run sheriff-pipeline reprocess --document-id 123
uv run sheriff-pipeline validate
uv run sheriff-pipeline profile
```

`discover` and `parse` can run without a database connection. `download` archives the original and records its date and page count. `ingest` refreshes official links and processes archived revisions. `reprocess` verifies and reads the stored PDF by document ID. Use `uv run playwright install chromium` for rendered discovery. Tesseract handles image-only pages when it is on PATH.

Shared flags such as `--data-dir`, `--archive`, `--browser always` and `--no-ocr` go before the command.

| Environment variable | Default | Purpose |
| --- | --- | --- |
| `POSTGRES_URL` | required for database operations | Synchronous PostgreSQL connection string |
| `POSTGRES_SCHEMA` | required for database operations | Application namespace inside the configured PostgreSQL database |
| `SHERIFF_DATA_DIR` | `data` locally and `/data` in Kubernetes | Originals, reports, and the default legacy input path |
| `SHERIFF_INCLUDE_ARCHIVE` | `false` locally and `true` in Kubernetes | Include the public media archive during normal discovery |
| `SHERIFF_BROWSER` | `auto` | Use Chromium when static discovery finds no links, or set `always` or `never` |
| `SHERIFF_OCR` | `true` | Enable Tesseract for image-only pages |
| `SHERIFF_AUCTION_DATES` | empty | Comma-separated `YYYY-MM-DD` dates for additional runs |

Originals live under `raw/sheriff-sales/YYYY/MM/<document-type>/<sha256>.pdf`. Undated originals are available under `_undated`. The `current_sale_records` view exposes published snapshots. Full county reports publish by auction date and document type. Supplemental reports keep separate revisions by source URL. Failed revisions leave the prior snapshot available. Inactive sales that lack property details in the source remain visible with a warning.

The parser checks printed page sequences and summary totals when available. Reports are written to stdout and saved under `reports/`. Insert and update counts refer to sale identifiers newly published or carried forward. Peak memory is the sampled aggregate RSS of the process and its subprocesses.

## Data quality and profiling

A CountySuite sale with blank address, municipality and parcel cells can publish when the parser verifies the native PDF headings, cell borders and absence of source marks. The sale keeps its case number, bid and status. It has zero property rows and is ineligible for property enrichment or valuation. The warning preserves the original record text, page and PDF bounding box. An unreadable or unfamiliar layout still blocks publication.

A reparse of the same PDF must retain previously extracted sales and property identifiers. A new revision may omit previously published property details when the source cells are verified blank. Failed attempts leave the published snapshot and deliberately retain unresolved findings. Repeated findings reuse the open entry. A completed successful attempt resolves findings that no longer apply.

Use `uv run sheriff-pipeline profile` to write a read-only JSON report to `reports/profile-*.json` under the configured data directory. The historical metrics cover all stored sale snapshots, including the published subset. The current metrics come from the current-sales view. The report also lists the count of noncurrent sales, document outcomes, and open and resolved findings. Property-level address and parcel counts cover existing property rows. Sales without a property row are counted separately.

## Local administration dashboard

Install the optional `admin` dependency group and launch on localhost.

```powershell
uv sync --group admin
uv run --group admin streamlit run admin/app.py --server.address 127.0.0.1
```

On Windows, `.\admin\start.ps1` wraps the launch command. The dashboard uses your existing PostgreSQL and data directory settings. The pages cover Overview, Pipeline, Documents, Sales, Properties, Quarantine, Data Quality, Database, Architecture and Lineage, Documentation, and Settings.

Start in Database to inspect connectivity and the Alembic revision. Use Pipeline for explicit command execution and monitoring. Open Documents to compare a local PDF page with extracted rows, and follow a sale or finding's document link to investigate its source. Learning Mode expands additional context and CLI references. The Documentation page includes the My First Ingestion walkthrough and glossary.

The app binds to localhost and requires confirmation for database-writing operations. It keeps local job state and redacted logs under the configured data directory. Only files inside that directory can be previewed. The admin dependencies and dashboard stay out of the production batch image and Kubernetes manifests. For cache controls, verification and troubleshooting, see the [administration dashboard guide](docs/admin-dashboard.md).

## County property assessment analysis

Run the WPRDC discovery and profiling workflow from the repository root. The default development environment includes DuckDB. Production batch builds exclude the analytics and dashboard dependency groups.

```powershell
uv run sheriff-pipeline assessments discover
uv run sheriff-pipeline assessments download
uv run sheriff-pipeline assessments inspect
uv run sheriff-pipeline assessments profile
uv run sheriff-pipeline assessments analyze-parcels
uv run sheriff-pipeline assessments match-preview
uv run sheriff-pipeline assessments report
uv run sheriff-pipeline assessments analyze
```

`analyze` runs the complete workflow. Sheriff comparisons use one read-only PostgreSQL transaction. The independent county operations also work without PostgreSQL. Use `--file` to select an existing CSV, gzip, or a ZIP with one CSV member. Use `download --resource-id` or `download --year` to select a discovered historical file explicitly. Run `--help` on each command for available parameters. Shared flags such as `--data-dir` go before `assessments`.

Raw originals, derived DuckDB data, and reports are stored separately under `SHERIFF_DATA_DIR`. Each report run has its own directory and identifies the dataset by SHA-256. `SHERIFF_ASSESSMENT_RESOURCE_ID`, `SHERIFF_ASSESSMENT_TIMEOUT`, `SHERIFF_ASSESSMENT_RETRIES`, `SHERIFF_ASSESSMENT_MEMORY_MB` and `SHERIFF_ASSESSMENT_THREADS` are optional settings. Default analysis caps DuckDB at 768 MB with two threads. Keep the local report directory private because match evidence can contain individual property information.

In Streamlit, open **Property Assessments** to discover and archive sources, browse raw records, inspect definitions and quality, compare parcel candidates, or download reports. Review the [Phase 2.1 findings](docs/assessment-phase-2-1-summary.md), [official source analysis](docs/assessment-data-sources.md), and [Phase 2.2 database proposal](docs/assessment-database-proposal.md).

## Kubernetes

Build the image from `Dockerfile` and set the image references in `k8s/ingestion.yaml` and `k8s/database-upgrade.yaml`. The manifests read `POSTGRES_URL` from the `sheriff-sale-postgres` Secret and `POSTGRES_SCHEMA` from the `sheriff-sale-ingestion` ConfigMap. Run the separate database upgrade Job before starting ingestion. The ingestion PVC stores originals and reports.

The main CronJob runs at 5:00 a.m. `America/New_York`. For extra auction-day runs, set `SHERIFF_AUCTION_DATES` in the ConfigMap, adjust the second schedule, and set `suspend: false` on that CronJob.

## Tests

Set `TEST_POSTGRES_URL` in the shell to a disposable PostgreSQL database for database integration tests. The test role needs permission to create schemas there. The tests create isolated schemas and reject a test URL pointing at the same database as `POSTGRES_URL`.

Set `SHERIFF_TEST_NETWORK=1` to fetch the official integration PDFs or set `SHERIFF_TEST_PDF_DIR` to a directory containing `jan27.pdf`, `jan25.pdf`, `jan26.pdf`, `feb26.pdf`, and `dec26-results.pdf`. The provided December listing URL returned HTTP 404 during Phase 1 verification. The suite uses the county’s December results for December coverage.

```sh
uv run ruff format .
uv run ruff check .
uv run mypy --strict src tests
uv run pytest
```

## County assessment database

Phase 2.2 adds county identities, assessment history, parcel decisions and read-only administrative views. To install, confirm the target with `uv run sheriff-pipeline db check`, record `db status`, run `uv run sheriff-pipeline db upgrade`, then run `uv run sheriff-pipeline db status` and `uv run sheriff-pipeline db validate`. Empty assessment tables are expected until Phase 2.3.

[Phase 2.2 implementation report](docs/assessment-phase-2-2-summary.md) | [Migration and rollback](docs/assessment-migration-guide.md) · [Architecture and field mappings](docs/assessment-database-architecture.md) · [Assessment history](docs/assessment-history-strategy.md) · [Parcel audit lifecycle](docs/parcel-matching-data-model.md)


## Populate and browse county assessments

Upgrade to `0004_enrichment`, preview the archived source, ingest and validate it, then preview and persist matching decisions. The production CLI uses streaming CSV, PostgreSQL COPY and set-based temporal merges. Local analytics and dashboard dependencies remain optional. Open **Enriched Sheriff Properties** for cards, filters, historical snapshots, parcel details and source lineage.

```powershell
uv run sheriff-pipeline db upgrade
uv run sheriff-pipeline assessments ingest --dry-run
uv run sheriff-pipeline assessments ingest
uv run sheriff-pipeline assessments validate
uv run sheriff-pipeline assessments match --dry-run
uv run sheriff-pipeline assessments match
uv run sheriff-pipeline assessments enrichment-report
```

[Phase 2.3 and 2.4 implementation report](docs/assessment-phase-2-3-2-4-summary.md) | [Production runbook and scheduling](docs/assessment-enrichment-operations.md) | [Bulk benchmark](docs/assessment-bulk-loading.md) | [Matching rules](docs/production-parcel-matching.md) | [Explorer, screenshot and coverage](docs/property-enrichment.md)

[Phase 2.5 parcel rule comparison, measured results and manual review](docs/parcel-rule-comparison.md). Generate the local read-only evidence with `uv run sheriff-pipeline assessments compare-rules`.

[Phase 2.6 extended parcel investigation and quality report](docs/extended-parcel-investigation.md) includes the read-only preview commands, audited baseline and review workflow for extended IDs, shared addresses and vacant land.


## Historical property transactions

Use the Historical Transactions page in the local dashboard or run the commands below from the repository root. The default assessments dependency group supplies DuckDB. The dashboard additionally uses the admin group. The combined release drives the county profile. PostgreSQL comparisons stream from one read-only snapshot. The CLI returns the path to each result.

```powershell
uv run sheriff-pipeline transactions discover
uv run sheriff-pipeline transactions download
uv run sheriff-pipeline transactions inspect
uv run sheriff-pipeline transactions profile --year 2025
uv run sheriff-pipeline transactions analyze-validity
uv run sheriff-pipeline transactions match-preview
uv run sheriff-pipeline transactions analyze
uv run sheriff-pipeline transactions report
```

Use `--file` for a local sales CSV and `--skip-db` for county-only analysis. Put global flags such as `--data-dir` before `transactions`. To refresh an existing archive, run `download`, then `analyze`. The analysis reuses downloaded bytes and checks their SHA-256. For a frozen database comparison, supply the evidence directory created by the measured run. The standalone 2017 assessment coverage trial runs when that county archive is present.

```powershell
uv run sheriff-pipeline --data-dir ".\data" transactions analyze --file "C:\Data\sales.csv" --skip-db
uv run sheriff-pipeline assessments download --resource-id 2514a4e4-5842-4dca-aff6-099bcd68482c
uv run sheriff-pipeline transactions analyze --evidence ".\data\derived\transactions\20261214T002205Z-77932f94\evidence"
uv run --group admin streamlit run admin/app.py
```

The local raw and derived trees contain private row-level evidence. Versioned aggregate reports are under `SHERIFF_DATA_DIR/reports/transactions`. A later-area proxy cannot establish historical square footage. The measured strict sheriff sample was zero. [Phase 3.1 results and documentation](docs/transaction-phase-3-1-summary.md)


## Permanent transaction architecture

Revision `0005_transactions` adds source releases, source observations, canonical deed events, parcel relationships and classification history. Phase 3.3 adds streaming COPY ingestion and forward revision `0006_transaction_ingestion`; production upgrades and ingestion remain explicit operator actions. See [architecture](docs/transaction-database-architecture.md), [ingestion](docs/transaction-ingestion.md), [operations and exact commands](docs/transaction-ingestion-operations.md), and [measured Phase 3.3 results](docs/transaction-phase-3-3-summary.md).

```powershell
uv run sheriff-pipeline db upgrade
uv run sheriff-pipeline transactions ingest --dry-run
uv run sheriff-pipeline transactions ingest
uv run sheriff-pipeline transactions status
uv run sheriff-pipeline transactions validate
uv run sheriff-pipeline transactions ingestion-report
```

Production ingestion needs neither DuckDB nor Streamlit. The existing dashboard exposes confirmed background ingestion jobs, reports, event filters and property transaction history. Local-file publication requires an independent `--expected-records` count. Annual overlap does not supersede the combined source, and shared deed prices are never allocated to individual parcels.

Phase 3.4 adds `uv run sheriff-pipeline transactions market-preview`: a single-snapshot read-only audit and local eligibility proposal. It changes no production records or schema. Use `--evidence <completed-market-report-directory>` to replay hash-verified evidence offline. Historical Transactions includes a read-only report viewer with aggregate transitions and private exception samples. See [criteria, evidence and report definitions](docs/transaction-market-validation.md) and [measured production findings](docs/transaction-phase-3-4-summary.md).

Phase 3.5 adds `uv run sheriff-pipeline transactions adjust-prices --evidence <completed-market-report-directory>` using archived official FHFA Pittsburgh and BLS Northeast/Middle Atlantic indexes. It preserves nominal prices and frozen eligibility, reports coverage gaps, and separately reapplies D610 listing cutoffs. Historical Transactions includes completed reports and explicit background runs. See [methods and exact fresh/offline commands](docs/transaction-price-adjustment.md) and [measured results](docs/transaction-phase-3-5-summary.md).

Phase 3.1B adds `transactions capstone-backfill` for local assessment-only, listing-only and combined D610 comparisons using frozen Phase 3.5 prices. It verifies the baseline, preserves missing index values, compares latest-sale selection and assessment-age limits, and exports de-identified samples with source lineage. See [actual sample counts, source findings and replay commands](docs/transaction-phase-3-1b.md).

The D610 research analysis uses `transactions research-analysis` for the preselected five-year nominal-price OLS, diagnostics and matched sensitivity analyses. See [method and offline command](docs/d610-research-analysis.md).

Phase 4.3 builds a separate countywide residential event dataset, documented-listing valuation targets and parcel-disjoint sheriff holdout. Historical observation dates and provable source availability are reported separately. See [countywide construction, vintage limitations and replay commands](docs/countywide-residential-dataset.md).

Phases 4.4–4.5 fit the prespecified retrospective area-only FHFA model and evaluate parcel-disjoint countywide and sheriff-linked holdouts. See [results, diagnostic limitations and replay](docs/countywide-regression.md). This is not a leakage-verified forecast or a deployed valuation model.

Phase 4.6 separately fits the latest-sale-first sheriff sample and an exploratory clustered interaction with a geography/year/size-overlap county comparison. See [comparative results and limitations](docs/comparative-residential-regression.md).

## Public property research application

The independent Nuxt web application and FastAPI read service are under `apps/web` and `src/sheriff_public`. The public publication schema and deployment templates are under `deploy/public-platform`. See the [local and production runbook](docs/public-platform/operations.md), [field availability](docs/public-platform/data-availability.md) and [verification results](docs/public-platform/progress.md).
