# Phase 4.4–4.5: countywide retrospective regression

This analysis uses the frozen Phase 4.3 `v11` dataset and is **retrospective**, not a leakage-verified historical forecast. The observed assessment dates precede sales, but the archive vintages were retrieved later; the 2026Q3 FHFA index vintage was also retrieved after the historical sales. The existing 59-property regression and all frozen evidence are unchanged. Production PostgreSQL is not accessed.

The specification was written before fitting: OLS with an intercept, finished living area as the only predictor, 2026Q3 FHFA Pittsburgh adjusted market consideration as the target, assessments at most five calendar years old, two-sided α=0.05, and parcel-clustered standard errors for primary inference. Repeat market sales are retained. No auction prices, automatic outlier exclusions, or extra independent variables enter the model. The association is not a causal effect.

## Frozen sample and model

The verified v11 baseline has 99,328 v2 eligible events, 76,393 retrospective residential-ready events across 68,523 parcels, and 68,195 within five years. All 2,911 approved sheriff-linked parcels are reserved. The frozen unrestricted external holdout contains 353 events across 326 parcels, and there are 564 documented-listing valuation-ready targets.

After the specified five-year/FHFA filters:

| Cohort | Events | Distinct parcels |
|---|---:|---:|
| Countywide training | 25,818 | 24,911 |
| Countywide chronological test | 37,491 | 36,163 |
| All sheriff-linked external | 286 | 264 |
| Documented listing subset | 65 | 59 |
| Documented pre-listing subset | 65 | 59 |

The external pre-listing event IDs were reconstructed from the verified listing and market evidence, rather than inferred from auction results. These 65 events cover the same 59 parcels as the earlier one-sale-per-parcel D610 sample; they retain eligible repeats. The listing and pre-listing event sets happen to coincide after these filters. Training, test and sheriff parcel sets are disjoint.

The fitted training equation is **FHFA-adjusted price = −$107,728.06 + $264.49 × finished square feet**. The slope represents an estimated **$26,448.59 difference per additional 100 square feet**, not an individual-property causal effect. The parcel-clustered slope standard error is $3.30, 95% CI **$258.02–$270.95 per square foot**; the clustered two-sided p-value underflows machine precision (reported as zero in machine-readable output, not literally zero). At α=0.05, reject the null of zero slope for this retrospective training relationship. Training R² is **0.6065**. Conventional and HC3 standard errors, intervals, t-statistics and both conventional and clustered F tests are preserved in the results files.

## Diagnostics and evaluation

RESET, Breusch–Pagan and Jarque–Bera identify departures from the simple linear, constant-variance and normal-residual assumptions; formal tests on this large sample are highly sensitive. The training set contains 907 repeat events beyond the number of distinct parcels. Parcel clustering accounts for within-parcel covariance, but not all geographic or temporal dependence. At prespecified screening thresholds, 1,407 events exceed Cook's 4/n threshold, 1,433 exceed the 4/n leverage threshold, and 397 have absolute externally studentized residual greater than 3. Flags can overlap; no event is automatically removed. The regression-plot confidence band is the **conventional** 95% mean band, not a cluster-robust band.

| Retrospective holdout | OLS MAE | OLS RMSE | OLS R² | Mean signed error* |
|---|---:|---:|---:|---:|
| Countywide test | $105,559.60 | $161,546.97 | 0.5997 | −$6,490.05 |
| All sheriff-linked | $122,200.50 | $169,785.84 | −0.1044 | +$82,342.54 |
| Documented listing / pre-listing | $133,391.57 | $178,878.69 | −2.0912 | +$99,474.46 |

*Prediction minus observed market price.* Negative external R² means worse squared error than the external cohort's own mean benchmark; it does not mean a negative correlation. In the countywide test, the training-derived median-price baseline MAE was $156,756.07 and the training-derived median-price-per-square-foot baseline MAE was $105,824.34. On all sheriff-linked validation events, the latter baseline had **$119,536.07 MAE and $156,014.83 RMSE**, both lower than OLS. Six countywide test predictions were nonpositive. These outcomes do not support treating the model as a reliable deployed sheriff-property valuation tool.

The countywide test median was 1,485 square feet and $279,702.98 FHFA-adjusted; the all-sheriff validation median was 1,403 square feet and $190,248.22. Listing evidence, assessment availability, geography and transaction selection may differ systematically. The observed external performance is useful evidence of limited transfer to this particular held-out cohort, not proof of performance on every sheriff-listed property.

The one-year age sensitivity has 22,484 training events and a clustered slope of $266.92 per square foot. Three-year, five-year and unrestricted prior-age training samples happen to coincide at 25,818 events in the frozen pre-2022 training partition. The one-latest-sale-per-parcel sensitivity has 24,911 events and a slope of $263.99. Nominal and CPI sensitivity comparisons use identical event IDs within each comparison; the Middle Atlantic matched sample has 20,261 events. See `sensitivity.csv` for all intervals, p-values and R². No choice was changed based on significance or performance.

## Outputs and replay

The versioned local report is `data/reports/transactions/countywide-regression/v3/`. It contains the de-identified analysis dataset, dictionary, sample funnel, descriptive and geographic summaries, conventional/HC3/clustered results, diagnostics and influence table, training-baseline and subgroup performance, sheriff external-validation report, sensitivity table, charts, methodology, screenshot checklist and manifest. Pseudonyms, municipality and prices remain potentially linkable and should stay local.

```powershell
uv run sheriff-pipeline transactions countywide-regression --evidence data/reports/transactions/countywide-residential/v11 --baseline data/reports/transactions/price-adjustments/20261215T010622Z-31469eb3 --inventory data/derived/transactions/capstone-discovery/inventory-v2 --assessments data/derived/transactions/capstone-assessments-v2 --listings data/derived/transactions/capstone-listings --output data/reports/transactions/countywide-regression/replay
```

The workflow verifies frozen input hashes and denominators, checks parcel separation and sale/assessment chronology, reconstructs documented pre-listing membership, and records package versions and output hashes. The named v3 and `replay-v3` runs produced identical manifests and **39 output hashes**. The focused tests also independently recompute the OLS slope and finite-sample-corrected cluster sandwich standard error. No production access is needed for replay.

Verification completed with **152 tests passing in 186.56 seconds**, Ruff formatting/linting, and strict mypy for `src tests` and `src tests admin`. Database write tests used a separate disposable local PostgreSQL instance, which was stopped afterward. The full test output is `.scratch/county-regression-tests.log`.
