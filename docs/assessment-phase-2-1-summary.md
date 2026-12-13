# Phase 2.1 executive summary

The WPRDC bulk file contains **584,996 parcels**, **86 source fields**, and **523,753 residential-classified parcels**. The original is 435,386,690 bytes. The November 30, 2026 export and live API had the same row count at retrieval. The API included one additional CKAN row identifier. See [verified sources](assessment-data-sources.md).

| Decision point | Finding |
| --- | --- |
| Local storage | 435.4 MB original plus 93.6 MB for the DuckDB copy. Allow about 1.1 GB for one retained version and staging another, plus spill and reports. |
| PostgreSQL planning | 0.40–0.65 GB estimated for an indexed county-wide snapshot. Full monthly copies could add 4.8–7.8 GB/year before backups and WAL. |
| Property characteristics | The extract includes house and parcel identity, school and neighborhood codes, dwelling size and features, building grade and condition, land use, assessments, and recent transaction fields. It lacks coordinates, census tract, zoning and per-feature effective dates. |
| Residential coverage | Bedrooms 85.53%, full baths 85.51%, half baths 84.63%, finished living area 85.53%. Excluding the verified vacant-use categories, the corresponding percentages are 97.78%, 97.77%, 96.76% and 97.79%. |
| Parcel identity | The full county ID has 16 alphanumeric characters. Preserve leading zeros, component boundaries and suffixes. An abbreviated stem can have multiple county candidates. |
| Sheriff match coverage | 3,490 distinct historical raw parcel IDs. Exact match 0%. Conservative normalization proposed 3,359 unique candidates (96.25%). No additional unique exact legacy aliases were found. |
| Unresolved | 24 ambiguous distinct IDs. 307 historical property rows remained unmatched, with another 70 ambiguous and 8 missing identifiers. Neither of the two multiparcel rows was partially matched. |
| Historical availability | The assessment catalog has selected 2016, 2017, 2019 and 2020 archives. The separately published transaction dataset extends through recent years. |
| Refresh | Check weekly for changed contents around the publisher’s monthly release. Preserve a content hash for each changed export and retain dated observations. |
| Valuation readiness | Useful residential features with date and applicability caveats. Historical valuation needs dated assessment observations, validated market transactions and temporal leakage checks. |
| Primary risks | Shorthand and condominium ambiguity, timing and recording lags, mixed applicability of residential fields, zero placeholders, and confusing assessed values with sale or market values. |
| Phase 2.2 design | Retain full raw snapshots and publish a small, audited PostgreSQL projection of reviewed parcel matches. Keep the broader county file available for reproducible research. |
| Measured process | The original transfer took about 4.30s, the initial DuckDB build 13.14s, and analysis of the archived export took 155.28s at 330.9 MiB peak sampled process RSS. |
| Local administration | Six new pages cover sources, explorer, dictionary, quality, matching evidence, and report downloads. Local jobs reuse the command worker and database comparisons enforce a read-only transaction. |
| Verification | Strict mypy and Ruff checks passed. The full project suite passed 43 tests with a disposable PostgreSQL database and local official PDF fixtures. The production image CLI imported without the dashboard and analytical groups. |

The [data dictionary](assessment-data-dictionary.md) covers all 86 fields. Open the [feature mapping](assessment-feature-mapping.md) and [quality analysis](assessment-data-quality.md) for denominator details. Use the [parcel format study](parcel-identifier-analysis.md) and [match preview](assessment-matching-analysis.md) to review conservative candidate rules. Planning assumptions are in the [storage analysis](assessment-storage-analysis.md), [model readiness review](assessment-ml-readiness.md), and [database proposal](assessment-database-proposal.md).

The archived originals, DuckDB copy, and row-level reports are under the configured local data directory. They are ignored by Git. Coverage reflects one county snapshot and does not establish linkage accuracy. The catalog’s historical ZIP members were discovered without downloading the archives; date coverage needs independent verification before historical modeling.
