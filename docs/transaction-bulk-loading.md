# Transaction bulk loading

The production path uses Python's streaming CSV reader, existing archive and
compression helpers, the assessment pipeline's typed COPY adapter, and PostgreSQL
temporary tables. It requires neither Pandas, DuckDB nor Streamlit. DuckDB remains
available for the preserved Phase 3.1 analytics and parity checks; no new production
dependency or distributed infrastructure is required.

The default COPY batch contains 5,000 rows (`--batch-size`, range 1–50,000).
Only the current batch and its CSV buffer reside in Python memory. Whole-release
grouping, deduplication, classification and joins run in PostgreSQL. Source rows
and canonical events are inserted using set-based SQL, not per-record ORM calls.
PostgreSQL enforces foreign keys and indexes during insertion.

## Temporary planning and dry runs

Dry runs create empty session-local temporary tables and indexes, commit their
definitions, then enforce `SET TRANSACTION READ ONLY`. COPY, reconciliation and
classification modify only those temporary tables. PostgreSQL prohibits creating
the tables inside the read-only transaction, which is why creation is separate.
Planning never allocates persistent identity sequence values. Rollback and explicit
temporary-table cleanup leave persistent business rows and source registrations
unchanged. Schema advisory locking makes the comparison coherent with application
ingestions. Autovacuum and other sessions can independently change storage counters.

Write runs use ON COMMIT DROP temporary tables. PostgreSQL temporary relation
footprint is reported separately from local decompression disk usage. Sort/hash
spill can require additional server temporary space. Database-size deltas are
observations, not isolated per-process storage accounting; background maintenance
can change them.

## Measurements

Reports include parsing, COPY, reconciliation, classification planning, event and
observation persistence, parcel matching, classification persistence, publication,
total elapsed time and rows/second. RSS is sampled every 50ms through all phases;
it describes the Python application process, not PostgreSQL. The separate per-batch
RSS field remains useful for the streaming phase. Relation totals include TOAST
and indexes; index bytes are also reported separately and must not be added again.

See [the measured Phase 3.3 summary](transaction-phase-3-3-summary.md). The local
benchmark is not a remote-VM capacity guarantee. Keep the initial 256Mi request /
1Gi limit and 250m request / 2-core limit as deployment planning targets until the
actual remote PostgreSQL and VM are measured. PostgreSQL needs separate disk and
memory capacity for staging, indexes, WAL and transaction publication. No Kubernetes
deployment is included in this phase.
