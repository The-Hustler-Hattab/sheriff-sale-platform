# Transaction quality and deed attribution

December 13 combined release. All 510,313 raw rows survived parsing and exact business-field deduplication after ignoring the CKAN row ID. There were 315,352 distinct parcel identifiers. Each calendar year from 2012 through 2026 is represented. The last date is December 8, 2026. All 180 calendar months have rows in `months.csv`. Unrecorded or pending deeds may still fall outside the export.

There were 462,328 distinct nonblank book/page pairs, 601 rows missing at least one component, and 2,961 rows with missing or zero placeholder references. Treat the pair count as a reference count. A book/page pair is a candidate deed identity, subject to corroboration by date, consideration and parcel membership. 1,178 pairs had multiple sale dates or prices. Preserve collisions for review. Distinct eligible transfers on a parcel remain separate: 12,370 parcels had two to five eligible sales.

25,371 references covered multiple parcels. 6,409 rows shared a reference across parcels without code H. The combined code-or-reference bundle flag covered 74,411 rows. The fixture with three parcel rows each reporting $180,000 produced one $180,000 deed consideration and no eligible individual sales. The deed diagnostic reports one consistent total per reference and suppresses inconsistent totals. Summing the raw price column would overstate consideration.

| Field check | Rows or measure |
|---|---:|
| Zero consideration | 15,885 |
| Missing or unparseable consideration | 3,125 |
| Negative price | 0 |
| Largest reported price, all transfers | $148,752,900 |
| Missing or unparseable sale date | 0 |
| Missing or unparseable recording date | 1,248 |
| Recording before sale | 734 |
| Median difference between recording and sale | 6 days |

The decision totals reconcile to 510,313. Eligible transfers numbered 101,192, excluded transfers 250,045, and unresolved review rows 159,076. Among overlapping flags, 105,547 rows had a related-party description, 106,514 had positive consideration of at most $1, 19,530 had corrective evidence, 16,719 had sheriff evidence, and 9,752 had other distress evidence. Observed codes and instruments can disagree. Interpret counts using the primary reason for mutually exclusive losses and the full reason list when auditing.

Nominal county medians were $136,900 across 2,353 eligible sales in 2012 and $270,000 across 9,508 in 2025. The partial 2026 median was $285,000 across 8,095. Bethel Park had a 2025 median of $311,200 (269 sales), versus $184,250 in Penn Hills (325 sales). These figures describe eligible county transfers across property classes. Changes in location, size and which transfers receive a valid classification can change the median.

