# Exact parcel coverage and sheriff sample

One repeatable-read, read-only PostgreSQL snapshot supplied canonical identities, dated assessment memberships and approved sheriff evidence. The code uses the configured schema and the existing historical enriched view, including its review, attachment, manual approval and current-source checks. Exported private columns omit personal names. Each read streams in bounded batches. A full text PARID equality join preserves leading zeros and suffixes. There were 584,996 county identities. Of 510,313 transfer rows, 510,278 matched active identities and 35 on 34 distinct IDs remained unresolved. No transfer matched a retired identity.

| Sheriff cohort | Stored property rows | Approved property rows | Distinct approved parcels | Currently residential approved parcels |
|---|---:|---:|---:|---:|
| All stored revisions and document types | 9,787 | 8,294 | 2,911 | 2,751 |
| Published documents | 9,398 | 7,953 | 2,911 | 2,751 |
| Upcoming active | 400 | 333 | 333 | 310 |
| Documented listings, across revisions | 419 | 350 | 349 | 322 |

The previously reported 308 upcoming residential rows became 310 at this snapshot. Of the 2,911 approved parcels, 91 appeared only in listings, 258 in both listings and results, and 2,562 only in results. A recorded result alone does not supply a listing date. Counting all approved links as listed would enlarge the capstone population substantially.

The first listing cutoff is the earliest documented publication day, capped at the earliest associated auction day when a publication is missing or late. Grouping across revisions and postponed appearances uses one cutoff per parcel. The alternative cutoff uses the earliest scheduled auction. Of 349 listed parcels, 201 had any transaction (357 rows). Market and identity checks retained 48 sales on 45 parcels. All 48 preceded a documented publication, with zero on the cutoff or later. Switching to the auction proxy retained the same 48. This sensitivity result applies to this snapshot.

| Area evidence | County eligible sales / parcels | Pre-listing eligible sales / parcels |
|---|---:|---:|
| Residential class and positive area supported as of sale | 0 / 0 | 0 / 0 |
| Positive residential area observed later | 99,550 / 85,891 | 46 / 43 |
| Missing or unusable | 1,642 / 1,587 | 2 / 2 |
| Total | 101,192 / 87,478 | 48 / 45 |

Choosing the latest eligible pre-listing sale retains 43 later-area proxies and two unusable observations. No latest-date ties occurred. Restricting to strictly qualifying area before choosing the latest sale yields zero. No strict price per square foot can be reported. Source membership and assessment observation intervals are required together. The single production assessment publication observes November 30, 2026. A current residential classification does not establish the building's class or area in earlier years.

