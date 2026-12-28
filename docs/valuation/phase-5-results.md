# Phase 5.0 • Allegheny County residential valuation

**Decision — retain the existing provider. Use the new candidate for private shadow research only.** XGBoost reduced error substantially on matching transactions. On 64 sheriff-linked market sales in 2026 it overestimated by $25,584 on average. Its 80% range contained just **35 of 64** sales. The range missed below the lower bound 20 times and above the upper bound nine times. That is the most relevant warning for the intended dashboard.

The 27 December 2026 local experiment predicts ordinary open-market consideration in nominal USD. No auction amounts entered the model. Read the [pre-fit contract](phase-5-contract.md) alongside this report. Earlier WGU analyses, their evidence and OLS publication remain separate.

## Evidence and data quality

The read-only snapshot and verified local inputs agreed on 584,996 properties, 510,313 source rows and 467,576 canonical events. The database classification of 101,192 eligible events predates the stricter reviewed transaction-market-preview-v2. The latter has 99,328 qualifying sales. The published transaction and assessment source hashes matched. No fresh untouched cohort was established.

| Disposition | Events |
|---|---:|
| No prior assessment, including 20,918 with later-only proxies | 21,470 |
| Nonresidential latest prior assessment | 810 |
| Missing area on a residential assessment | 655 |
| Retrospective residential-ready, 68,523 parcels | 76,393 |
| Of these, within five calendar years | 68,195 |
| Demonstrable assessment retrieval before the sale | 0 |

All 19 unique historical observations use the matching parcel and member hash. The last is dated 1 December 2020. The 2026 county test therefore has **no** assessments within five years. All 7,199 were kept to measure that limitation. Median assessment age was 533 days in development, 2,022 in the county test and 27 in the current shadow. This evaluates an old-feature experiment. It cannot establish the accuracy of a contemporaneous 2026 feed. No late characteristics were backfilled into an earlier observation. Exact historical release timing is unknown for assessments, sales and geographic assignments. Recorded strictly earlier is a proxy for availability.

Development median living area was 1,496 sq ft, versus 1,505 on county test, 1,403 externally and 1,387 for current eligible shadow subjects. Median prices were $215,000, $282,000 and $153,000 across the first three samples. Their median prices per sq ft were $148, $194 and $110. Development covers 165 assessment municipalities or wards and 16 use codes. Ten development observations lacked approved coordinates. Area was correlated with bath equivalents (0.73), total rooms (0.71) and bedrooms (0.63). Development retained 530 million-dollar sales and 78 sales below $10 per sq ft. No automated deletion by price, distress or unusual size. Development-only training target clipping at the 0.5th and 99.5th percentiles worsened validation MAE to $52,422.

The frozen and live approved sets each contain the same 2,911 properties. The earlier 603 documented listings include the October supplement. The current publication has 9,400 occurrences across listings and results, two more than the December development audit. Additional occurrences do not imply additional approved identities. There were no changes in the historical reference denominators.

### Allocation before model fitting

| Role | Events | Details |
|---|---:|---|
| Development | 53,011 | 51,764 parcels, through June 2025 |
| Independent calibration | 4,108 | Latest event per parcel gives 4,107 scores, July–December 2025 |
| County test | 7,199 | 7,196 parcels, January–October 2026 |
| Western geographic block | 4,096 | All years withheld, 385 tested in 2026 |
| Sheriff-linked external | 353 | 326 parcels across years, previously inspected population |
| Earlier repeat sales purged | 5,988 | Later parcel period takes precedence |
| Recording delays crossing cutoffs | 1,638 | Not available by period end |
| **Total** | **76,393** | Each historical event counted once |

Expanding folds validated July–June periods starting in 2022, 2023 and 2024 with 8,542, 7,914 and 8,064 validation events. The first development block had 28,491 events. Each fold uses a 90-day inner stopping block with separate parcels, and excludes recordings unavailable at fitting. Later development windows enter the subsequent fit. The fixed validation feature view is regenerated using only development sales preceding each fold. Training views share historical prefix computations. July 2025 freezes comparable information for the primary test. There is no sheriff participation in any fit, encoding, interval calibration, tuning or comparable pool.

## What the models used

The 71 ordered inputs below match the native encoder. The private dictionary lists distributions, availability, missingness, cardinality, source, units and exclusions per cohort. All 86 county columns including 21 archive-only fields are mapped in the private inventory and described in the [county dictionary](../assessment-data-dictionary.md) and [ingestion mapping](../assessment-database-architecture.md).

- Physical and derived inputs were `area, lot, bedrooms, full_baths, half_baths, rooms, stories, built, age, bath_eq, sqft_bed, bath_bed, building_lot, bed_density, age_band, size_band, assessment_days, fireplaces, garage, missing, subtype, style, exterior, roof, basement, grade, condition, cdu, hvac`.
- Geography used `latitude, longitude, downtown, grid, municipality, neighborhood, tract, zcta, school, district, zip`. School identifies a district, never a rating. District here is an assessment neighborhood code. The local planar approximation uses 52.6 and 69.1 miles per longitude and latitude degree. One unique county PIN and approved geographic assignments are required for coordinates. Static 2025 points and boundaries introduce retrospective geography risk.
- Calendar and market measures were `yr, mo, qtr, season_sin, season_cos, volume, market_ppsf, trend, tract_ppsf, hood_ppsf`. Tract and neighborhood unit prices are calculated inside the matching assessment municipality or ward.
- Comparable inputs were `comp_n, comp_median, comp_ppsf, comp_mean, comp_sd, comp_distance, comp_days, similarity, comp_estimate, available, nearest5, nearest10, nearest20, radius25, radius50, radius100, radius300, window90, window180, window365, window730`.

A three-mile bucket grid limits the search to adjacent cells. Require an eligible different property and PIN, positive area and price and both sale and recording strictly before the market cutoff. Use a 730-day lookback. Rank by miles plus elapsed years, absolute log area ratio, construction-year difference divided by 50, bedroom and bath gaps weighted by 0.25, subtype mismatch of one and condition mismatch of 0.4. Missing similarity components incur fallback penalties. The best 20 supply local summaries and inverse-one-plus-distance-and-penalty weights. Five sales support a unit-price estimate, otherwise use the municipality. Minimums of 1, 5 and 10 tied at $62,362 on validation. The standalone baseline uses the training median when both sources are missing. The trees retain missingness. The 90/180/365/730-day medians and quarter/half/one/three-mile counts describe different slices of this pool.

Invalid denominators remain missing. Unordered categories occurring fewer than five times in training and unknown levels map to missing. XGBoost uses categorical splits and CatBoost uses one-hot categories. No global target encoding. The comparison ridge uses development medians and standardization. The county feed does not establish reliable renovation dates, effective age, separate central air, total parking, finished basement area or building count. Garage counts refer only to basement garages. Owner, identity, legal, tax, deed, auction, debt, current public statistics, demographics and embedded sale information are excluded. Assessed values and prior market transfers are diagnostics only. The prior variant has sparse coverage because earlier cross-period sales were purged. No historically verified FHFA vintage exists for an adjusted prior-sale feature.

## Development results

The fixed 175-tree log-price ablation used 44,947 earlier events and 8,064 later events. Direct exponentiation in the ablation isolates group changes. The separate target study applied a training residual retransformation factor. The tuned log candidate uses the mean inner-stop observed-to-exponentiated ratio across folds.

| Feature group | Validation MAE |
|---|---:|
| Physical only | $68,929 |
| Add geography | $54,104 |
| Physical, geography, calendar and local market | $53,588 |
| Physical, geography and comparables | $51,682 |
| All primary inputs | $51,550 |
| Add assessment values, diagnostic only | $47,559 |
| Add prior sale and timing, diagnostic only | $51,608 |

Assessment values improved the diagnostic fit, but original publication timing and independence from the transaction remain unverified. The primary provider requires no subject sale history. On identical validation events nominal regression gave $51,263 MAE, log nominal $51,087, FHFA-adjusted $52,698, log adjusted $53,746 and a log comparable ratio $51,411. FHFA uses the retrospective Pittsburgh 2026Q3 release converted back to nominal for comparison. It cannot support a historical forecasting claim.

Smoke verification preceded an eight-trial standard run and a 50-trial seeded random search. The winning zero-based trial 4 achieved $48,122 mean three-fold MAE, with 313 trees after median stopping and a 1.032017 retransformation multiplier. XGBoost uses histogram splits, absolute log loss, depth 8, learning rate 0.09943, minimum child weight 23, 128 bins, row sample 0.9414 and column sample 0.8854. CatBoost is a fixed 325-tree, depth-7 challenger. Its correction was estimated on the first half of the last validation period. The held-out comparison below evaluates both on identical rows. No ensemble was fit.


## Locked evaluation

Bias is prediction minus observed consideration. Every eligible evaluation event is included. There are no performance-based removals. The Western block table uses the same 2026 dates as the county test. The sheriff groups overlap and should never be summed. Earlier sheriff sales can predate the county training observations and therefore measure retrospective model transfer. Only the 64-event 2026 comparison matches the final time window. Even those observations lack independently verified historical feature publication evidence.

| Cohort | Sales | XGB MAE | CatBoost MAE | XGB RMSE | R² | Bias | MdAPE | Within 20% |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| County | 7,199 | $54,539 | $56,250 | $118,524 | 0.806 | −$4,334 | 11.84% | 71.36% |
| Western block | 385 | $110,981 | $126,659 | $214,221 | 0.701 | −$48,590 | 20.21% | 49.87% |
| Sheriff-linked, all years | 353 | $43,980 | $44,605 | $60,665 | 0.778 | +$18,499 | 19.63% | 50.42% |
| Sheriff-linked, 2026 | 64 | $60,447 | $65,358 | $74,768 | 0.736 | +$25,584 | 21.94% | 45.31% |
| Documented pre-listing | 67 | $39,587 | $40,337 | $53,517 | 0.544 | +$20,762 | 21.27% | 49.25% |
| Latest ready pre-listing | 61 | $40,635 | $40,265 | $55,158 | 0.487 | +$21,792 | 21.65% | 45.90% |

XGBoost had lower MAE on the county test. The paired 95% parcel bootstrap interval for the improvement over CatBoost was $1,183 to $2,287. On the full sheriff sample it ran from −$1,375 to +$2,564, leaving no clear overall winner there. CatBoost narrowly led on the latest pre-listing subset. Repeats had little effect on county figures. Latest-only county MAE was $54,536 on 7,196 parcels. Parcel-weighted MAEs were $54,535 countywide and $44,913 externally. The 67 pre-listing events include two older assessments excluded from the previous 65-event cohort.

| Nominal MAE | County | All sheriff | Sheriff 2026 |
|---|---:|---:|---:|
| Development median | $168,841 | $97,478 | $90,253 |
| Median price per sq ft | $128,221 | $89,057 | $79,809 |
| Comparable estimator | $66,657 | $54,513 | $69,063 |
| Ridge | $64,750 | $54,353 | $69,213 |

### Like-for-like OLS comparison

The original v3 replay in FHFA Pittsburgh 2026Q3 dollars reproduced county MAE $105,559.60, RMSE $161,546.97 and R² 0.5997 on 37,491 events. The original 286 external events reproduced $122,200.50, $169,785.84, −0.1044 and +$82,342.54 mean error. The 65 pre-listing events reproduced $133,391.57, $178,878.69 and −2.0912.

For paired comparisons, reverse the archived adjustment by multiplying raw OLS by nominal divided by adjusted price. Only sales with a supplied factor enter that comparison. This is retrospective currency normalization using rounded archived amounts. No index value enters the new primary model. OLS retains its original fitting dates and training sample. Paired differences describe the two complete estimators and include differences in training information.

| Matched observations | n | OLS MAE | XGB MAE | Reduction | 95% interval for dollar reduction |
|---|---:|---:|---:|---:|---:|
| County | 6,644 | $102,258 | $54,434 | 46.8% | $45,626–$50,184 |
| Western block | 353 | $121,157 | $114,363 | 5.6% | −$4,046 to $18,200 |
| Sheriff-linked | 349 | $94,594 | $43,615 | 53.9% | $42,763–$60,253 |
| Sheriff-linked 2026 | 60 | $103,723 | $59,421 | 42.7% | $27,377–$62,724 |
| Pre-listing | 67 | $100,783 | $39,587 | 60.7% | $41,326–$81,742 |

Mean signed error fell from +$62,903 to +$18,092 on the 349 comparable sheriff events and from +$62,649 to +$23,689 on the 60 recent matched events. Ten external transactions exceeded the 95th percentile of absolute county model disagreements ($254,543). Their IDs stay private. Bootstrap intervals use 600 paired parcel resamples with seed 5017. They do not capture dependence among neighboring parcels, repeated model selection or future drift.

### Ranges and failure modes

The independent calibration sample had 4,107 parcels. Split conformal used finite-sample dollar absolute-error ranks giving half-widths $71,729.88 and $109,292.36. Direct quantile regression fits log-price tails at 10/90 and 5/95. Conformalized quantile regression only increases width if its ranked nonconformity score is positive. Here both corrections were zero. Direct quantiles tied the conformalized variant on later validation score and were selected before the final results. Split conformal had the worse 80% interval score ($281,549 versus $252,542). Each interval includes its point, rounds to cents and has a one-cent floor. All coverage results use those constraints.

| Cohort | Selected 80% | Median width | Selected 90% | Split 80% | Split 90% |
|---|---:|---:|---:|---:|---:|
| County | 79.5% | $136,293 | 92.4% | 78.7% | 89.3% |
| Western block | 74.8% | $237,653 | 88.8% | 60.0% | 73.2% |
| Sheriff-linked | 72.5% | $109,128 | 88.7% | 81.9% | 90.9% |
| Sheriff-linked 2026 | 54.7% | $126,147 | 84.4% | 68.8% | 85.9% |
| Pre-listing | 77.6% | $106,563 | 94.0% | 83.6% | 94.0% |
| Latest pre-listing | 80.3% | $106,798 | 93.4% | 82.0% | 82.0% |

The selected method remains frozen despite the alternative's higher external coverage. Among the 84 external transactions below $100,000, bias averaged +$34,343, median absolute percentage error was 50.6% and coverage was 52.4%. County sales above $800,000 (349) had bias −$152,598. These bands use realized prices and describe errors after the fact. They cannot serve as an inference-time correction. The 2026 external 95% bootstrap interval for mean signed error was +$8,866 to +$42,973. No guarantee of coverage applies under this shift.

Native TreeSHAP on 1,500 seeded county observations ranked the comparable-derived estimate, weighted comparable price, local unit price, municipal unit price and grade highest. See the private importance table and plots for the full ranking. Contributions add to the log prediction before the common retransformation factor. Correlated predictors can share importance. These are model associations, with no causal interpretation.


## Shadow ledger and model support

The scored version is `allegheny_residential_xgb_v1_bf6fcc73dfaa_105650729aa6`. The first digest identifies the native point trees and the second binds the complete configuration, including retransformation and intervals. No estimate was published. The 27 December shadow uses the latest verified 30 November observation and **separate rolling** market context through the October sale evidence. This is the only post-test use of newly observed non-sheriff sales. Data and model identity are part of the ledger. It is a current valuation, including on older occurrences.

| Scope | Verified properties | Estimated | Interpretation |
|---|---:|---:|---|
| All linked, including results | 2,911 | 2,737 | 94.0% overall and 100% of the 2,737 eligible properties |
| Frozen documented listings | 603 | 564 | Includes the supplemental October evidence |
| Published LISTINGS rows | 349 | 320 | 321 estimated occurrences among 419 advertisements |
| 4 January 2027, all document types | 351 | 322 | 323 estimated occurrences, including two results records |

These scopes overlap. Results alone do not establish a documented pre-listing date. Of 9,400 occurrence rows, 7,452 received a value, 1,443 lacked verified single-parcel identity, two were bundles, 457 had unsupported classes and 46 had invalid or missing area. At property grain, 160 nonresidential and 14 invalid-area subjects were suppressed. Of the 2,737 estimates, 2,350 had no eligible subject transfer in the 99,328-event reviewed archive. This includes 490 of the 564 documented listing estimates. Absence from this archive does not prove no prior transfer ever occurred.

Only single approved IDs with consistent current release dates and area, positive living area, class R, a current observation no older than five calendar years and model support of 300–12,437 sq ft qualify. If both coordinates and market fallback are unavailable, suppress. Training diagnostics grouped validation comparable counts at quartiles 619 and 1,612. Corresponding median percentage errors were 10.2%, 12.2% and 13.5%. Dense markets did not have smaller errors in these data. A group above the overall validation median, missing core evidence, absent coordinates or fewer than five comparables marks limited evidence. The rest receive moderate evidence. The ledger contains 1,919 limited, 818 moderate and 174 insufficient records. No high-evidence designation is justified. These are descriptive support categories. Their error rates are not individual probabilities.

Every estimated property has a point, bounds, basis, date, support, feature completeness, comparable summaries and signed log contributions. The ledger also carries the existing OLS point in FHFA 2026Q3 dollars. The December nominal price basis has no contemporaneous Q4 conversion. Differences remain blank and explicitly flagged. The paired historical disagreements are in a separate file. No individual comparison is inferred from a bundle.

## Engineering and reproducibility

Run from the repository root in Windows PowerShell. Use the original local evidence only. The default ML mode is thorough, targeting the completed `thorough-v2` run. The following read and verify existing artifacts. Verification recomputes the shadow numbers from the native files and reconciles cohort membership. No database access is involved.

~~~powershell
Set-Location 'C:\Users\moham\Documents\ChatGPT\sheriff-sale-platform'
uv run --locked --group ml sheriff-pipeline valuations ml audit
uv run --locked --group ml sheriff-pipeline valuations ml compare
uv run --locked --group ml sheriff-pipeline valuations ml verify
~~~

For a separate reproducibility run, use new IDs. Retain the exact dataset and manifest. The smoke mode only tests the fit loop. Train and calibrate are aliases for the coupled fit and freeze step. Model selection and scoring cannot be interleaved in that step. Standard mode uses eight trials and thorough mode uses fifty. Run IDs preserve completed checkpoints. Repeat the same command after interruption. Never repurpose an existing run for changed input data.

~~~powershell
uv run --locked --group ml sheriff-pipeline valuations ml build-dataset
uv run --locked --group ml sheriff-pipeline valuations ml run-all --mode smoke --run-id smoke-replay01
uv run --locked --group ml sheriff-pipeline valuations ml train --mode standard --run-id standard-replay01
uv run --locked --group ml sheriff-pipeline valuations ml tune --mode thorough --run-id replay01
uv run --locked --group ml sheriff-pipeline valuations ml calibrate --mode thorough --run-id replay01
uv run --locked --group ml sheriff-pipeline valuations ml evaluate --run-id replay01
uv run --locked --group ml sheriff-pipeline valuations ml score --run-id replay01 --scope sheriff-sales --dry-run
uv run --locked --group ml sheriff-pipeline valuations ml explain --run-id replay01
uv run --locked --group ml sheriff-pipeline valuations ml verify --run-id replay01
~~~

The equivalent single command is `uv run --locked --group ml sheriff-pipeline valuations ml run-all --mode thorough --run-id replay01`. Use the same frozen policy for replication. Never choose a new specification because it fares better on these already opened holdouts. For other source releases, create a new immutable dataset version, review membership and revalidate all source hashes first. The optional `snapshot --run-id evidence-new` command uses the configured `POSTGRES_URL` and `POSTGRES_SCHEMA` with repeatable-read, read-only enforcement. It does not switch training inputs automatically. No installation changes were made to public API, frontend or ingestion images.

### Private artifact index

- `data/avm/evidence-v3` and `projection-v2` contain the approved membership, read-only snapshot identity, archive projection, recording evidence and input hashes.
- `data/avm/dataset-v3` holds the cohort audit, property exclusions, occurrence and protected files, base population, feature views and hashes. Training uses the 53,011 rows with cohort development and validation false. The 96,024-row engineered table also contains separate validation views, held cohorts and ready shadow rows. Never train on the whole table.
- `data/avm/thorough-v2` contains the recomputed manifest, environment, reconciliation, winner and trial JSON files, native point, quantile and challenger files, frozen schema, validation scores, evaluation, subgroup tables, large disagreements, plots, data dictionary, field inventory, dated shadow files, model card and local registry. The native point model is about 1.63 MiB. The artifact manifest stores a source revision and per-file hashes because the checkout includes uncommitted work.
- All private data, model files, event-level scores and property explanations remain outside Git. Preserve the original study and use a new version for replacements. The archived `standard-v1` and `thorough-v1` experiments are evidence of the original search. The reconciled `thorough-v2` bundle is the evaluation authority.

### Integrity incident

On reconnection, the base parquet checksum differed from its original recorded hash. The cause is unknown. The original files were left intact. A new reconstruction from the verified projection, approved evidence, geography and price artifacts reproduced the current base file byte for byte. Every other original dataset hash passed. The normalized audit agreed and both directions of multiset comparison against the unchanged feature artifact returned zero differences across all projected columns and both views. The original feature SHA-256 is `c539843e33e205b21cc89f2d16ceb4a818087ae8f85d40831c7980983afdd314`. The reconciled base hash is `5e8c0322e9ebc814470e87afc1dcd1a87dca743717f747be93bcc10b52710df6`. Both histories and the superseded digest remain in the reconciliation record. Fifty trial configurations, seeds, fold scores and the winner were checked or preserved with the original run. There was no second optimization against the opened holdout.

### Compute and operations

The 20-logical-CPU host used eight fitting threads and local CPU training. Summed trial fitting time was 194.64 seconds across 150 fold fits. The final ablation, challenger, refit and calibration process took 45.67 seconds. Recorded peak process working sets were 682 MiB in the search process and 655 MiB during final refit. These exclude archive staging, inactivity, earlier failed attempts and system-wide memory. One native access error during standard training resolved on checkpoint resume. Threaded histogram refits can differ slightly despite seeded sampling. The winning trial MAE differed by about $0.40 between the separate standard and thorough searches. Reuse frozen native files for exact inference.

Rolling feature construction, scoring, native explanations and ledger creation took 10.64 seconds with a recorded 539 MiB peak locally. A fresh process reproduced all 2,737 points and 5,474 bounds to the cent in about 1.16 seconds from the stored rolling table, at 289 MiB peak before the separate membership audit. That audit reached 846 MiB. Treat these as local measurements only. For eventual deployment on a 3.3 GiB node, first benchmark an isolated batch with precomputed inputs, one or two threads, a 1 GiB memory budget and no overlapping ingestion. Keep archive reconstruction, training and full feature-table checks off that host. No GPU was used or tested.


## Prospective process and proposed integration

1. Preserve the 27 December ledger, upload nothing and record its SHA-256 with the input and model hashes. For each subsequent dated snapshot, verify publication IDs, approved single-parcel matches, file hashes, release timestamps and model version. Keep one immutable ledger per as-of date including suppressed rows. Archive the market and assessment releases at retrieval time. Do not retroactively change estimates when a sale arrives.
2. Match future ordinary v2 market recordings to the last eligible prior prediction using canonical property ID and verified PIN. Reject bundles, same-day evidence, sheriff transfers, ambiguous aliases and sales known at prediction time. Prespecify evaluation windows, report follow-up coverage and recording delays, and publish no private identifiers. Audit selection differences between properties with and without later market transactions.
3. Assess recency, overvaluation, low-price errors, spatial support and range misses on newly accrued data. Keep new sheriff outcomes isolated from selection and calibration. Prioritize genuinely dated 2021–2026 assessment releases, prospective release records and comparable support in sparse locations. Reassess calibration under drift on development data before another independent test. No switch to an interval based on this sheriff sample.
4. Only after explicit approval, stage a separate batch provider alongside the existing registry. Precompute estimates in bounded chunks, key caches on complete model version, source digests, feature schema and date, then verify identical shadow membership and rollback in an isolated copy. The existing publication feature projection is too narrow for this model. Add a versioned projection or precomputed batch import with provenance in a separately reviewed change. Keep the API a reader. No automatic training or promotion.
5. Retain the existing experimental OLS channel. If a later approved version regresses, switch back to the last verified publication and keep both histories. The present local run needs no database rollback or deployment.

### Database status

The configured source was `llc` at `144.202.30.99:30432`, application schema `sheriff_sale_platform`, with membership from `sheriff_sale_public.occurrences`. The application used the existing role through the project configuration. Access was repeatable-read and read-only. No missing privileges were observed. Local Parquet, native models, CSV and JSON artifacts are private files. Disposable local PostgreSQL schemas used for tests were separate.

| Operation | Target status |
|---|---|
| Ingestion | NOT REQUIRED |
| Publication | NOT REQUIRED |
| Roles and permissions | NOT REQUIRED |
| Historical database backfill | NOT REQUIRED |
| Database refresh | NOT REQUIRED |
| API availability changes | NOT REQUIRED |

No production SQL, migrations, grants, refresh, cloud storage writes, API changes, cluster changes, CI deployment changes or restart occurred. The ML valuations have no public API route. The task did not verify general live API health.


## Verification record

- Replayed original OLS and checked all 99,328 distinct eligible event keys, 86 county assessment columns, 19 historical snapshots, 2,911 approved IDs and fold role separation. Of the 76,393 observations, 294 had an assessment observed on the transaction date. These follow the original observation-date rule and have no proof of within-day assessment availability. The comparable engine excludes same-day transfers.
- Independently reloaded both native point models and the lower and upper quantile models. Predictions, selected bounds and event order reproduced exactly across the 7,937 unique evaluation rows. All six range variants satisfied the positive ordering constraint. Reloaded shadow estimates reproduced to cents, including all bounds. The integrated command resumed a sealed run without refitting.
- Verified all 82 registered private artifacts and confirmed that Git ignores the private dataset, ledger and native model. Registry SHA-256 `a53213c5d0ecf091d12d97cc63829069c00894a75a7609bc363ecdbdfdf76177`. Shadow CSV SHA-256 `004dd1bddf088933ecd92cd51e791efd7504f5f74895736c8bf61cd0f13ff899`.
- Ruff formatting and linting and strict mypy for 164 source files passed. The new tests exercise chronology, parcel conflicts, negative contamination cases, unknown categories, native reload, interval ranks and ordering, held-label invariance, immutable checkpointing and backward compatibility.

- The first interrupted full test attempt logged 18 failures and 48 errors during disposable database timeouts. A fresh loopback rerun had one failure in the notice-backfill PDF test. It inherited the operator's Azure backend despite creating its fixture locally. That test now sets its own local archive backend. No operator settings changed.
- Final `uv run pytest -ra` with `TEST_POSTGRES_URL` pointing only to a disposable loopback cluster and `SHERIFF_TEST_PDF_DIR` pointing to local official PDF fixtures completed in 219.74 seconds. **235 passed, 3 skipped, zero failures**. The opt-in research and valuation browser previews lacked `RESEARCH_PREVIEW_URL` and `VALUATION_PREVIEW_URL`. The worker-image test lacked `TEST_SHERIFF_IMAGE`. One existing Starlette test-client deprecation warning remains. The test cluster confirmed shutdown. Full private output is in `.scratch/avm-pytest3.log`.
