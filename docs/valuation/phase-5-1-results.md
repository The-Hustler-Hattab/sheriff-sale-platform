# Allegheny AVM 5.1–5.3 • December 27, 2026

## Decision

Keep the exact Phase 5.0 XGBoost bundle for **local experimental use**. The best eligible single model was already tuned over 50 trials. Its replacement threshold in [the frozen protocol](phase-5-1.md) was 1% lower mean development MAE with two fold wins. The equal blend won twice but improved only 0.77%. The weighted blend and ridge stack had only two forward folds after learning weights and neither cleared 1%. No new untouched sample exists. The reviewed 2026 sales cannot support a production decision.

No WGU, OLS, registry or original predictions were replaced. The original development MAE was $48,122. A new CPU fit of the same parameters averaged $48,132. Use the latter for paired development comparisons. The original saved model supplied all fixed XGBoost final predictions. The API reads PostgreSQL alone. All comparisons here are nominal USD. The original OLS benchmark uses FHFA 2026 Q3 dollars.

## Development

The three expanding parcel-separated folds used the same observations for both learners. CatBoost trial 7 won among 50. It used MAE on log prices, depth 7, Bayesian bootstrap, learning rate 0.1195, L2 1.536, random strength 0.606 and a 290-tree ceiling with 18 rounds of patience. Training-only categories were one-hot encoded without ordered target statistics. CatBoost was refit at the median stopping iteration. The two-input ridge stack shrinks toward equal weights. The weighted average used 62% XGBoost and 38% CatBoost from out-of-fold data. Meta-model estimates on the development folds used earlier folds only. Base-model tuning reused the development folds, so these comparisons are not nested validation.

| Development strategy | Mean MAE | Mean fold MdAPE under $100k |
|---|---:|---:|
| Log XGBoost with absolute loss | $48,132 | 50.9% |
| Tuned CatBoost | $48,768 | 49.6% |
| Equal blend | $47,762 | 50.6% |
| 10% comparable blend | $48,100 | 53.0% |
| Removing original fold multipliers | $48,220 | 46.6% |
| Dollar absolute loss | $49,620 | 51.9% |
| Pseudo-Huber | $48,876 | 52.6% |
| Median quantile | $51,169 | 55.4% |
| Bounded inverse-price weighting | $52,123 | 39.6% |
| Log residual vs comparable | $49,037 | 40.2% |
| Weighted blend, folds 2–3 | $47,925 | 49.6% |
| Ridge stack, folds 2–3 | $48,006 | 50.7% |
| Signed bias correction, folds 2–3 | $48,755 | 45.5% |
| Conditional retransformation, folds 2–3 | $49,038 | 49.9% |
| Specialist, folds 2–3 | $48,411 | 53.2% |

The specialist used earlier out-of-fold predictions below $160k and area under 2,500 ft². Actual price defined diagnostic groups only. The comparable residual sensitivity used a $200k fallback on missing comparable anchors. No property was discounted for sheriff linkage or dropped for high error.

An assessment sensitivity using total value, building value per ft² and both land and building shares produced fold MAEs $44,079, $43,692 and $46,636. Earlier municipal median market-to-total ratios with at least 30 observations produced $76,598, $80,265 and $83,444 on supported rows. Release timing remains unverified, so the value features remain excluded. Assessment age already enters the incumbent.

## Previously inspected outcomes

| Model or availability rule | County 7,199 MAE | Sheriff 353 MAE | 2026 sheriff 64 MAE | Recent bias |
|---|---:|---:|---:|---:|
| Fixed XGBoost, original and selected | $54,539 | $43,980 | $60,447 | +$25,584 |
| Without multiplier | $55,205 | $42,656 | $58,449 | +$17,544 |
| CatBoost | $55,758 | $43,991 | $62,065 | +$27,291 |
| Equal blend | $54,487 | $43,608 | $61,256 | +$26,437 |
| Weighted blend | $54,369 | $43,651 | $61,062 | +$26,232 |
| Ridge stack | $54,825 | $45,037 | $62,855 | +$31,982 |
| Monthly rolling | $54,846 | $44,258 | $62,489 | +$35,267 |
| Daily rolling | $54,947 | $44,300 | $62,853 | +$35,466 |
| Daily + 7 days | $54,993 | $44,360 | $62,460 | +$35,486 |
| Daily + 14 days | $54,967 | $44,392 | $62,325 | +$35,142 |
| Daily + 30 days | $54,743 | $43,922 | $61,845 | +$35,554 |
| Daily + 60 days | $54,724 | $42,812 | $61,278 | +$34,961 |
| Daily with January refit | $55,042 | $44,077 | $61,622 | +$35,092 |

County and sheriff R² were 0.806 and 0.778 for the incumbent, 0.777 and 0.779 for CatBoost and 0.798 and 0.783 for the weighted blend. The latter's paired 95% parcel bootstrap MAE improvement intervals were −$113 to +$428 and −$397 to +$1,113. Both span zero. The incumbent's median percentage errors were 11.84% and 19.63%, with 71.36% and 50.42% within 20%.

Rolling replay admits earlier non-sheriff market events including earlier evaluation events only after recording plus the stated delay, strictly before the sale day or first of month. Both identity keys are excluded. No conflicting mappings were found. The January 1, 2026 refit adds earlier recorded calibration sales for point estimates only and excludes evaluation parcels. This is one scheduled update, without recalibrating intervals on reused sales. All 7,552 matched events were retained. Historical observed dates precede or match sales, but exact publication dates, geography vintages and historical retrieval cannot be established. All county test assessments are older than five years. Older sheriff results are retrospective transport diagnostics, since the frozen model can postdate those sales. Only the 64 recent sheriff sales give a forward-time comparison for that population.

The 84 low-price sheriff sales cover 81 properties. MAE was $42,698, signed bias +$34,343 and MdAPE 50.62%. Removing the 1.032 multiplier reduced MdAPE to 48.28% and bias to +$31,257 while worsening county MAE. CatBoost reached 47.04%. Ten sales were below $25/ft², five had extreme area, eight had a use code other than 010 and 63 were not documented prelisting. These are review flags, not proof of bad labels. Only one had missing core features. The 48 predicted below $100k averaged +$4,958 error versus +$65,422 for 32 predicted at $100k–$200k. Condition code 4 had +$51,740 error across 25 observations versus +$25,817 for 49 with code 3. More nearby sales did not guarantee smaller bias. See bands.json for age, support, similarity, grade, location and subtype breakdowns.

## Range validity

Only development or the separate 4,107-parcel calibration group informed interval construction. Conditional methods use predicted strata with a pooled fallback below 100. Earlier-fold scaled residuals reached 82.1% then 80.2% at nominal 80%, and 91.0% then 90.3% at 90%. Transport performance deteriorated.

| Method | County coverage | Recent sheriff coverage | Recent median width | Recent interval score |
|---|---:|---:|---:|---:|
| Frozen quantile and CQR 80 | 79.5% | 54.7% | $126,147 | $246,139 |
| Split 80 | 78.7% | 68.8% | $143,460 | $274,991 |
| Asymmetric 80 | 78.7% | 67.2% | $142,075 | $265,840 |
| Normalized 80 | 78.6% | 51.6% | $118,497 | $279,853 |
| Price group 80 | 77.7% | 56.2% | $111,497 | $265,484 |
| Frozen quantile and CQR 90 | 92.4% | 84.4% | $196,011 | $267,571 |
| Asymmetric 90 | 89.3% | 87.5% | $219,177 | $320,886 |

The original 80 range covered 72.5% of all sheriff-linked sales, with 20.1% below and 7.4% above. The wider alternatives failed the recent coverage goal or increased interval score. No coverage guarantee is displayed.

Private machine-readable results in data/avm/phase51 include development.json, assessment.json, audit-low.json, bands.json, scores.json, drift.json, intervals.json and rolling-ranges.json. Scores include RMSE, signed error, tolerance rates and paired uncertainty. In interval output, over means actual below the lower bound and under means actual above the upper bound. Relative width is median width divided by actual price on each row before aggregation. Sparse group results are descriptive. See [operations and verification](phase-5-local.md).
