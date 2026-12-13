# Assessment storage and execution costs

Measured on the December 12, 2026 run for SHA-256 `fbfca59d40e612f626fcec52f7f292a7d271efccf3a2bf562b1b67b04d18b457`.

| Measurement | Observed |
| --- | ---: |
| Original CSV | 435,386,690 bytes (415.2 MiB) |
| Disk-backed DuckDB copy | 93,597,696 bytes (89.3 MiB) |
| Combined original and derived copy | 528,984,386 bytes (504.5 MiB), before reports |
| Original HTTP download | 4.30 seconds on this connection |
| Initial DuckDB build | about 13.14 seconds |
| Complete analysis of the archived export and configured PostgreSQL | 155.28 seconds, excluding conditional HTTP source check and initial build |
| Peak sampled process RSS | 346,927,104 bytes (330.9 MiB) |
| Peak observed DuckDB spill on the measured analysis | 0 bytes, sampled every 100 ms |

The process read the CSV as text, stored a compressed analytical copy, and used exact SQL aggregates and set-based joins. DuckDB’s resource limit was 768 MB and the thread limit was two. The report measures process RSS and temporary spill, which can miss transients between samples. Raw downloads use atomic staging and may temporarily need space for a second original. Allow about **1.1 GB** free to stage the next similar CSV and retain one analytical copy, plus capacity for reported spills and local CSV evidence. Each changed monthly raw export of the same size would add about **5.22 GB per year**. Retaining all analytical copies would add about **1.12 GB/year**. Actual growth depends on hash changes and retention.

## PostgreSQL estimate

The measured mean payload is about **487 UTF-8 characters per row** after CSV tokenization. Allow around 100–200 additional bytes per row for heap tuple alignment, varlena storage, null bitmap, and page slack, plus fixed overhead and indexes. A broad estimate is **0.40–0.65 GB per full snapshot** with a parcel key and modest query indexes. This is a planning range rather than a PostgreSQL load measurement. Full monthly copies would imply roughly **4.8–7.8 GB per year** before WAL, replicas, and backups. A normalized projection of a few thousand approved sheriff parcels is expected to take tens of MB with indexes and history, depending on field set, refresh and retention.

Polars' lazy scanning and typed columnar expressions are viable for a CSV-only profile. DuckDB supports direct CSV and compressed input, disk-backed SQL, reusable exact counts, groupings, spill, stable pagination and parcel joins with one engine. This workflow used DuckDB. No comparative Polars benchmark was run. The source CSV, hash, scope, parameters and versioned reports reproduce the analytical copy.
