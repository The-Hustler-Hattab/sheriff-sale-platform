# County assessment ingestion

Run `uv run sheriff-pipeline assessments ingest --dry-run` to stage, validate and compare a full county export with the configured schema. The default input is the newest local current-resource archive. If none exists, the command uses WPRDC discovery and download. Use `--latest` to check the publisher, with conditional requests and archive reuse. The production command accepts CSV, gzip CSV and ZIP containing one CSV. DuckDB remains a local analytics dependency.

| Input | Example | Completeness evidence |
| --- | --- | --- |
| Current archived county release | `assessments ingest` | Verified SHA-256 and byte length, plus publisher size or independent count |
| Latest official file | `assessments ingest --latest` | Same checks after the catalog lookup |
| Selected local original | `assessments ingest --file PATH --expected-records N` | Supply the independently verified full row count. An intact official archive with its sidecar supplies its own evidence. |
| Registered original | `assessments ingest --source-id ID` | Saved path, hash, source identity and known row count. For a failed local source without a count, supply `--expected-records`. |

Unmanaged local originals are copied under the configured raw archive by SHA-256 before a write run. A dry run may write archive and report files locally. Its PostgreSQL writes are limited to temporary staging. There is no sample or limit switch on the ingestion command. An operator-supplied expected count must come from a full-source manifest or independent source reconciliation. Counting a possibly truncated file itself cannot establish completeness.

**Mapping.** The importer checks the entire verified 86-column header, rejects duplicates, missing fields and unexpected additions, and uses SQLAlchemy's source-name mapping for all 63 `AssessmentValues` business fields. PARID remains text. ASOFDATE dates the observation. TAXYEAR, SALEDATE and RECORDDATE retain their different meanings. Blank numeric fields stay NULL, fractional stories and monetary amounts retain decimal precision, and the combined heating/cooling description remains intact. The other 21 fields remain in the archived original. [Field-by-field mapping](assessment-database-architecture.md)

**Idempotency and recovery.** A successfully processed content hash can be reused without restaging. Different bytes produce a separate source attempt. An unchanged parcel gains one membership per new source. Failed processing rolls back parcel data and retains its diagnostic in a separate transaction. A process terminated abruptly can leave PROCESSING on the source row. Re-run the same verified file after its session lock releases. Check `assessments status`, then `assessments validate`. Structural, count, duplicate-PARID or same-day conflicts require source investigation.
