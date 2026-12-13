# Phase 2.2 database proposal

Keep complete county originals on local or object storage by SHA-256. Publish a small, versioned PostgreSQL projection of reviewed sheriff-linked parcels. Keep DuckDB access to the full county for assessment research and comparable-property analysis. The measured 3,356 distinct historical candidate rows are a small part of the 584,996-parcel snapshot and have unresolved accuracy questions. Preserve the entire extract to make broader coverage and historical replay feasible. See [storage analysis](assessment-storage-analysis.md) and [match preview](assessment-matching-analysis.md).

```mermaid
erDiagram
  ASSESSMENT_SOURCE_DOCUMENTS ||--o{ PROPERTY_ASSESSMENTS : contains
  PROPERTIES ||--o{ PROPERTY_ASSESSMENTS : observed_as
  SALE_PROPERTIES ||--o{ SALE_PROPERTY_PARCELS : mentions
  PROPERTIES o|--o{ SALE_PROPERTY_PARCELS : supported_match
  ASSESSMENT_SOURCE_DOCUMENTS o|--o{ SALE_PROPERTY_PARCELS : evidence
  ASSESSMENT_SOURCE_DOCUMENTS {
    bigint id PK
    text resource_id
    text sha256 UK
    date as_of_date
    timestamptz retrieved_at
  }
  PROPERTIES {
    text county_parid PK
  }
  PROPERTY_ASSESSMENTS {
    text county_parid PK,FK
    bigint source_id PK,FK
    numeric county_total
    integer finished_sqft
    date source_tax_effective_date
  }
  SALE_PROPERTY_PARCELS {
    bigint sale_property_id PK,FK
    integer source_ordinal PK
    text raw_parcel_id
    text county_parid FK
    bigint evidence_source_id FK
    text match_status
  }
```

| Relation | Keys, constraints and storage |
| --- | --- |
| `assessment_source_documents` | Identity bigint PK. Unique `(resource_id, sha256)`; valid hex digest and nonnegative bytes; URI, resource ID, as-of date, retrieval TIMESTAMPTZ, import state and counters. Keep the file hash distinct from dates. |
| `properties` | Canonical `county_parid TEXT` PK, 16-character full county shape check for supported records, case-preserved raw reference in source lineage. County codes and ZIP remain TEXT. |
| `property_assessments` | Composite PK `(county_parid, source_id)` and FK to both source and property. Record assessed amounts as NUMERIC(14,2), counts as nullable INTEGER, fractions as NUMERIC, measurements with explicit units, tax year as SMALLINT, and parsed dates as DATE. Include a typed normalized projection and per-row fingerprint. Use JSONB selectively for source attributes absent from the projection if needed. |
| `sale_property_parcels` | Preserve array occurrence order via composite PK `(sale_property_id, source_ordinal)` and FK to the existing sale property. Persist original string and optional reviewed county resolved key, evidence source, strategy and state. A check allows a resolved key only for a supported decision. Preserve before migration for a sale snapshot by storing input ordinal and identifier. |

Index the source/as-of lookup and `property_assessments(source_id)` for snapshot loading. Index `sale_property_parcels(county_parid)` with a non-null partial index and a queue index for unresolved statuses. Add selective indexes on municipality and comparable attributes only when query plans indicate a need. Avoid unique constraints on address strings or shortened parcel stems.

A separate `parcel_aliases` table is justified when additional dated, independently evidenced aliases become available. The existing `ALT_ID` already belongs to an assessment observation and is nonunique. Add `parcel_match_history` before multi-stage approvals or reassignments need an append-only audit trail. Initially retain reports and explicit reviewed linkage with evidence. `assessment_ingestion_runs` can follow once operational monitoring needs many retry/partial attempts per source, with each attempt referencing a source hash. A simple source state and local run report are sufficient to start.

| Approach | Cost and performance | History and valuation |
| --- | --- | --- |
| Full county in PostgreSQL | Estimate 0.40–0.65 GB per complete snapshot before WAL and backups. Fast selective indexed queries, higher bulk-load, indexing, hosting and retention costs. | Easiest cross-county application queries and comparables, but duplicate monthly state consumes roughly 4.8–7.8 GB per year if loaded in full. |
| Only matched records | Tens of MB expected initially with typed projection and operational indexes. Simpler app lookups and lower persistence cost. | Matched selection biases comparisons and omits non-sheriff transactions. Full reconstruction requires separately retained originals. |
| Raw county versions plus selected PostgreSQL projection | About 435 MB per changed official CSV and 94 MB for the current derived DuckDB copy. Small typed projection for the application, moderately more archive management. | Replayable, supports independent county-wide research and allows broader publication when justified. Recommended. |

Check for updates weekly against monthly WPRDC publication. Hash after transport checks, skip unchanged originals, and derive a row fingerprint over named fields with explicit null semantics. Preserve each source observation and link as-of windows only when verified. In a future approved implementation, stream a staged projection using PostgreSQL COPY, validate counts, primary keys, source hash and approved links in one transaction, then advance the published snapshot. Keep rollback ability and reserve space for staging and WAL. This proposal introduces no schema changes.
