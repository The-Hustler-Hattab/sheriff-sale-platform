# PostgreSQL database schema

The Alembic baseline creates four application tables, the current-sale view, and the revision table inside `POSTGRES_SCHEMA`. The standard namespace is `"sheriff_sale_platform"`. Its tables own their indexes, constraints and identity sequences in that namespace. The filesystem holds original PDFs and JSON reports.

SQLAlchemy maps the declarative metadata to the selected namespace for each engine. Alembic inspects only tracked tables in that schema for autogeneration. When authoring a revision with explicit table or view names, resolve the namespace with `op.get_context().version_table_schema` so the revision can run under different configurations.

For legacy PostgreSQL installations, `db migrate-schema` relocates the application relations installed at the source revision, their audit function where present, and the Alembic revision table within the same database. The table moves carry their dependent indexes, constraints and owned identity sequences. The command verifies catalog identity, history and row counts before commit.

```mermaid
erDiagram
    SOURCE_DOCUMENTS ||--o{ SALE_RECORDS : records
    SOURCE_DOCUMENTS ||--o{ QUARANTINE_RECORDS : findings
    SALE_RECORDS ||--o{ SALE_PROPERTIES : properties
    SOURCE_DOCUMENTS ||--o{ CURRENT_SALE_RECORDS : publishes
    SOURCE_DOCUMENTS {
        bigint id PK
        text source_url
        varchar content_hash
        date sale_date
        boolean is_current
    }
    SALE_RECORDS {
        bigint id PK
        bigint source_document_id FK
        text sale_number
        text case_number
        date sale_date
        numeric sale_price
    }
    SALE_PROPERTIES {
        bigint id PK
        bigint sale_record_id FK
        text property_address
        jsonb parcel_ids
    }
    QUARANTINE_RECORDS {
        bigint id PK
        bigint source_document_id FK
        boolean blocking
        timestamptz resolved_at
    }
    CURRENT_SALE_RECORDS {
        bigint id
        bigint source_document_id
    }
```

## source_documents

One immutable PDF version for a source URL. The URL and SHA-256 digest are unique together. Partial unique indexes enforce one current version per URL, date, and type, and one current full listing or results report per auction date and type across URLs.

| Column | Type | Meaning |
| --- | --- | --- |
| `id` | BIGINT identity | Primary key. SQLite IDs can be imported explicitly. |
| `source_url` | TEXT | Official URL where the PDF was discovered. |
| `original_filename` | TEXT | Original filename from the source URL. |
| `document_type` | VARCHAR(13) | `LISTINGS`, `RESULTS`, `BID_LISTS`, `POSTPONEMENTS`, or `UNKNOWN`. |
| `sale_date` | DATE | Printed auction date, nullable until established. |
| `published_at` | TIMESTAMPTZ | County publication time, when available. |
| `downloaded_at` | TIMESTAMPTZ | First download time for these bytes at this URL. |
| `content_hash` | VARCHAR(64) | Lowercase hex SHA-256 digest of the PDF bytes. |
| `file_size_bytes` | BIGINT | Length of the preserved original. |
| `page_count` | INTEGER | PDF pages, nullable if unavailable. |
| `storage_path` | TEXT | Relative filesystem path under the configured data directory. |
| `processing_status` | VARCHAR(10) | `DOWNLOADED`, `PROCESSED`, or `FAILED` for the latest attempt. Indexed for pending work. |
| `parser_version` | TEXT | Parser version used for the latest attempt, if any. |
| `records_extracted` | INTEGER | Sale records extracted. A failed retry of a published version retains its published count. |
| `error_message` | TEXT | Blocking parser diagnostics, when present. |
| `created_at` | TIMESTAMPTZ | Source row creation time. |
| `updated_at` | TIMESTAMPTZ | Last processing metadata update. |
| `last_seen_at` | TIMESTAMPTZ | Most recent observation of this exact version at the source URL. |
| `is_current` | BOOLEAN | Whether this version supplies a published snapshot. |

## sale_records

One sale in a PDF snapshot. The source document, sale number, and case number form a unique key. The source document foreign key is indexed.

| Column | Type | Meaning |
| --- | --- | --- |
| `id` | BIGINT identity | Primary key. |
| `source_document_id` | BIGINT | Foreign key to `source_documents.id`. |
| `source_page_number` | INTEGER | One-based starting PDF page. |
| `source_end_page_number` | INTEGER | One-based ending PDF page, equal to or later than the start. |
| `sale_number` | TEXT | Identifier printed by the sheriff, which can predate the auction. |
| `case_number` | TEXT | Court docket identifier. |
| `sale_date` | DATE | Auction date. |
| `sale_type` | VARCHAR(20) | Normalized sale type, when known. |
| `sale_type_original` | TEXT | Printed sale type. |
| `sale_status` | VARCHAR(9) | Normalized status, when known. |
| `sale_status_original` | TEXT | Printed status. |
| `postponed_to_date` | DATE | New auction date when supplied. |
| `cost_and_tax_bid` | NUMERIC(14,2) | Published cost-and-tax bid in dollars. |
| `number_of_tracts` | INTEGER | Printed tract count. |
| `sale_price` | NUMERIC(14,2) | Reported sale price in dollars. |
| `comments` | TEXT | Comments extracted from the report. |

## sale_properties

Zero or more properties for a sale. Deleting a sale row cascades to its property rows.

| Column | Type | Meaning |
| --- | --- | --- |
| `id` | BIGINT identity | Primary key. |
| `sale_record_id` | BIGINT | Indexed foreign key to `sale_records.id`. |
| `property_address` | TEXT | Property street address, when supplied. |
| `city` | TEXT | Postal city. |
| `state` | TEXT | Postal state abbreviation. |
| `zip_code` | TEXT | Postal ZIP code, with leading zeroes preserved. |
| `municipality` | TEXT | Municipality printed by the county. |
| `parcel_ids` | JSONB | Ordered array of parcel identifier strings. Empty when the source omits them. |

A confirmed blank property block creates no property row. The parent sale remains in its published snapshot and the property omission is recorded as a warning. Future enrichment and valuation must exclude sales without a property row and property rows that have neither a street address nor a parcel identifier.

## quarantine_records

A validation finding or warning from a parsing attempt. Cleared findings retain their original evidence. A partial unique index deduplicates open findings by source document and fingerprint. A failed attempt leaves existing findings open even when it cannot recheck them. Phase 1 records retain the `LEGACY` category until a later attempt confirms the same finding or resolves it after a successful check.

| Column | Type | Meaning |
| --- | --- | --- |
| `id` | BIGINT identity | Primary key. |
| `source_document_id` | BIGINT | Indexed foreign key to `source_documents.id`. |
| `source_page_number` | INTEGER | One-based PDF page, when known. |
| `record_index` | INTEGER | Parser record index, when applicable. |
| `reason` | TEXT | Description of the finding. |
| `payload` | TEXT | Original text or serialized evidence. |
| `parser_version` | TEXT | Parser version that reported the finding. |
| `blocking` | BOOLEAN | Whether the finding prevents snapshot publication. |
| `category` | VARCHAR(18) | `SOURCE_OMISSION`, `PARSER_FAILURE`, `VALIDATION_FAILURE`, `DOCUMENT_FAILURE`, or `LEGACY`. |
| `fingerprint` | VARCHAR(64) | Stable SHA-256 identity within a source document. Legacy rows may have no fingerprint. |
| `created_at` | TIMESTAMPTZ | Time the finding was created. |
| `resolved_at` | TIMESTAMPTZ | Resolution time, nullable while open. |

## current_sale_records

A view with the same columns and types as `sale_records`. It returns sales whose source document has `is_current = true`.

## sheriff_alembic_version

| Column | Type | Meaning |
| --- | --- | --- |
| `version_num` | VARCHAR(32) | Primary key recording the applied Alembic revision. |

## County assessment and parcel matching

The [assessment architecture dictionary](assessment-database-architecture.md) defines every new field, relationship, enum, constraint, index and reporting view. Revision 0003 adds six tables and four views. [Temporal membership](assessment-history-strategy.md) preserves unchanged observations. [Matching decisions](parcel-matching-data-model.md) retain the original sheriff evidence through reprocessing. Follow the [migration guide](assessment-migration-guide.md) to install or rehearse rollback.

## Current evidence for sheriff enrichment

Revision `0004_enrichment` adds `historical_enriched_sale_properties` at sheriff-property / parcel-occurrence grain. The published and upcoming views reuse that projection and preserve unmatched sheriff properties. County characteristics require an approved, unflagged link supported by the currently published assessment source. A manual approval can retain its audited county identity while flagged for a human recheck. [Matching operations and rules](production-parcel-matching.md)

Phase 2.5 records normalized address components, terminal annotations, county class and use, shared PARIDs, raw identifier suffixes and conflict codes in the existing parcel decision evidence. Single-occurrence manual reviews store the reviewed county identity and publication hash. An explicit unresolved hold uses `REVIEW_REQUIRED` with `evidence.manual_hold`. The database trigger appends the actor, reason and before/after disposition to `parcel_match_history`. Local comparison exports can enumerate proposed changes before the operator applies them. [Review and recovery](parcel-rule-comparison.md)


## Permanent transaction architecture

Revision `0005_transactions` adds source releases, source observations, canonical deed events, parcel relationships and classification history. See [architecture](transaction-database-architecture.md) and [migration instructions](transaction-migration-guide.md).

Revision `0006_transaction_ingestion` adds source `priority` (local 0, annual 1,
combined 2), timezone-aware processing start/finish timestamps, and the indexed
source-row `event_signature`. The current-event view selects classification history
from the event's selected source, preventing a later annual import from changing a
combined-source decision. The market-candidate view excludes multiple retained
parcel relationships. No Phase 3.2 migration is edited retroactively.

[Ingestion publication and failure recovery](transaction-ingestion.md) |
[Identity rules and view grains](transaction-reconciliation.md) |
[Bulk loading and resource accounting](transaction-bulk-loading.md)
