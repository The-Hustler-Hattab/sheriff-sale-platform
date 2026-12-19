# Phase 3.1 historical transaction findings

**The strict D610 sample is zero.** There were 48 eligible market sales before a documented sheriff listing, on 45 distinct parcels. A later county observation supplied positive residential area for 46 sales on 43 parcels. Two sales had unusable or missing area. The production database's earliest and only assessment observation was November 30, 2026. Of the 151 county transfers dated on or after that day, 42 were excluded and 109 still required review. None passed market eligibility.

The combined county file covers January 1, 2012 through December 8, 2026, including all 180 calendar months and a partial final month. All 510,313 rows parsed. They represent 315,352 distinct parcel IDs and 462,328 nonblank book/page references. There were 25,371 multi-parcel references. After provisional market, deed and quality checks, 101,192 eligible transactions remained on 87,478 parcels. Their countywide area funnel contained zero strict sales, 99,550 later proxies and 1,642 unusable observations.

| Read-only comparison, December 13, 2026 | Count |
|---|---:|
| County canonical identities | 584,996 |
| Distinct approved sheriff-linked parcels, including results evidence | 2,911 |
| Distinct documented listing parcels | 349 |
| Documented listing parcels classified residential in the current assessment | 322 |
| Upcoming approved residential property rows | 310 |
| Latest pre-listing sale per parcel with later area only | 43 |
| Latest qualifying strict pre-listing sales | 0 |

The oldest readily testable standalone assessment release had 578,149 unique parcels dated October 1, 2017. It supplied a prior residential-area observation for 31 of the 46 pre-listing proxy sales, covering 29 parcels. Median lag was 1,656 days. Prioritize historical backfill and a defensible observation-age rule before estimating a square-footage effect. Counts from the 2017 trial describe potential coverage only.

**Measured run.** Local report ID `20261214T002205Z-77932f94` uses UTC in its filename. The database snapshot began at 7:22:15 p.m. Eastern on December 13, with PostgreSQL snapshot ID `1436:1436:` and read-only enforcement on. The combined CSV SHA-256 begins `fd54fad552fb`. A 43.373-second analysis with cached raw inputs included streaming the database snapshot, profiling, both annual comparisons, and the older-file test. The process reached 866,492,416 bytes of sampled RSS. The DuckDB budget was 768 MB and two threads. The 100 ms sampler observed zero spill bytes. Persistent sizes were 101,724,160 bytes for the analytical database, 78,341,572 for the frozen comparison evidence and 1,148,594 for aggregate reports. The initial combined download transferred 110,230,050 bytes in 2.875 seconds. Runtime excludes initial archive retrieval and is machine-dependent.

**Outputs.** Use `transactions report` to locate the last completed full report under `SHERIFF_DATA_DIR/reports/transactions`. The run directory includes the JSON summary, code crosswalk, field profiles, decision denominators, annual releases comparison diagnostics, geographic price trends, deed diagnostics, cohorts, timing and sample funnels. Keep raw archives, the local DuckDB file and row-level snapshot CSVs private. The dashboard reads completed runs and launches a new analysis only through an explicit job action.

[Data sources](transaction-data-sources.md) · [Field dictionary](transaction-data-dictionary.md) · [Validation codes](transaction-validation-codes.md) · [Quality and nominal prices](transaction-quality-analysis.md) · [Parcel and sample funnels](transaction-matching-analysis.md) · [Inflation and time controls](transaction-inflation-analysis.md) · [ML readiness](transaction-ml-readiness.md) · [Phase 3.2 storage proposal](transaction-database-proposal.md)


## Verification

A frozen replay (ID `20261214T002647Z-079e4c15`) took 20.075 seconds and reproduced the rows of all 34 aggregate CSVs, including the two funnels and the annual overlap diagnostics. Comparing rows independently of CSV order allows ties in aggregate sort keys. The 2017 trial also reproduced the counts above.

Ruff formatting and lint passed. Strict mypy passed across 76 source, test and administration files. The repository pytest run with archived official PDF fixtures passed 68 tests and skipped 31 PostgreSQL-dependent cases. The new read-only enforcement case passed separately on a disposable PostgreSQL 17.12 loopback server. The remaining 30 legacy PostgreSQL integration cases were left out of the migration-free run. No migration was executed. The Streamlit agent API rendered the completed report, accepted municipality, page and parcel-ID changes, and reran without a job launch. Offline CLI checks also confirmed county-only completion when the configured comparison server was unreachable.
