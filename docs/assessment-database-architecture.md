# Assessment database architecture

The archive retains each original file. PostgreSQL stores source provenance, stable parcel identities, selected business attributes, and the evidence behind approved sheriff associations. A BIGINT identity keeps dependent keys compact and independent of county identifier spelling. Retirement, subdivision and consolidation require investigation. A county parcel can contain several buildings, while the county export describes one building card.

```mermaid
erDiagram
  source_documents ||--o{ sale_records : supplies
  source_documents ||--o{ quarantine_records : explains
  sale_records ||--o{ sale_properties : describes
  sale_properties o|--o{ sale_property_parcels : retains_live_link
  source_documents ||--o{ sale_property_parcels : preserves_origin
  properties o|--o{ sale_property_parcels : approved_identity
  assessment_source_documents o|--o{ sale_property_parcels : match_evidence
  properties ||--o{ property_assessments : versions
  assessment_source_documents ||--o{ property_assessments : first_observed
  properties ||--o{ assessment_observations : appears_in
  assessment_source_documents ||--o{ assessment_observations : contains
  assessment_observations o|--o{ sale_property_parcels : proves_approved_membership
  sale_property_parcels ||--o{ parcel_match_history : decisions
  properties o|--o{ parcel_match_history : before_and_after
  assessment_source_documents o|--o{ parcel_match_history : evidence
```

## Field dictionary

Each source mapping references the [verified 86-field dictionary](assessment-data-dictionary.md). Fields outside the typed projection, including change-notice mailing addresses, remain in the original archive. ASOFDATE supplies the source date, PARID supplies county_parid. Unknown flags remain nullable text. County, local and base-year appraisals have separate dollar amounts. The source combines heating and cooling. It supplies neither a structural construction system nor a verified unit count or separate central-air indicator.


The typed version contains 63 business attributes. PARID and ASOFDATE supply identity and source lineage. The following verified columns remain archive-only in this revision: `ABATEMENTFLAG`, `CARDNUMBER`, `CHANGENOTICEADDRESS1`, `CHANGENOTICEADDRESS2`, `CHANGENOTICEADDRESS3`, `CHANGENOTICEADDRESS4`, `CLEANGREEN`, `DEEDBOOK`, `DEEDPAGE`, `FARMSTEADFLAG`, `LEGAL1`, `LEGAL2`, `LEGAL3`, `OWNERCODE`, `OWNERDESC`, `PREVSALEDATE`, `PREVSALEDATE2`, `PREVSALEPRICE`, `PREVSALEPRICE2`, `TAXSUBCODE`, `TAXSUBCODE_DESC`.

In the archived November 30, 2026 analytical copy, all populated bedroom, bath, room, fireplace-stack, basement-garage, year-built, lot-area and finished-area measurements parsed as whole numbers. Lot area reached 383,632,920 square feet. The same file contained 31,465 fractional story counts. These observations informed the SQL types. They impose no dataset-specific limits on future files.

## assessment_source_documents

One archived dataset and its processing/publication state.

| Column | PostgreSQL type | Nullable | Key / source | Meaning |
|---|---|---|---|---|
| `id` | BIGINT | no | PK | Database-generated identity. |
| `dataset_id` | TEXT | no |  | Publisher dataset identifier. |
| `resource_id` | TEXT | no |  | Publisher resource identifier. |
| `resource_name` | TEXT | no |  | Label given to the export by the publisher. |
| `source_url` | TEXT | no |  | Download URL used to obtain the archived bytes. |
| `original_filename` | TEXT | no |  | Filename attached to this resource by the publisher. |
| `storage_path` | TEXT | no |  | Archive location of original bytes. |
| `file_format` | TEXT | no |  | Archived representation, for example CSV. |
| `content_hash` | TEXT | no |  | Lowercase SHA-256 of the archived file bytes. |
| `file_size_bytes` | BIGINT | no |  | Length of the original file in bytes. |
| `assessment_as_of_date` | DATE | yes |  | Observation date reported by the county export. |
| `source_modified_at` | TIMESTAMPTZ | yes |  | Last modification time reported by the publishing system. |
| `published_at` | TIMESTAMPTZ | yes |  | Publication time reported by the publisher. |
| `processing_started_at` | TIMESTAMPTZ | yes |  | Time processing of the archived bytes began. |
| `processing_completed_at` | TIMESTAMPTZ | yes |  | Time the processing attempt finished. |
| `downloaded_at` | TIMESTAMPTZ | yes |  | Time the application retrieved the file. |
| `processing_status` | VARCHAR(10) | no |  | Lifecycle state of this archived resource. |
| `total_records` | BIGINT | no |  | Number of source rows inspected. |
| `inserted_records` | BIGINT | no |  | Rows introducing a previously unseen parcel. |
| `updated_records` | BIGINT | no |  | Rows introducing changed characteristics for an existing parcel. |
| `unchanged_records` | BIGINT | no |  | Rows observing the same normalized business values again. |
| `failed_records` | BIGINT | no |  | Source rows that could not be accepted. |
| `is_current` | BOOLEAN | no |  | Selects the published county dataset. |
| `error_message` | TEXT | yes |  | Diagnostic for a failed processing attempt. |
| `created_at` | TIMESTAMPTZ | no |  | System time when this row was written. |
| `updated_at` | TIMESTAMPTZ | no |  | Most recent application update time. |

**Database rules and access paths**

- `ck_assessment_counts` enforces `file_size_bytes >= 0 AND total_records >= 0 AND inserted_records >= 0 AND updated_records >= 0 AND unchanged_records >= 0 AND failed_records >= 0`.
- `ck_assessment_publication` enforces `NOT is_current OR (processing_status = 'PROCESSED' AND assessment_as_of_date IS NOT NULL)`.
- `ck_assessment_source_hash` enforces `content_hash ~ '^[0-9a-f]{64}$'`.
- Unique key on resource_id, content_hash.
- `uq_current_assessment_source`. Enforce one county publication.

## properties

One stable county parcel identity.

| Column | PostgreSQL type | Nullable | Key / source | Meaning |
|---|---|---|---|---|
| `id` | BIGINT | no | PK | Database-generated identity. |
| `county_parid` | TEXT | no |  | Complete county identifier retained as text, including leading zeros. |
| `first_seen_at` | TIMESTAMPTZ | no |  | First system encounter with the parcel. |
| `last_seen_at` | TIMESTAMPTZ | no |  | Most recent system encounter with the parcel. |
| `is_active` | BOOLEAN | no |  | Whether this identity remains eligible for current use. |
| `created_at` | TIMESTAMPTZ | no |  | System time when this row was written. |
| `updated_at` | TIMESTAMPTZ | no |  | Most recent application update time. |

**Database rules and access paths**

- Unique key on county_parid.
- `ck_county_parid` enforces `county_parid COLLATE "C" ~ '^[0-9A-Z]{16}$'`.
- `ck_property_seen` enforces `last_seen_at >= first_seen_at`.

## property_assessments

One contiguous interval of observed parcel characteristics.

| Column | PostgreSQL type | Nullable | Key / source | Meaning |
|---|---|---|---|---|
| `id` | BIGINT | no | PK | Database-generated identity. |
| `property_id` | BIGINT | no | FK properties.id | Canonical parcel identity. On an occurrence, an approved association. |
| `assessment_source_document_id` | BIGINT | no | FK assessment_source_documents.id | County export supplying evidence for this row. |
| `record_hash` | TEXT | no |  | SHA-256 of normalized business attributes. |
| `observed_from` | DATE | no |  | Inclusive first county observation date for these characteristics. |
| `observed_until` | DATE | yes |  | Exclusive observation boundary, open while NULL. |
| `created_at` | TIMESTAMPTZ | no |  | System time when this row was written. |
| `updated_at` | TIMESTAMPTZ | no |  | Most recent application update time. |
| `alternate_parcel_id` | TEXT | yes | ALT_ID | Alternate Parcel Identification Number |
| `house_number` | TEXT | yes | PROPERTYHOUSENUM | Property Location House Number |
| `house_fraction` | TEXT | yes | PROPERTYFRACTION | Property Location House Number Fraction |
| `street_name` | TEXT | yes | PROPERTYADDRESS | Property Location Street Name |
| `unit` | TEXT | yes | PROPERTYUNIT | Property Location Unit Number |
| `city` | TEXT | yes | PROPERTYCITY | Property Location City Name |
| `state` | TEXT | yes | PROPERTYSTATE | Property Location State Name |
| `zip_code` | TEXT | yes | PROPERTYZIP | Property Location Zip code, first 5 digits |
| `municipality_code` | TEXT | yes | MUNICODE | Municipality Code (Tax District) |
| `municipality` | TEXT | yes | MUNIDESC | Municipality Name |
| `school_district_code` | TEXT | yes | SCHOOLCODE | School District Code |
| `school_district` | TEXT | yes | SCHOOLDESC | School District Name |
| `neighborhood_code` | TEXT | yes | NEIGHCODE | Neighborhood Number |
| `neighborhood` | TEXT | yes | NEIGHDESC | Neighborhood Name |
| `class_code` | TEXT | yes | CLASS | Class |
| `class_description` | TEXT | yes | CLASSDESC | Class Description |
| `use_code` | TEXT | yes | USECODE | Land Use Code |
| `use_description` | TEXT | yes | USEDESC | Land Use Code Description |
| `tax_code` | TEXT | yes | TAXCODE | Tax Status |
| `tax_description` | TEXT | yes | TAXDESC | Tax Status Description |
| `style_code` | TEXT | yes | STYLE | Dwelling - Architectural Style |
| `building_style` | TEXT | yes | STYLEDESC | Dwelling - Architectural Style Description |
| `exterior_code` | TEXT | yes | EXTERIORFINISH | Dwelling - Exterior Wall code |
| `exterior_finish` | TEXT | yes | EXTFINISH_DESC | Dwelling - Exterior Wall Description |
| `roof_code` | TEXT | yes | ROOF | Dwelling - Roof |
| `roof_type` | TEXT | yes | ROOFDESC | Dwelling - Roof Description |
| `basement_code` | TEXT | yes | BASEMENT | Dwelling - Basement |
| `basement_type` | TEXT | yes | BASEMENTDESC | Dwelling - Basement Description |
| `grade_code` | TEXT | yes | GRADE | Dwelling - Grade |
| `building_grade` | TEXT | yes | GRADEDESC | Dwelling - Grade Description |
| `condition_code` | TEXT | yes | CONDITION | Dwelling - Condition |
| `building_condition` | TEXT | yes | CONDITIONDESC | Dwelling - Condition Description |
| `cdu_code` | TEXT | yes | CDU | Dwelling - CDU |
| `cdu_description` | TEXT | yes | CDUDESC | Dwelling - CDU Description |
| `hvac_code` | TEXT | yes | HEATINGCOOLING | Dwelling - Heating Cooling |
| `hvac_description` | TEXT | yes | HEATINGCOOLINGDESC | Dwelling - Heating Cooling Description |
| `sale_validity_code` | TEXT | yes | SALECODE | Sale Validity Code |
| `sale_validity_description` | TEXT | yes | SALEDESC | Sale Validity Code Description |
| `homestead_flag` | TEXT | yes | HOMESTEADFLAG | Homestead Flag |
| `year_built` | SMALLINT | yes | YEARBLT | Dwelling - Year Built |
| `bedrooms` | SMALLINT | yes | BEDROOMS | Dwelling - Bedrooms |
| `full_bathrooms` | SMALLINT | yes | FULLBATHS | Dwelling - Full Baths |
| `half_bathrooms` | SMALLINT | yes | HALFBATHS | Dwelling - Half Baths |
| `total_rooms` | SMALLINT | yes | TOTALROOMS | Dwelling - Total Rooms |
| `fireplace_stacks` | SMALLINT | yes | FIREPLACES | Dwelling - Number of Wood burning Fireplaces Stacks |
| `basement_garage_spaces` | SMALLINT | yes | BSMTGARAGE | Dwelling - Integral Basement Garage (Number of Cars) |
| `assessment_year` | SMALLINT | yes | TAXYEAR | The current certified tax year |
| `lot_area_sqft` | INTEGER | yes | LOTAREA | Sum of Area of Land |
| `finished_living_area_sqft` | INTEGER | yes | FINISHEDLIVINGAREA | Dwelling - Total Square Feet of Living Area |
| `stories` | NUMERIC | yes | STORIES | Dwelling - Number of Stories |
| `county_building_value` | NUMERIC(16, 2) | yes | COUNTYBUILDING | County Assessed Value for Building |
| `county_land_value` | NUMERIC(16, 2) | yes | COUNTYLAND | County Assessed Value for Land |
| `county_total_value` | NUMERIC(16, 2) | yes | COUNTYTOTAL | County Assessed Value Total |
| `county_exempt_building_amount` | NUMERIC(16, 2) | yes | COUNTYEXEMPTBLDG | County Exempt Building Amount |
| `local_building_value` | NUMERIC(16, 2) | yes | LOCALBUILDING | Local  Assessed Value for Building |
| `local_land_value` | NUMERIC(16, 2) | yes | LOCALLAND | Local Assessed Value for Land |
| `local_total_value` | NUMERIC(16, 2) | yes | LOCALTOTAL | Local Assessed Value Total |
| `base_year_building_value` | NUMERIC(16, 2) | yes | FAIRMARKETBUILDING | Fair Market Building Value |
| `base_year_land_value` | NUMERIC(16, 2) | yes | FAIRMARKETLAND | Fair Market Land Value |
| `base_year_total_value` | NUMERIC(16, 2) | yes | FAIRMARKETTOTAL | Fair Market Total Value |
| `last_sale_price` | NUMERIC(16, 2) | yes | SALEPRICE | Sale Price |
| `last_sale_date` | DATE | yes | SALEDATE | Sale Date |
| `deed_recorded_date` | DATE | yes | RECORDDATE | Record Date |

**Database rules and access paths**

- `ck_assessment_hash` enforces `record_hash ~ '^[0-9a-f]{64}$'`.
- `ck_assessment_interval` enforces `observed_until IS NULL OR observed_until > observed_from`.
- `ix_assessment_property_history`. Ordered history and point-in-time searches.
- `ix_assessment_source`. Find versions first observed in a particular export.
- `ix_current_municipality`. Municipality candidate filtering over open versions.
- `ix_current_zip`. ZIP candidate filtering over open versions.
- `uq_current_property_assessment`. At most one open version per parcel.

## assessment_observations

Two BIGINT keys record a parcel’s presence in one file even when its characteristics were unchanged.

| Column | PostgreSQL type | Nullable | Key / source | Meaning |
|---|---|---|---|---|
| `assessment_source_document_id` | BIGINT | no | PK, FK assessment_source_documents.id | County export supplying evidence for this row. |
| `property_id` | BIGINT | no | PK, FK properties.id | Canonical parcel identity. On an occurrence, an approved association. |

**Database rules and access paths**

- `ix_observation_property`. Find previous and subsequent files observing a parcel.

## sale_property_parcels

One identifier occurrence and its latest decision.

| Column | PostgreSQL type | Nullable | Key / source | Meaning |
|---|---|---|---|---|
| `id` | BIGINT | no | PK | Database-generated identity. |
| `sale_property_id` | BIGINT | yes | FK sale_properties.id | Live sheriff property. Becomes NULL when that row is replaced. |
| `original_sale_property_id` | BIGINT | no |  | Original sheriff property ID retained after reprocessing. |
| `sheriff_source_document_id` | BIGINT | no | FK source_documents.id | Permanent reference to the original sheriff PDF. |
| `source_ordinal` | INTEGER | no |  | Zero-based index into the original sheriff JSON array. |
| `raw_parcel_id` | TEXT | no |  | Verbatim sheriff parcel identifier at the recorded ordinal. |
| `normalized_parcel_id` | TEXT | yes |  | Comparison spelling used by the decision maker. |
| `property_id` | BIGINT | yes | FK properties.id | Canonical parcel identity. On an occurrence, an approved association. |
| `assessment_source_document_id` | BIGINT | yes | FK assessment_source_documents.id | County export supplying evidence for this row. |
| `match_status` | VARCHAR(17) | no |  | Disposition of this sheriff identifier. |
| `match_method` | VARCHAR(12) | yes |  | Method supporting the decision. |
| `match_reason` | TEXT | yes |  | Explanation for the current disposition or unresolved candidates. |
| `matching_rule_version` | TEXT | yes |  | Identifier of the rules used by the decision maker. |
| `requires_review` | BOOLEAN | no |  | Places the occurrence in the manual review queue. |
| `matched_at` | TIMESTAMPTZ | yes |  | Timestamp of the active approval. |
| `reviewed_at` | TIMESTAMPTZ | yes |  | Time of the most recent manual disposition. |
| `reviewed_by` | TEXT | yes |  | Person who verified or rejected the match. |
| `created_at` | TIMESTAMPTZ | no |  | System time when this row was written. |
| `updated_at` | TIMESTAMPTZ | no |  | Most recent application update time. |
| `decision_type` | VARCHAR(12) | no |  | Kind of decision event. |
| `performed_by` | TEXT | no |  | Person or process responsible for the decision. |
| `evidence` | JSONB | no |  | Structured decision facts such as candidate IDs and source page. |

**Database rules and access paths**

- `ck_parcel_address_review` enforces `match_method IS DISTINCT FROM 'ADDRESS' OR requires_review OR match_status IN ('MANUALLY_VERIFIED','REJECTED')`.
- `ck_parcel_approval` enforces `(property_id IS NOT NULL) = (match_status IN ('MATCHED','MANUALLY_VERIFIED'))`.
- `ck_parcel_automatic_method` enforces `match_status <> 'MATCHED' OR (match_method IS NOT NULL AND match_method IN ('EXACT','NORMALIZED','ALTERNATE_ID'))`.
- `ck_parcel_manual_method` enforces `match_status <> 'MANUALLY_VERIFIED' OR match_method IS NOT NULL`.
- `ck_parcel_match_evidence` enforces `property_id IS NULL OR (assessment_source_document_id IS NOT NULL AND matched_at IS NOT NULL AND NULLIF(btrim(matching_rule_version),'') IS NOT NULL AND NOT requires_review)`.
- `ck_parcel_ordinal` enforces `source_ordinal >= 0`.
- `ck_parcel_origin` enforces `sale_property_id IS NULL OR sale_property_id = original_sale_property_id`.
- `ck_parcel_review_evidence` enforces `match_status NOT IN ('MANUALLY_VERIFIED','REJECTED') OR (reviewed_at IS NOT NULL AND NULLIF(btrim(reviewed_by),'') IS NOT NULL AND NULLIF(btrim(match_reason),'') IS NOT NULL)`.
- `ck_parcel_review_flag` enforces `match_status NOT IN ('AMBIGUOUS','REVIEW_REQUIRED') OR requires_review`.
- Unique key on original_sale_property_id, source_ordinal.
- Unique key on sale_property_id, source_ordinal.
- `ix_parcel_approved_property`. Reverse lookup of sales by approved county parcel.
- `ix_parcel_review`. Restrict review scans to unresolved occurrences.

The composite foreign key on (assessment_source_document_id, property_id) requires an approved parcel to be present in the cited county export. The pending status has no method or match/review time. Reviewer and review time are paired. A nonpending decision needs a reason, a nonblank actor and a JSON evidence object. Initial audit evidence includes the original sheriff location, sale, case and PDF page.

## parcel_match_history

Append-only before/after decision evidence.

| Column | PostgreSQL type | Nullable | Key / source | Meaning |
|---|---|---|---|---|
| `id` | BIGINT | no | PK | Database-generated identity. |
| `sale_property_parcel_id` | BIGINT | no | FK sale_property_parcels.id | Durable sheriff occurrence whose disposition changed. |
| `previous_property_id` | BIGINT | yes | FK properties.id | Approved county identity immediately before the event, if any. |
| `new_property_id` | BIGINT | yes | FK properties.id | Approved county identity after the event, if any. |
| `previous_match_status` | VARCHAR(17) | yes |  | Disposition before this event, empty for the initial occurrence. |
| `new_match_status` | VARCHAR(17) | no |  | Disposition resulting from the event. |
| `previous_match_method` | VARCHAR(12) | yes |  | Comparison method associated with the prior disposition. |
| `new_match_method` | VARCHAR(12) | yes |  | Comparison method supporting the new disposition. |
| `decision_type` | VARCHAR(12) | no |  | Kind of decision event. |
| `decision_reason` | TEXT | no |  | Explanation recorded when this decision was made. |
| `evidence` | JSONB | no |  | Structured decision facts such as candidate IDs and source page. |
| `assessment_source_document_id` | BIGINT | yes | FK assessment_source_documents.id | County export supplying evidence for this row. |
| `matching_rule_version` | TEXT | yes |  | Identifier of the rules used by the decision maker. |
| `performed_by` | TEXT | no |  | Person or process responsible for the decision. |
| `created_at` | TIMESTAMPTZ | no |  | System time when this row was written. |

**Database rules and access paths**

- `ix_match_history_parcel`. Read chronological decisions for one occurrence.

## Allowed values

- AssessmentStatus — DISCOVERED, DOWNLOADED, PROCESSING, PROCESSED, FAILED.
- MatchStatus — PENDING, MATCHED, AMBIGUOUS, UNMATCHED, REVIEW_REQUIRED, MANUALLY_VERIFIED, REJECTED.
- MatchMethod — EXACT, NORMALIZED, ALTERNATE_ID, ADDRESS, MANUAL.
- DecisionType — INITIAL, AUTOMATED, AMBIGUITY, VERIFICATION, REJECTION, CORRECTION, INVALIDATION, REEVALUATION.

A source progresses from discovery and download through processing to a successful PROCESSED or FAILED outcome. PENDING means the sheriff identifier has been recorded. MATCHED records an approved identifier comparison. AMBIGUOUS retains competing candidates. UNMATCHED records an unsuccessful comparison. REVIEW_REQUIRED explicitly requests human review. MANUALLY_VERIFIED and REJECTED record the reviewer-approved disposition.

EXACT compares the original identifier, NORMALIZED uses a documented comparison spelling and ALTERNATE_ID uses a county alias. ADDRESS records location evidence that needs review. MANUAL records a reviewer-approved independent choice. Initial registration, automated approval, ambiguity, verification, rejection, correction, invalidation and re-evaluation each have a separate audit event type.

The `ex_assessment_interval` range exclusion constraint uses GiST with built-in singleton BIGINT ranges and half-open date ranges. It rejects intersecting periods for the same parcel, including concurrent inserts. No extension is required. Primary and unique constraints provide their own indexes. Bedroom, bath and area filters can narrow a municipality or ZIP candidate set. Benchmark actual filter combinations before adding further indexes.

## Read models

- **current_property_assessments** joins published source membership to the interval containing its as-of date and filters inactive parcels. Each row is one eligible county parcel.
- **current_enriched_sale_properties** includes each published sheriff property, with one row per linked occurrence or a single row when none exists. Only approved links supply county identity and current characteristics. Sum auction amounts at sale_record_id grain before joining parcels. Cost and tax bid, auction sale price, county valuation and last recorded transaction price have different meanings.
- **upcoming_enriched_sale_properties** uses current LISTINGS, ACTIVE status and the New York calendar date. Postponed and canceled rows become eligible only through a qualifying active listing.
- **parcel_matches_requiring_review** includes ambiguous, unmatched and explicitly flagged occurrences. Detached occurrences retain original keys and PDF reference.

In psql, set the identifier variable to the configured schema before running these examples.

```sql
SELECT county_parid, bedrooms, county_total_value, assessment_as_of_date
FROM :"app_schema".current_property_assessments WHERE zip_code = '15212';

SELECT sale_record_id, sale_number, raw_parcel_id, match_status, current_bedrooms
FROM :"app_schema".upcoming_enriched_sale_properties ORDER BY sale_record_id, source_ordinal;

SELECT sale_property_parcel_id, previous_property_id, new_property_id, decision_reason
FROM :"app_schema".parcel_match_history ORDER BY sale_property_parcel_id, id;
```
