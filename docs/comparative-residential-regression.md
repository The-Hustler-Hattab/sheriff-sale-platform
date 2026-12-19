# Phase 4.6 — comparative residential market regression

This is an **exploratory retrospective association analysis**, not a causal estimate or leakage-verified historical forecast. The 2026Q3 FHFA vintage and historical assessment archive publication dates were not established as available at the historical sale dates. The prior countywide external validation was already inspected. Neither newly fitted model is independently validated; no auction prices are used, no outliers are automatically removed, and all earlier evidence and models remain frozen.

## Cohort and original study reconciliation

The frozen Phase 4.4–4.5 funnel reproduces **25,818 training events**, **37,491 countywide test events**, **286 sheriff-linked external events**, and **65 documented pre-listing events / 59 parcels**. For this analysis, the earlier Phase 3.1B latest-eligible-sale-per-parcel selection is applied **before** checking five-year assessment readiness. It reproduces the original **59 event IDs and 59 parcel IDs**, as well as the earlier recorded nominal price, FHFA-adjusted price and finished area. The 65-event external cohort retained repeat sales; this study selects one event per parcel. The nominal sheriff regression therefore also reproduces the prior 59-property nominal specification.

## Sheriff-specific relationship

For the same 59 latest eligible sales, simple OLS with an intercept gives an FHFA-adjusted slope of **$29.48 per square foot**, R² **0.0266**. The conventional two-sided interval is **−$17.84 to $76.80**, p=**0.2174**; the HC3 interval is **−$15.71 to $74.66**, p=**0.1967**. At α=0.05, the sheriff-specific test **fails to reject** a zero slope. This does not prove that the relationship is zero; the interval includes both negative and positive associations.

On identical 59 events, the nominal sensitivity slope is **$26.08 per square foot**, HC3 interval **−$12.63 to $64.78**, p=**0.1826**. The full intercept, standard error, t-statistic, p-value and confidence interval table is `sheriff-regression.csv`.

## Exploratory interaction

The supplementary comparison pools the prior county training and test events descriptively, so this new fit is not a holdout test. Sheriff-linked parcels are excluded from the county group. Both populations were restricted to common **municipality–sale-year strata**, then the initial common observed global area range (**600–2,810 sqft**); strata with no remaining observations in either group were removed. The resulting **56 common strata** contain **4,750 county events / 4,728 parcels** and **59 sheriff events / 59 parcels**. After selection, the actual global area range observed in both groups is **604–2,808 sqft**. The distributions are not identical, and this is not within-stratum size matching or a regression adjustment for municipality/year. Full geographic/year and area summaries are in `overlap-coverage.csv` and `size-overlap.csv`.

The fitted interaction uses area centered at **1,500 sqft**, a residential size inside the actual shared range, and parcel-clustered covariance:

| Contrast | Estimate per sqft | 95% clustered CI | Two-sided p |
|---|---:|---:|---:|
| County comparison slope | $202.21 | $193.12 to $211.30 | Underflow |
| Sheriff slope in interaction | $29.48 | −$12.48 to $71.44 | 0.1685 |
| Sheriff minus county slope | **−$172.73** | **−$215.67 to −$129.80** | **3.79×10⁻¹⁵** |

The directly tested interaction estimates different slopes; comparing whether two separate p-values cross 0.05 would not test that difference. The pooled cluster test uses all **4,787** parcel clusters for degrees of freedom, although only 59 are in the sheriff group. The small, nonrandom sheriff group, possible geographic/temporal dependence, unequal within-stratum size distributions and prior inspection make these exploratory standard errors and p-values potentially optimistic. Machine-reported zero p-values represent numerical underflow, not a probability mathematically equal to zero.

Estimated sheriff-minus-county price differences at common-support values are **−$9,453.77 at 1,105 sqft**, **−$60,928.65 at 1,403 sqft**, **−$77,683.90 at 1,500 sqft**, and **−$144,273.04 at 1,885.5 sqft**. The 1,105-sqft contrast has p=0.4457; these are model contrasts, not individual valuations or causal effects. The complete confidence intervals and p-values are in `interaction-contrasts.csv`. Contrasts are within the global common size range; they do not imply each municipality/year stratum has observations at each size.

## Prediction interpretation

The prior county model's external performance was already examined. On these 59 selected properties its MAE is **$136,507.34**. The newly fitted sheriff model's in-sample MAE is **$67,986.39**; this is **not** independent predictive validation and cannot be fairly compared as an out-of-sample performance estimate. The observed countywide relationship, the sheriff-specific slope, the between-group interaction and predictive accuracy are separate questions. Selection into listings, nonrandom assessment coverage, measurement age and omitted characteristics limit transferability. No new valuation dashboard or deployment is recommended from this analysis.

## Outputs and replay

`data/reports/transactions/comparative-residential/v3/` contains `summary.json`, `sheriff-regression.csv`, `interaction-results.json`, `interaction-contrasts.csv`, overlap and size tables, pseudonymous analysis data, five 300-dpi figures, methodology, dictionary, screenshot checklist and a reproducibility manifest. Pseudonyms, municipality, year and prices can remain linkable; keep the files local.

```powershell
uv run sheriff-pipeline transactions comparative-regression --evidence data/reports/transactions/countywide-residential/v11 --previous data/reports/transactions/countywide-regression/v3 --capstone data/reports/transactions/capstone-backfill/20261215T013744Z-e72082d2 --original data/reports/transactions/d610-research/phase36-41-42 --output data/reports/transactions/comparative-residential/replay
```

The command verifies frozen hashes and baseline counts, reproduces the 59 event/parcel pairs, checks property separation, applies overlap rules and fits the two-sided models. It performs no PostgreSQL access. The v3 and `replay-v3` manifests and **18 output hashes** matched exactly. Focused tests independently check the cluster contrast against Statsmodels, common-support filtering, membership and deterministic offline replay.

Final verification: **155 tests passed in 193.35 seconds** after the support-bound correction; Ruff and strict mypy passed for application, tests and admin. Database write tests used a separate disposable local PostgreSQL instance, stopped afterward. Full test log: `.scratch/comparative-final.log`.
