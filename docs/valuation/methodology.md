# Experimental residential market benchmark

The [versioned coefficient manifest](../../src/sheriff_pipeline/valuations/countywide_ols_fhfa_2026q3_v1.json) defines one ordinary residential market-sale benchmark in Pittsburgh FHFA 2026 Q3 dollars. The scorer reads the full-precision slope and intercept as decimal strings, multiplies finished square feet by the slope and adds the intercept once. It rounds the final amount to cents, half up. At 1,500 sq ft the result is $289,000.73, displayed as $289,000. The archived evaluation, coefficients and price basis remain frozen.

## Parcel and feature evidence

The publication selects a single printed parcel with an approved match to an active county parcel and the corresponding published assessment source. It uses the dated observation from that release. A more recent invalid observation suppresses the result. Unknown identities and bundles receive an occurrence-level explanation. No sale history is required. Historical months use the assessment actually available at calculation time. This release does not provide historical auction-time estimates.

The initial freshness window is five calendar years from the run date, consistent with the paper's maximum age. The job rejects future dates, missing or invalid areas, unsupported classes, extrapolation and nonpositive estimates. The 25,818 training sales on 24,911 parcels span 320–10,201 finished sq ft. Just 17 training sales had at most 500 sq ft and 164 had at least 5,000. Even within the observed bounds, support is sparse near the extremes. The earlier 101,192 classification and 99,328 market-preview events preceded the model's feature and cohort filters.

## Historical error range

The verified v3 analysis table contains 37,491 countywide test events and 286 external sheriff-linked events on 264 parcels. Training, test and external parcels are disjoint. Each external event has a unique transaction key, positive area, positive adjusted price and positive raw prediction. All 286 passed. The private county-PARID mapping excludes every sale of the subject parcel. Each remaining parcel receives a weight of one, divided across its remaining observations. The inverse weighted CDF of the log observed/predicted ratio supplies the signed 10th and 90th percentiles. Applying their exponentials to the unrounded point yields two independently rounded bounds.

The initial minimum is 100 other reference parcels. Unverified subject exclusion, insufficient observations and unusable bounds produce a point with blank bounds and a reason. The reference percentiles and observed historical coverage describe different quantities. The 65 pre-listing events belong to the 286-event sample. The table counts each evaluated event once within a row. Parcels can occur in more than one size band.

| Held-out group | Events | Parcels | Within range | Below | Above | Median width | Mean prediction minus observed |
|---|---:|---:|---:|---:|---:|---:|---:|
| Sheriff-linked | 286 | 264 | 80.07% | 27 | 30 | $277,294.95 | +$82,342.54 |
| Documented pre-listing | 65 | 59 | 75.38% | 8 | 8 | $277,294.95 | +$99,474.46 |
| Under 1,000 sq ft | 39 | 34 | 64.10% | 0 | 14 | $134,345.40 | −$19,449.63 |
| 1,000–1,999 sq ft | 190 | 175 | 84.74% | 14 | 15 | $267,965.35 | +$63,879.44 |
| At least 2,000 sq ft | 57 | 55 | 75.44% | 13 | 1 | $521,535.60 | +$213,533.45 |

Countywide test MAE was $105,559.60 and R² was 0.5997. Sheriff-linked MAE was $122,200.50 and R² was −0.1044. Pre-listing MAE was $133,391.57 and R² was −2.0912. Training median price per square foot had lower sheriff-linked MAE and RMSE. V1 retains the requested model and its observed overestimation. It omits location, physical condition, renovations and occupancy. The reference set has already been inspected and historical feature vintages were unverified. Future individual errors may extend beyond both bounds.

An assessment, liens, debt, an opening bid, an auction result and resale proceeds each have different meanings. Use the dated experimental point and range for independent research. [Frozen study and archive replay](../countywide-regression.md)

