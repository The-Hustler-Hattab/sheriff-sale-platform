# Phase 3.1B — D610 historical sample backfill

This implementation keeps the completed Phase 3.5 run `20261215T010622Z-31469eb3` and its frozen `transaction-market-preview-v2` cohort fixed. It adds local, dated assessment evidence and independently reviewed original listing evidence. Production records, classifications, parcel approvals and schema are unchanged. Regression and model training remain deferred pending sample review.

## Baseline and comparisons

Before adding archives, a fresh offline replay reproduced **46 eligible pre-listing events / 43 parcels**, **zero strict historical-area matches**, and identical Phase 3.5 price evidence. Baseline replay: `data/reports/transactions/price-adjustments/20261215T012012Z-c2084bd6/summary.json`.

The frozen eligible population remains **99,328 events / 85,863 parcels**. Of these, **441 events / 400 parcels** have approved sheriff links. Before listing backfill, **395 events / 357 parcels** had results evidence without documented listing membership and were excluded from the primary capstone population.

| Scenario | Eligible pre-listing events / parcels | All events with prior usable area / parcels | Latest eligible sale selected first: usable sample |
|---|---:|---:|---:|
| Frozen baseline | 46 / 43 | 0 / 0 | 0 of 43 parcels |
| October 2017 trial under v2 | 46 / 43 | 31 / 29 | 29 of 43 |
| Assessment backfill only | 46 / 43 | 33 / 31 | 31 of 43 |
| Listing backfill only | 85 / 77 | 0 / 0 | 0 of 77 |
| Both together | 85 / 77 | 67 / 61 | **61 of 77** |

The October 2017 trial therefore reproduces the earlier **31 / 29** historical match count under the stricter v2 cohort, rather than assuming it transfers. Its latest-per-parcel median assessment age is **1,691 days**. Adding the other assessment vintages reduces the assessment-only primary sample median to **534 days**; with both backfills it is **500 days**.

No actual eligible event fell on or after its earliest documented listing cutoff in these cohorts. There were **zero auction-date-proxy-only events** and **zero latest-sale date ties**. The code reports these groups separately and excludes them from the primary sample when applicable. Results-only parcels never acquire a fabricated listing date.

## Age and selection-order sensitivity

Primary selection chooses the latest eligible pre-listing sale for each parcel **before** checking assessment availability. One event represents one parcel after this choice. Maximum ages use calendar-year intervals, not a fixed 365-day approximation.

| Scenario | Prior observation, unrestricted | At most 1 year | At most 3 years | At most 5 years |
|---|---:|---:|---:|---:|
| Baseline, selected 43 | 0 (43 lost) | 0 (43 lost) | 0 (43 lost) | 0 (43 lost) |
| October 2017 trial, selected 43 | 29 (14 lost) | 4 (39 lost) | 7 (36 lost) | 19 (24 lost) |
| Assessment only, selected 43 | 31 (12 lost) | 13 (30 lost) | 25 (18 lost) | 31 (12 lost) |
| Listing only, selected 77 | 0 (77 lost) | 0 (77 lost) | 0 (77 lost) | 0 (77 lost) |
| Both, selected 77 | **61 (16 lost)** | **24 (53 lost)** | **51 (26 lost)** | **59 (18 lost)** |

Selecting the latest sale **with usable historical area under the chosen age limit** instead changes the assessment-only counts to **31 / 14 / 26 / 31**, and combined counts to **61 / 28 / 52 / 59**, in unrestricted / 1 / 3 / 5 year order. Thus the alternative recovers four parcels at one year and one at three years in the combined scenario, by selecting earlier sales. It is a sensitivity analysis, not the primary selection rule.

Before selecting one sale per parcel, the combined area-qualified event/parcel counts are **67/61 unrestricted**, **29/28 at one year**, **57/52 at three years**, and **65/59 at five years**. The complete event/parcel funnel is saved separately from the primary-sample table.

Among the 77 primary selected parcels, **61** have usable prior area, **13** have only a usable later proxy, and **3** have neither. Later observations never substitute for historical area. A newer nonresidential or conflicting observation blocks use of an older residential value rather than being silently skipped.

## Assessment source findings

The official [county assessment catalog](https://data.wprdc.org/dataset/property-assessments) supplied selected 2016, 2017, 2019 and 2020 ZIP archives plus the already archived standalone 2017 CSV. Four additional ZIPs totaling **1,230,146,896 bytes** were archived through the existing content-addressed downloader. Twenty CSV members yielded **19 unique byte hashes** and observation dates from **2016-10-03 through 2020-12-01**. Only exact full-parcel memberships of approved sheriff properties were projected into local analytical files.

Key observations:

- The standalone SEP-2017 CSV actually observes **2017-10-01**; SHA-256 `8d2f4ef9dcfbb3ff845f4f9ba457230185117a165be19e7c4638aba78216e69e`; 578,149 distinct parcels.
- The files named `alleghenycountymasterfile05012017.csv` and `alleghenycountymasterfile06012017.csv` are byte-identical and both observe **2017-05-01**. They contribute once, not twice.
- `assessments1-17.csv` observes **2017-02-01**.
- Selected 2019 filenames generally describe the preceding month; for example, `2019-08-assessments.csv` observes **2019-09-01**.
- The latest historical archive member, `2020-11-assessments.csv`, observes **2020-12-01**.

The source manifest records every source URL, archive/member hash, actual observation date, row/parcel counts, retrieval time and catalog modification timestamp. Publication dates are explicitly null when undocumented. Catalog modification, ZIP filenames and local retrieval are not treated as proof of original member publication. This is a retrospective association sample, not a historical-availability backtest.

## Listing source findings

The read-only inventory had **24 results-only auction months, January 2025 through December 2026**. Official WordPress media discovery and the sheriff sale page returned 26 PDF candidates, including a previously unincorporated [October 2026 Sale List](https://sheriffalleghenycounty.com/wp-content/uploads/2026/09/Oct-2026-Sale-List.pdf). Search results labeled “Sheriff's Sale Listings” also pointed to results PDFs, so search labels were not accepted as document-type evidence.

The October PDF was checked from its contents and metadata:

- Auction date: **2026-10-05**; 79 PDF pages; 373 parsed sale records; no blocking extraction findings.
- Official attachment publication: **2026-09-09 17:13:01 UTC**.
- PDF creation/modification: **2026-09-09 13:10:53 / 13:11:22 Eastern**, before the auction.
- Status counts: 356 active, 13 stayed, 3 postponed and one completed September carryover, `19SEP26`, with no sale price.
- SHA-256: `a49d3bf746480513765ae47cf1dc79d7a8bca826881a2e493cc49c5d6301a24f`.

The existing parser promotes any document containing a completed row to RESULTS. The source review records that discrepancy and accepts this document as the original pre-auction listing based on its official attachment, file dates and predominantly active content. The production parser/classifications were not changed. The review is retained in the source manifest for capstone review.

Of **389 printed parcel occurrences**, **341** reused an unambiguous existing approved link through exact case number plus the repository's reversible printed-parcel key. **48** unresolved occurrences were excluded; **0** had competing approved matches. These links cover **339 distinct parcels**, of which **254** gain documented listing evidence. Within the frozen eligible transaction cohort, the increase is **39 events / 34 parcels**. Listing revisions collapse to one earliest cutoff per parcel; repeated appearances cannot multiply event counts.

After this addition, **356 eligible events / 323 parcels** still have only results evidence. Their auction dates remain a separate proxy, not a primary listing cutoff. The 23 remaining auction months lack an incorporated original listing in the discovered sources; the October recovery does not imply all October parcels were resolved.

In a separately labeled results-only auction-date comparison, **283 events / 256 parcels** precede their earliest recorded result-auction date, **0** occur on it, and **73 events / 73 parcels** follow it. None enters the primary sample without documented listing evidence. Parcel counts across these timing groups can overlap because repeat sales are preserved. See `results_only_proxy.json`.

## Coverage and most useful missing sources

Combined primary historical-area coverage by sale year:

| Sale year | Selected parcels | Usable prior area |
|---|---:|---:|
| 2012 | 2 | 0 |
| 2013 | 3 | 0 |
| 2014 | 1 | 0 |
| 2015 | 2 | 0 |
| 2016 | 6 | 0 |
| 2017 | 7 | 7 |
| 2018 | 6 | 5 |
| 2019 | 1 | 1 |
| 2020 | 4 | 4 |
| 2021 | 10 | 10 |
| 2022 | 16 | 16 |
| 2023 | 9 | 8 |
| 2024 | 6 | 6 |
| 2025 | 2 | 2 |
| 2026 | 2 | 2 |

Full municipality and join-stage tables are included in `coverage.json` and `join_coverage.json`. Examples of unrestricted losses: Penn Hills retains **5/8**, West Mifflin **2/4**, Coraopolis **1/2**, and Monroeville **2/3**. Geographic labels come from approved current assessment/sheriff geography and are descriptive; they are not asserted to be historical municipal-boundary observations.

Most useful additional sources, ranked by measured gaps:

1. **Dated assessment snapshots immediately before the 2012–2016 sales.** Fourteen selected sales predate the earliest available observation, October 3, 2016. Earlier records could address most of the unrestricted sample loss.
2. **Snapshots near the 2022–2024 sales.** The one-year rule loses all 16 selected 2022 sales, all nine 2023 sales and all six 2024 sales. Late-2021 through 2024 vintages closest to each sale are the strongest recency priority. Exact private sale/assessment dates support targeted requests; aggregate priorities are exported.
3. **2018 and mid-2019 observations**, plus 2025–2026 observations, fill intervening age gaps. The selected official historical catalog did not expose these missing vintages. A current 2026 observation cannot be backdated.
4. **Original December 2025 listings**, then **August 2025**, **October 2025**, **April 2025** and **June 2025**. After the October 2026 recovery, these result-month groups contain respectively **48, 44, 42, 40 and 40** distinct eligible parcels still lacking any documented listing. Groups overlap; do not sum them or treat them as guaranteed sample gains. Verified original listings, approved links and strict pre-listing dates are still required.

## Data and reproducibility

The primary output is a pseudonymous dataset with one row for each accepted latest-per-parcel sale, retaining nominal consideration, available FHFA/Northeast/Middle Atlantic prices, index-null reasons, reference quarter, sale/assessment/listing dates, assessment age, source hashes and municipality. The broader selected-candidate dataset retains rejected feature rows and an `accepted` flag.

All **77** combined primary candidates remain in the candidate file even though **21** lack Middle Atlantic coverage. **Seven of the 61 accepted observations** lack that sensitivity index and are still retained. Missing adjusted prices never affect membership or feature acceptance. FHFA and primary CPI cover all 77 candidates.

Event and parcel IDs are replaced by keyed HMAC pseudonyms. The stable private key is stored with the local listing supplement; raw identifiers remain only in private evidence. These files omit names, addresses, case numbers and credentials, but dates, prices and municipality remain potentially linkable. They are de-identified research files, not a claim of anonymity; keep them local.

Final report: `data/reports/transactions/capstone-backfill/20261215T013744Z-e72082d2/summary.json`. Local analysis/reconciliation runtime was **6.914 seconds**, excluding discovery, downloads and CSV-member projection. All analysis CSV hashes matched the preceding completed run `20261215T013518Z-d8650985` exactly.

Within that final directory:

- `primary-sample.csv`: **61 accepted observations**, primary latest-eligible selection, unrestricted prior observation.
- `analysis-both-latest_eligible-unrestricted.csv`: all **77 selected candidates**, including excluded features and proxy flags.
- `analysis-<scenario>-<selection>-<age>.csv`: all five scenarios, both selection policies and four age policies.
- `funnel.json`, `comparisons.json`, `coverage.json`, `join_coverage.json`: event/parcel denominators, age losses, selection sensitivity and geographic/year coverage.
- `source-manifest.json`: source URLs, hashes, dates, review decisions and baseline lineage.
- `listing_priorities.json`, `assessment_priorities.json`: measured source gaps.
- `private/<scenario>-events.csv`: canonical event/parcel evidence before de-identification and latest-sale selection.

Primary-sample SHA-256: `d3cfb96c3dbd59ce6ae491510e3d86164b4f757652bee65a3f6fbf88e6477d58`.

Source archives and private datasets remain excluded from Git. Portable aggregate JSON reports beside this document contain no parcel/event identifiers. The chosen baseline transaction source remains ID 1, SHA-256 `fd54fad552fb582e19b4c13f16d35877acea67193d56062064861a2d1340fbd9`; no transaction eligibility was recomputed or altered by the backfill.

```powershell
# Local replay: no database connection or network request.
uv run sheriff-pipeline transactions capstone-backfill --baseline data/reports/transactions/price-adjustments/20261215T010622Z-31469eb3 --inventory data/derived/transactions/capstone-discovery/inventory-v2 --assessments data/derived/transactions/capstone-assessments-v2 --listings data/derived/transactions/capstone-listings

# Optional new read-only inventory; use a new output directory.
uv run sheriff-pipeline transactions capstone-inventory --output data/derived/transactions/capstone-inventory-new

# Rebuild assessment projection from locally archived CSV/ZIP inputs.
uv run sheriff-pipeline transactions capstone-project-assessments --inventory data/derived/transactions/capstone-discovery/inventory-v2 --output data/derived/transactions/capstone-assessments-replay

# Rebuild reviewed PDF links without approving or writing production links.
uv run sheriff-pipeline transactions capstone-link-listings --inventory data/derived/transactions/capstone-discovery/inventory-v2 --verified-documents data/derived/transactions/capstone-discovery/verified-listings.json --output data/derived/transactions/capstone-listings-replay
```

The module uses the existing archive service, extraction service, parcel-key normalization, read-only PostgreSQL snapshot helper and bounded disk-backed DuckDB convention. Baseline hashes, supplemental hashes, cohort totals, event uniqueness and frozen rule identity are checked before analysis. Same-day latest-sale ties are excluded and reported; conflicting links and ambiguous latest assessment values are not arbitrarily resolved.

## Verification

Focused fixtures cover duplicate/revised listing occurrences, repeat sales, strict same-day listing cutoffs, ambiguous same-day latest sales, competing approved parcel links, later-only assessments, newer nonresidential observations, selection before feature availability, null index retention, altered source hashes, deterministic replay and read-only inventory collection. The production PostgreSQL operations were read-only exports. Write tests run against a separate disposable local PostgreSQL database.

Ruff formatting/linting and strict mypy passed (88 application/test source files; 108 including admin). The real archived analysis reproduces all 41 analysis CSV hashes exactly, including the primary sample. No new dashboard behavior was introduced in this phase; existing dashboard tests remain part of the full suite.

The final full suite passed **140 tests in 148.30 seconds**, with no skips. The initial run had 139 passes and one Windows filesystem permission failure in the existing atomic archive test; that test passed alone and the full suite passed with the shorter temporary directory below. The disposable PostgreSQL cluster was stopped after testing. Final focused capstone tests also passed after the results-only proxy reporting addition.

```powershell
$env:UV_CACHE_DIR="$PWD/.scratch/uv-cache"
$env:UV_NO_SYNC='1'
$env:TEST_POSTGRES_URL='postgresql+psycopg2://tx_test@127.0.0.1:55144/postgres'
$env:SHERIFF_TEST_PDF_DIR=(Resolve-Path .scratch).Path
uv run ruff format .
uv run ruff check .
uv run mypy --strict src tests
uv run mypy --strict src tests admin
uv run pytest --basetemp=.scratch/b2 -q
```

The test URL identifies only the disposable local test database. Test log: `.scratch/phase31b-verified-tests.log`. All source discovery, downloads, projection and PDF review were completed locally or against official public endpoints; no production writes or migrations were executed.
