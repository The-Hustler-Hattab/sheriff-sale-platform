# PostgreSQL bulk loading

```mermaid
flowchart LR
  A[Verified archived export] --> B[Normalize a bounded batch]
  B --> C[PostgreSQL COPY into temporary staging]
  C --> D[Validate count, date, keys and file hash]
  D --> E[Compare staged hashes with dated versions]
  E --> F[Merge identities, intervals and membership]
  F --> G[Reconcile every staged fingerprint]
  G --> H[Commit eligible publication]
```

The ingest command holds the existing schema-specific advisory lock across registration and publication. Registration commits a PROCESSING attempt independently. One subsequent transaction owns the temporary tables, interval changes, source membership and publication. Readers continue seeing the prior committed snapshot. The publication service also takes its existing transaction-level publication lock. A failed merge rolls back, then records FAILED separately.

Python's CSV reader validates record width and maps source types in bounded batches. The default is 4,000 rows per COPY stream. Set `--batch-size N` to tune the client. County rows pass through the same typed values and SHA-256 implementation as the single-property reference. PostgreSQL joins compute inserts and updates in sets and generate identity keys. The reconciliation joins every staged PARID, membership and hash against the version covering that observation date.

**Historical backfills.** Inserting a different value between two unchanged observations closes the earlier interval and restores its value at the next witnessed date. If the next version already has the new hash, its start moves earlier. A conflicting same-day observation aborts. A backfill can update historical intervals while the newer successful source remains published. Missing parcels retain their identities. The published view requires actual membership in the selected file. [History examples](assessment-history-strategy.md)

**Measured benchmark.** The archived November 30, 2026 export contained 584,996 rows in 435,386,690 bytes. A Windows application process loading disposable PostgreSQL 17 staged it in 89.25 s, merged it in 103.09 s and published in 0.047 s. Total elapsed time was 192.39 s, or 3,041 rows/s. Sampled client RSS reached 149,749,760 bytes. PostgreSQL assessment tables and indexes grew by 566,607,872 bytes. The staging relation alone used 288,563,200 bytes. This uncompressed CSV needed zero local extraction bytes. PostgreSQL sort spill, WAL, backups and database-server RSS are outside those measurements.

A production-container dry run on the same populated database compared all 584,996 records in 120.98 s. It found zero inserts and zero updates and measured zero permanent assessment-relation growth. Host filesystem sharing, network latency, hardware, indexes and the proportion of changed rows affect deployment times. Reserve headroom for the archive, temporal indexes, WAL and temporary relations. The report includes local extraction bytes, temporary-relation size, process RSS samples and phase timings.

## Production image verification

A second fresh load ran inside the production image with a two-CPU quota and a 2 GiB application-container memory limit. PostgreSQL ran separately. It published all 584,996 rows in 217.24 seconds (2,693 rows/s). Staging took 119.63 seconds, the temporal merge and reconciliation 97.56 seconds, and publication 0.047 seconds. Sampled client RSS peaked at 165,470,208 bytes (157.8 MiB). The staging relation used 288,432,128 bytes and the ingestion temporary relations together used 357,130,240 bytes at measurement time. Permanent relation growth was 566,697,984 bytes (540.4 MiB). Validation found 584,996 canonical identities, published assessments, assessment versions and memberships, with zero issues. Compressed-source extraction, WAL archives, PostgreSQL process memory and transient query spill require separate capacity planning.
