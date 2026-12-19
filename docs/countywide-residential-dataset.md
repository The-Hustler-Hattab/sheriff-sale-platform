# Phase 4.3 — countywide residential valuation data

This phase constructs data only. It does not fit a model, run a hypothesis test, modify production, or replace the archived 59-property D610 analysis. Countywide sales are a proposed training population for a future sheriff-listed property valuation, not evidence that the countywide population is representative of sheriff-listed properties. Model transportability and independent evaluation remain essential.

## Frozen baseline and historical matching

The v2 Phase 3.4 evidence reconciles **467,576 canonical events**; the verified Phase 3.5 file contains **99,328 eligible events / 85,863 parcels**, including **98,718 FHFA-adjustable events**, at frozen reference **2026Q3**. Event IDs are unique. These are recorded market sale prices, never sheriff auction prices. The projection reopens the county assessment archives, verifies archive and member hashes, deduplicates byte-identical members, and projects **19 distinct snapshots** onto every eligible or approved sheriff parcel using exact full county parcel IDs. It does not write to PostgreSQL.

For each sale, an as-of join selects the latest assessment observed on or before the sale. A conflicting latest observation is not replaced by an older convenient value. A row is retrospectively feature-ready only when that observation is unambiguous, residential (`R`), and has positive finished living area with positive market consideration. Later residential observations are labeled separately and never satisfy that condition. Age limits use calendar-year boundaries. The data retains all eligible events in `countywide-events.csv`; `countywide-residential-ready.csv` contains the retrospectively ready subset. Legitimate repeat sales remain as separate events.

| Assessment coverage | Events | Distinct parcels |
|---|---:|---:|
| Eligible frozen market events | 99,328 | 85,863 |
| Any prior observation | 77,858 | 69,908 |
| Prior unambiguous residential classification | 77,048 | 69,126 |
| Positive residential area, unrestricted prior age | **76,393** | **68,523** |
| At most one year old | 26,617 | 25,801 |
| At most three years old | 50,055 | 47,026 |
| At most five years old | 68,195 | 62,132 |

These are **retrospective observation-date matches**, not proven historical-availability matches. The earlier archive members were retrieved in December 2026; their actual original release dates were not established. On this conservative retrieval-evidence standard, **zero** of the 76,393 ready events have a source demonstrably retrieved before the sale day. This does not prove the assessments were unavailable at the time; it means this evidence cannot establish their availability. `as-of-vintage-train-test.csv` and `as-of-vintage-sheriff-validation.csv` therefore contain headers and zero rows. Obtain reliable contemporaneous release evidence before using this data for a historical forecasting backtest.

## Quality and targets

Of 99,328 eligible events, **21,470** lack any prior assessment; **20,918** of those have later residential-area proxy evidence. **810** have a latest prior nonresidential classification, **655** have a prior residential assessment with missing area, and **0** have nonpositive area in that group. No latest assessment conflicts, invalid eligible prices, or duplicate canonical event IDs were found. The v2 eligibility rules exclude bundle prices: its broader audit marked **27,632** events with a multi-parcel-consideration flag (1,214 remained excluded and 26,418 were routed to review), while the eligible cohort contains none.

The 76,393 retrospective-ready events contain **7,870 repeat events beyond the first per parcel**, across **7,374 parcels with repeat sales**. Missing ready-record attributes: six bedrooms and 628 bathroom-component values; none have missing municipality, year built or assessment year in the selected historical records. The fields remain descriptive and do not change area eligibility. IQR screens flagged **4,506 prices**, **3,251 areas** and **1,554 prices per square foot**; these overlapping flags identify review candidates and do not remove observations. Full denominators, quartiles and flags are in `data-quality.json` and the event dataset.

The frozen inventory contains **2,911 distinct approved sheriff-linked parcels** across document types. Of these, **603** have documented listing membership, including the separately reviewed October 2026 source. At the end of **2026-12-14 America/New_York**, using only assessment evidence demonstrably retrieved by that date, **603** have an assessment, **567** are classified residential and **564** have positive area and are feature-eligible for a future valuation. No prior market sale is required for these target properties. This is a feature-readiness count, not a model estimate. Auction outcomes and auction prices are not included.

## Holdout design and index timing

All **2,911 approved sheriff-linked parcels** are reserved from countywide training and testing. Among the unrestricted retrospective-ready events, the external sheriff-linked file contains **353 events / 326 parcels**. The remaining parcel-disjoint split uses **2022-01-01**: a parcel with any ready sale on/after the cutoff is assigned to test, with its earlier events withheld from training; parcels without later ready sales are assigned to training. This produces **25,818 retrospective training events / 24,911 parcels**, **45,622 retrospective testing events / 43,286 parcels**, and **4,600 earlier events / 4,411 test parcels** withheld. Overlap between training and testing parcels and between either partition and sheriff-linked parcels is **zero**. Counts refer to observations, not independent properties; 7,374 ready parcels have repeats.

These partitions demonstrate a reproducible split strategy but are not yet a leakage-verified historical forecasting experiment. `retrospective-train-test.csv` and `sheriff-validation.csv` preserve 2026Q3 FHFA/CPI retrospective values for descriptive comparison and carry the `feature_vintage_available_by_sale` flag. The stricter `as-of-vintage-*` files require demonstrated retrieval strictly before the sale day and contain **nominal prices only**; current evidence yields zero rows. Using the 2026 index vintage as if it were known at an earlier cutoff would leak future information. FHFA revisions and CPI release timing require dated contemporaneous vintages before using adjusted targets for a backtest. Source retrieval by a sale day is a conservative proof, not a claim that the publisher first released it that day. No model-ready historical availability is inferred from a filename or observation date.

## Outputs and execution

The completed output folder is `data/reports/transactions/countywide-residential/v11/`. It contains the countywide event and ready datasets, sheriff-listed feature targets, sheriff-linked external validation, separate retrospective and availability-verified splits, sample funnel, assessment-age coverage, quality metrics, geography/year table, data dictionary, screenshot checklist, train/test methodology and reproducibility summary. All rows use keyed pseudonyms; exact assessment dates and prices can still make records linkable. Keep them local. The 19-member projection manifest at `data/derived/transactions/county-assessments/v1/manifest.json` records original URLs, observation dates, retrieval timestamps and member/archive hashes; publication dates are null when unverified.

```powershell
# Rebuild the countywide projection from local archived snapshots into a new directory.
uv run sheriff-pipeline transactions county-assessments --evidence data/reports/transactions/market-validation/20261215T003527Z-132f144e --baseline data/reports/transactions/price-adjustments/20261215T010622Z-31469eb3 --inventory data/derived/transactions/capstone-discovery/inventory-v2 --source-manifest data/derived/transactions/capstone-assessments-v2/manifest.json --output data/derived/transactions/county-assessments/replay

# Rebuild the analysis from the already verified projection; no database or network access.
uv run sheriff-pipeline transactions countywide-dataset --evidence data/reports/transactions/market-validation/20261215T003527Z-132f144e --baseline data/reports/transactions/price-adjustments/20261215T010622Z-31469eb3 --inventory data/derived/transactions/capstone-discovery/inventory-v2 --listings data/derived/transactions/capstone-listings --projection data/derived/transactions/county-assessments/v1 --key data/derived/transactions/capstone-listings/pseudonym.key --valuation-date 2026-12-14 --split-date 2022-01-01 --output data/reports/transactions/countywide-residential/replay
```

The projection and analysis use temporary disk-backed DuckDB, one thread and bounded memory. The first 512 MB attempt exhausted memory while grouping characteristics; the final analysis uses a 1 GB DuckDB memory limit and disables insertion-order preservation. Source hashes, assessment member dates, canonical event uniqueness, baseline counts, parcel separation and deterministic output hashes are checked. Current frozen assessment intervals in this snapshot are all open-ended; inputs with closed intervals are rejected until explicit interval handling is implemented.

The full suite passed **150 tests in 182.34 seconds** using a separate disposable PostgreSQL instance, stopped afterward. Ruff and strict mypy passed. The full run preceded the final availability-guard and output-documentation changes; the focused countywide tests and static checks were rerun afterward. The focused tests exercise replay, date ordering, future-only assessments, classification changes, missing input and hash rejection.
