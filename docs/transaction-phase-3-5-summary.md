# Phase 3.5 measured results

Executed December 14, 2026 (America/New_York). UTC directory names are dated December 15. Implementation: `historical-price-adjustment-v1`; frozen eligibility: `transaction-market-preview-v2`. Production classifications and schema were unchanged.

## Actual inputs and lineage

The selected Phase 3.4 report contains 467,576 canonical events. Recalculation retained **99,328 eligible events across 85,863 distinct parcels**, with one output row per event and legitimate repeat sales preserved. This matches this input's reference cohort; the code does not hardcode those totals.

- Market evidence: `data/reports/transactions/market-validation/20261215T003527Z-132f144e`
- Transaction source ID: **1**; SHA-256 `fd54fad552fb582e19b4c13f16d35877acea67193d56062064861a2d1340fbd9`
- Market manifest SHA-256: `90ecae093c4009d3f7faa86809aa62b3d25d30cfd9d68def746d6874eaadb3ba`
- Official index archive: `data/raw/transactions/price-indexes/20261215T005722Z-6632eaae`
- Index manifest SHA-256: `b6e5ecfcba0285672b052e7cb92efad19bf64020d32a5e2c411f90064b6afefe`
- Read-only listing supplement: `data/derived/transactions/price-listings/20261215T005724Z-17a44c50`
- Supplement: **350 listing links**, snapshot `1453:1453:`, `2026-12-14T19:57:24.843637-05:00`, PostgreSQL read-only `on`. Its row count is listing links, not market events.

No personal names or credentials occur in these exports. Identifiable event/parcel evidence stays in ignored local `private/` directories. Aggregate portable measurements are in [transaction-phase-3-5-measurements.json](transaction-phase-3-5-measurements.json).

## Reference and coverage

The latest complete shared reference is **2026Q3**. No substitute series was needed. FHFA Pittsburgh measures regional housing movement; Northeast CPI supplies the requested long purchasing-power history; Middle Atlantic CPI supplies the narrower regional sensitivity from its first full quarter, 2018Q1. See [source verification and limitations](transaction-price-adjustment.md).

| Series | Archived observation range | Complete-quarter range/count | Reference index |
|---|---|---|---:|
| FHFA Pittsburgh `ATNHPIUS38300Q` | 1975Q1–2026Q3; early missing values retained | 1976Q2–2026Q3 / 202 | 337.27 |
| Northeast CPI `CUUR0100SA0` | Jan 2012–Nov 2026 | 2012Q1–2026Q3 / 58 | 350.30166666666666666666666666666666666666666666667 |
| Middle Atlantic CPI `CUUR0120SA0` | Dec 2017–Nov 2026 | 2018Q1–2026Q3 / 34 | 134.84466666666666666666666666666666666666666666667 |

These are coverage dates of the selected archives, not claims that the Northeast series originated in 2012. Complete-quarter ranges contain the explicitly documented 2025Q4 gap.

| Measure | Adjusted events / median denominator | Unavailable | Matched nominal median | Adjusted median | Factor range (display rounded) |
|---|---:|---:|---:|---:|---:|
| FHFA Pittsburgh | 98,718 | 610 | $210,000.00 | $283,564.94 | 1–2.0492769474 |
| Northeast CPI | 96,658 | 2,670 | $209,000.00 | $249,240.93 | 1–1.4359489734 |
| Middle Atlantic CPI | 68,730 | 30,598 | $234,000.00 | $266,793.15 | 1–1.3380411665 |

Each row reconciles to 99,328. Every nominal/adjusted comparison uses identical sale IDs within that row. Different denominators mean the three adjusted medians should not be interpreted as comparisons on one common sample. Full 50-digit decimal factors are retained in the sale CSV and summary.

The gaps are substantive and were retained as nulls:

- **2026Q4: 610 events** lack FHFA coverage and a complete CPI quarter. December CPI was not in the snapshot.
- **2025Q4: 2,060 events** lack a complete quarter for both CPI series because October 2025 is missing. BLS documents the [appropriations-lapse impact and API missing-value marker](https://www.bls.gov/cpi/additional-resources/2025-federal-government-shutdown-impact-cpi-faq.htm). We did not impute October or average only two months.
- **2012Q1–2017Q4: 27,928 events** precede Middle Atlantic's first complete quarter. Its December 2017 base observation alone does not qualify 2017Q4.
- FHFA's missing 1975Q1–1976Q1 values are outside the sale cohort and cause no additional lost coverage.

On the identical **68,730 events / 62,763 parcels** covered by both CPI series from 2018Q1, nominal median is **$234,000.00**, Northeast-adjusted median **$266,297.94**, and Middle Atlantic-adjusted median **$266,793.15**. The median *paired* Middle Atlantic-minus-Northeast difference is **$553.91**, with event-level range **−$8,725.90 to $66,327.75**. This is an index sensitivity comparison, not a property valuation or causal estimate.

## D610 cutoff and area results

The membership cohort contained **46 events / 43 parcels**. Reapplying the actual dates retained **46 events / 43 parcels** strictly before listing: **0 missing cutoffs, 0 on the cutoff, 0 after it**. All 46 used document-publication cutoffs, not auction proxies. These results were measured from the separately frozen listing-date evidence; they were not inferred from the earlier membership count.

| Area evidence among pre-listing events | Events | Distinct parcels |
|---|---:|---:|
| Qualifying historical residential area | 0 | 0 |
| Later residential-area proxy | 44 | 41 |
| Neither usable historical area nor later proxy | 2 | 2 |

Historical/proxy intersection is **0 events**. All 46 have both FHFA and primary CPI adjustment coverage. Later observations do not satisfy historical feature readiness, and Phase 3.1B remains deferred.

## Reproducibility and runtime

The fresh run produced `data/reports/transactions/price-adjustments/20261215T005726Z-c7fcc18b/summary.json` in **17.813 seconds** of local workflow time. The final archived replay produced **`data/reports/transactions/price-adjustments/20261215T010622Z-31469eb3/summary.json`** in **17.982 seconds**. These timings include hashing, parsing all frozen events, Decimal calculations and DuckDB reports; they exclude preceding official downloads and listing-supplement retrieval.

Fresh and offline sale-level SHA-256 agree exactly:

`7c6cdf1b6a6376f79bb4cbdda1dacd9e215cd5574ebef9aacd0d7afce865bb06`

D610 evidence SHA-256:

`4b046fe85e422e1a164ee6d76ab2798d3e0f3a3e2406ea5c28348fa156c5accd`

Final output paths are relative to `data/reports/transactions/price-adjustments/20261215T010622Z-31469eb3/`: `manifest.json`, `summary.json`, `coverage.json`, `gaps.json`, `year_comparisons.json`, `cpi_sensitivity.json`, `d610.json`, `totals.json`, `private/adjusted-sales.csv`, `private/d610-events.csv`. Exact fresh and offline commands are in [the operations guide](transaction-price-adjustment.md#commands).

## Verification

Focused tests cover Decimal arithmetic/rounding and unchanged nominal values, quarter boundaries, sale versus recording date, CPI completeness and invalid/duplicate indexes, archive/source hash disagreement, duplicate canonical events, bundles, repeat sales, matched denominators, historical cutoff/vintage handling, pre-listing filtering, independent/overlapping area categories, deterministic replay, read-only SQL and dashboard/job controls.

Live Streamlit agent-API verification passed on localhost port 8525 for the Historical Transactions page, coverage, gap and annual tables, configuration toggle, database-skip/reference controls and explicit launch button. No jobs were launched by these interactions and no application warnings appeared in the server log. The temporary verification server was stopped afterward.

Full repository verification passed:

- `uv run ruff format .`: 160 files unchanged on the final check.
- `uv run ruff check .`: all checks passed.
- `uv run mypy --strict src tests`: 84 source files, no issues.
- `uv run mypy --strict src tests admin`: 104 source files, no issues.
- `uv run pytest --basetemp=.scratch/phase35-final -q`: **134 passed in 138.38 seconds**, with no skipped tests. PostgreSQL write tests used randomized schemas in a separate disposable local database; the cluster was stopped afterward.
- `git diff --check`: no whitespace errors (Git reported existing LF/CRLF conversion notices).

The test environment used these workspace-local settings to avoid Windows sandbox-cache and long temporary-path problems:

```powershell
$env:UV_CACHE_DIR="$PWD/.scratch/uv-cache"
$env:UV_NO_SYNC='1'
$env:TEST_POSTGRES_URL='postgresql+psycopg2://tx_test@127.0.0.1:55144/postgres'
$env:SHERIFF_TEST_PDF_DIR=(Resolve-Path .scratch).Path
uv run pytest --basetemp=.scratch/phase35-final -q
```

The test URL is a disposable local test role, not production configuration. Existing cached official county PDFs supplied the parser fixtures. Full test output is `.scratch/phase35-tests.log`; live UI verification is `.scratch/phase35_ui_smoke.py` with server output in `.scratch/phase35-streamlit*.log`.

## Remaining limits

No real-data input remains unavailable for this run. Missing index periods remain genuine gaps. The retrieved snapshots have no immutable provider release identifier; their availability is proven only by retrieval. Historical-cutoff runs earlier than that cannot claim contemporaneous index vintages. Regional FHFA adjustment does not establish individual appreciation or resolve the cohort's property-type/mortgage-coverage differences. Historical backfill, comparable-property selection, model training and hypothesis testing remain deferred.
