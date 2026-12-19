# Historical transaction ingestion

Phase 3.3 loads complete county transaction releases into the Phase 3.2 tables.
It preserves original observations and reconciles canonical deed events without
allocating shared deed consideration to parcels. Production writes are explicit
operator actions. The implementation does not run migrations automatically.

```mermaid
flowchart LR
  A[Hash-verified archive] --> B[Typed streaming parser]
  B --> C[PostgreSQL COPY temporary staging]
  C --> D[Full-source identity reconciliation]
  D --> E[Exact county PARID links]
  E --> F[Provisional classification history]
  F --> G[Count and relationship checks]
  G --> H[Atomic publication]
  G --> I[Rollback on failure]
```

## Selecting a source

`transactions ingest` reuses the archived combined release selected by the
existing WPRDC service. `--year 2025` selects one official annual release.
`--file <path>` selects an archived or local CSV, gzip, or single-CSV ZIP.
`--source-id <id>` verifies the registered file hash before retrying it.
These selectors are mutually exclusive. They never concatenate releases.

Official archives are checked against their SHA-256 and byte count. When available,
download-time `validation.json` supplies the directly checked DataStore row count;
this takes precedence over stale catalog estimates. An explicit expected count
must agree with archived count evidence. Local publication requires
`--expected-records N` from an independently established complete-source count.
The file is retained under `raw/transactions/local/<sha256>/` before processing.
Dry runs may inspect a local file without that independent publication count.

## Evidence and types

Every CSV record retains its ordinal, business fingerprint, original fields,
parsed fields and findings. Business fingerprints exclude the reload-only CKAN
`_id`; raw `_id` remains in the observation evidence. Supported address, school,
municipality and ZIP fields remain in `original_fields`. Unexpected columns are
rejected for dictionary review, including owner/defendant names.

PARIDs and book/page references remain text. Prices use `Decimal` and PostgreSQL
`numeric(18,2)`. Sub-cent, nonfinite and overflowing values are retained raw,
with an explicit finding and a NULL parsed amount; they are never rounded into
apparently valid prices. ISO calendar dates use `date`; invalid dates remain raw
with findings. System timestamps are timezone-aware. Blank and zero are distinct.

## Publication

A schema advisory lock serializes ingestion with the existing application writes
and migrations. Source registration commits a PROCESSING state. Staging, events,
observations, parcels, classifications and publication then share one transaction.
All rows must reconcile before commit. Failure rolls back business changes and
records a sanitized FAILED source state in a separate transaction. Retrying the
same hash reuses its source registration. A successfully processed identical source
returns immediately without inserting any further evidence.

The current source is selected per event: combined releases outrank annual
releases, which outrank local files. Within a scope, publisher modification time
(or retrieval time if unavailable) selects the newest version. Older observations
are retained but cannot replace a higher-priority version. Disappearing source rows
do not delete historical events or parcel relationships. There is no destructive
"replace all events" step.

See [reconciliation](transaction-reconciliation.md),
[bulk loading](transaction-bulk-loading.md), and
[operations](transaction-ingestion-operations.md).
