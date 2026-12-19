# Permanent transaction database architecture

Revision `0005_transactions` follows `0004_enrichment`. The architecture accepts unresolved history immediately. Phase 3.1B remains deferred.

```mermaid
erDiagram
 transaction_sources ||--o{ transaction_source_rows : contains
 transaction_sources ||--o{ property_transactions : supplies_lineage
 property_transactions ||--o{ transaction_source_rows : observed_as
 property_transactions ||--o{ transaction_parcels : includes
 properties o|--o{ transaction_parcels : resolves
 property_transactions ||--o{ transaction_classifications : evaluated
 transaction_source_rows ||--o{ transaction_classifications : supports
```

Each source release is identified by resource and SHA-256. Combined and annual extracts retain independent membership. Positive row ordinal is unique within a release. The original JSON fields preserve source strings alongside typed dates and decimal consideration. Applications should retain the approved county business columns and omit owner or defendant information.

Canonical events have surrogate identities. Deed book/page is indexed candidate evidence. Event prices can be null, and parcel allocations require nonblank evidence. Nullable property links preserve historical identifiers without shortening suffixes. SQLAlchemy enums persist their uppercase member names with PostgreSQL CHECK constraints.


## transaction_sources

| Column | SQL type | Nullable |
|---|---|---|
| id | BIGINT | False |
| dataset_id | TEXT | False |
| resource_id | TEXT | False |
| source_url | TEXT | False |
| original_filename | TEXT | False |
| storage_path | TEXT | False |
| content_hash | TEXT | False |
| file_size | BIGINT | False |
| modified_at | DATETIME | True |
| downloaded_at | DATETIME | False |
| coverage_start | DATE | True |
| coverage_end | DATE | True |
| status | VARCHAR(10) | False |
| processed_rows | BIGINT | False |
| failed_rows | BIGINT | False |
| published_at | DATETIME | True |
| error | TEXT | True |

## transaction_source_rows

| Column | SQL type | Nullable |
|---|---|---|
| id | BIGINT | False |
| source_id | BIGINT | False |
| ordinal | BIGINT | False |
| fingerprint | TEXT | False |
| original_parid | TEXT | False |
| sale_date | DATE | True |
| recording_date | DATE | True |
| reported_consideration | NUMERIC(18, 2) | True |
| deed_book | TEXT | True |
| deed_page | TEXT | True |
| instrument | TEXT | True |
| instrument_description | TEXT | True |
| validation_code | TEXT | True |
| validation_description | TEXT | True |
| original_fields | JSONB | False |
| transaction_id | BIGINT | True |
| findings | JSONB | False |

## property_transactions

| Column | SQL type | Nullable |
|---|---|---|
| id | BIGINT | False |
| jurisdiction | TEXT | False |
| deed_book | TEXT | True |
| deed_page | TEXT | True |
| sale_date | DATE | True |
| recording_date | DATE | True |
| consideration | NUMERIC(18, 2) | True |
| instrument | TEXT | True |
| resolution | VARCHAR(11) | False |
| current_source_id | BIGINT | False |
| created_at | DATETIME | False |
| updated_at | DATETIME | False |

## transaction_parcels

| Column | SQL type | Nullable |
|---|---|---|
| id | BIGINT | False |
| transaction_id | BIGINT | False |
| property_id | NULL | True |
| original_parid | TEXT | False |
| resolved_parid | TEXT | True |
| method | TEXT | True |
| status | VARCHAR(11) | False |
| evidence | JSONB | False |
| allocated_consideration | NUMERIC(18, 2) | True |
| allocation_evidence | TEXT | True |

## transaction_classifications

| Column | SQL type | Nullable |
|---|---|---|
| id | BIGINT | False |
| transaction_id | BIGINT | False |
| source_row_id | BIGINT | False |
| original_code | TEXT | True |
| original_description | TEXT | True |
| eligibility | VARCHAR(8) | False |
| reason | TEXT | False |
| flags | JSONB | False |
| rule_version | TEXT | False |
| reviewer | TEXT | True |
| verification_evidence | TEXT | True |
| dictionary_verified | BOOLEAN | False |
| observed_at | DATETIME | False |
| decided_at | DATETIME | False |

## Reporting grains

| View | Grain and use |
|---|---|
| current_property_transactions | One event with latest decision by decision timestamp and surrogate ID. Includes unresolved and unpublished events for administrative inspection. |
| market_transaction_candidates | One event whose latest decision is eligible and identity is provisional or confirmed. Independent verification is visible in reviewer and evidence fields. |
| property_transaction_history | One event/parcel association. Exposes allocated consideration only. |
| transaction_review_queue | One event requiring identity, eligibility or independent verification review. |
| multiparcel_transactions | One event with more than one parcel association and its parcel count. |

Sum consideration only from event-grain views. For a $180,000 deed with three parcels, the multiparcel view has one $180,000 record. The history view has three null allocations until supported allocation evidence is supplied. Historical assessment joins remain a future operation requiring dated membership and valid observation intervals.

## Index rationale

Source/ordinal uniqueness supports COPY reconciliation. Fingerprints support cross-release comparison without uniqueness across releases. Event/parcel uniqueness prevents repeated raw identifiers in one event. Canonical property/event and raw identifier indexes support history searches. Event date and jurisdiction/book/page indexes support chronology and candidate resolution. Classification event/date/ID supports latest-decision lookup, and eligibility and resolution indexes support review. Partitioning and extensions are deferred.

```sql
SELECT sum(consideration) FROM sheriff_sale_platform.multiparcel_transactions;
SELECT * FROM sheriff_sale_platform.property_transaction_history
WHERE property_id = 123 ORDER BY sale_date;
SELECT * FROM sheriff_sale_platform.transaction_review_queue LIMIT 50;
```
