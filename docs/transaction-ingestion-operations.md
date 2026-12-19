# Transaction ingestion operations

## Production sequence (operator execution)

Implementation verification used disposable PostgreSQL only. Production remains
untouched. Revision `0005_transactions` is unchanged; the new forward migration is
`0006_transaction_ingestion`. Review its source precedence fields, signature index
and current-decision/market view changes before upgrading.

From the repository root, with the existing configured environment:

```powershell
uv run sheriff-pipeline db status
uv run sheriff-pipeline db upgrade
uv run sheriff-pipeline transactions ingest --dry-run
uv run sheriff-pipeline transactions ingest
uv run sheriff-pipeline transactions status
uv run sheriff-pipeline transactions validate
uv run sheriff-pipeline transactions ingestion-report
```

The default source is the existing archived combined dataset. To select the exact
benchmarked bytes explicitly:

```powershell
uv run sheriff-pipeline transactions ingest --file data/raw/transactions/combined/fd54fad552fb582e19b4c13f16d35877acea67193d56062064861a2d1340fbd9/transactions.csv --dry-run
uv run sheriff-pipeline transactions ingest --file data/raw/transactions/combined/fd54fad552fb582e19b4c13f16d35877acea67193d56062064861a2d1340fbd9/transactions.csv
```

Global flags precede the command: `sheriff-pipeline --data-dir data transactions ...`.
The CLI prints the saved report path. All Phase 3.1 transaction commands remain
available. `transactions download` explicitly refreshes the official archive;
routine ingest reuses existing bytes.

## Updates, retries and failures

After reviewing a newly archived complete release, repeat preview → ingest →
validate. Known successful hashes return idempotently. For a failed registered
source use `transactions ingest --source-id ID`; a failed local source also needs
its independent `--expected-records N`. A parse/count/COPY/reconciliation failure
cannot replace previously committed business data. Source diagnostics contain
sanitized failure classes; local job logs retain stage counters. Abrupt process
termination can leave a PROCESSING source; PostgreSQL rolls back its transaction,
releases the connection lock, and a retry resumes from the immutable original.

Do not manually change source hashes or original observations. Archive corruption
requires restoring the original bytes or selecting a newly archived version. Do
not run simultaneous jobs against the same schema; the existing advisory lock
rejects competing ingestions and migrations. Temporary staging is connection-local.

## Validation and inventory

Status reports source versions, publication times, source hashes, coverage,
observation/event/relationship counts, distinct county properties, unresolved
relationships and identifiers, multiparcel events, classifications and storage.
Validation adds source-count, lineage, publication, parcel, allocation and duplicate
checks. Genuine failures produce a nonzero CLI exit. Provisional identities and
unmatched historical parcels are expected uncertainty, not structural corruption.
Database foreign keys additionally enforce source/event/property references.

Reports are timestamped JSON under `data/reports/transactions/ingestion/`. They
include generation time, source observation time, hash and rule version for ingestion
runs. The report command locates the latest ingestion report; status and validation
produce separate reports rather than overwriting ingestion evidence.

## Administration dashboard

Historical Transactions contains archived-source selection, completeness count,
preview, ingestion, status, validation and saved-report controls. Existing job
management prevents duplicate starts on reruns and requires explicit confirmation
for ingestion writes. The Jobs page shows actual stage logs, counters and process
resources; there are no invented completion percentages.

The PostgreSQL explorer uses a submit form with full PARID, source address,
municipality, ZIP, sale dates, exact decimal price bounds, eligibility, instrument,
multiparcel and unresolved filters. Results contain 50 events per page. Evidence
panels show at most 100 observations, parcel links or decisions for the selected
event. Enriched property details include up to 100 events for the exact linked
PARID. All exploration is read-only and has a statement timeout. Whole-deed amounts
are labeled explicitly; current assessments are not presented as historical facts.
