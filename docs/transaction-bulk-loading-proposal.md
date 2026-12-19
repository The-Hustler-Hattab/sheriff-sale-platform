# Phase 3.3 bulk loading proposal

Stream validated immutable files into staging through PostgreSQL COPY, with a bounded memory budget. Validate row widths, source SHA-256, source/ordinal uniqueness, decimal precision and JSON business-field policy before persistence. Register source releases idempotently by resource and hash. Preserve both annual and combined observations.

Use a source-specific lock and a transactional publication boundary. Reconcile processed, rejected and source counts before marking a release processed and publishing it. Recover interrupted loads by checking the immutable hash and existing ordinals. Stage uncertain event candidates and preserve conflicts rather than selecting a convenient match. Assign event IDs only after corroborating deed, dates, instrument, consideration and full parcel membership.

Keep source rows and classification decisions append-only through restricted role privileges and validated services. An event projection change, its lineage, parcel changes and new eligibility decision must commit together. Publication selection and corrected-event audit policies require implementation in Phase 3.3. Do not allocate shared deed prices automatically.

Benchmark COPY, index maintenance, WAL, storage and review lookups on representative data before selecting batch sizes. The architecture includes no partitions or extensions. A million-row benchmark of sparse synthetic source rows provides a baseline only. Wide original JSON, corrections, classifications and indexes must be budgeted separately.


## Measured disposable benchmark

On December 14, 2026, PostgreSQL 17.12 loaded 1,000,000 synthetic source observations in 33.745 seconds using INSERT SELECT. The table and its indexes occupied 390,307,840 bytes. Each row contained a source ordinal, 64-character fingerprint, 16-character parcel string, small original-fields JSON and an empty findings array. Most normalized optional fields were null.

A source_id/ordinal lookup used the unique B-tree index, returned one row in 0.060 ms execution time, and required 1.708 ms planning. The plan reported four shared hits and three reads. This is a single lookup measurement. It does not measure concurrent COPY throughput, wide county JSON, write-ahead log growth or production storage overhead. The fixture used a separate disposable database.
