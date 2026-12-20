# Valuation audit and development sign-off

## Why every estimate was empty

The local investor app is Nuxt in `apps/web`. Its original `PropertyReport.vue` selected “Market value estimate unavailable” and “A validated valuation has yet to be published for this parcel” whenever the returned estimate was null. Cards fell back to county assessed value. FastAPI in `src/sheriff_public/api.py` read the allowlisted Card, Detail and Valuation projections in `models.py` through `queries.py`. The publication's `listings` view in `001-publication.sql` left-joined the operator-owned validated `valuations` table on the county property ID. The original development publication had **zero rows** in that table. All 9,398 occurrences consequently had null estimates. Approved identity and current assessment matching worked for 2,911 distinct properties.

The frozen OLS research already existed. Its research command in `transactions/county_regression.py` produced countywide and sheriff-linked evaluation artifacts, including the v3 coefficients and the historical error observations. Neither that research command, the existing refresh SQL, nor a scheduled job published parcel predictions into the app. There was no hidden collection of validated figures suppressed by the frontend. Poor sheriff-linked external performance also gives a substantive reason to retain the validated publication gate. The local checkout contained both the investor app and private Streamlit administration. The working branch at investigation was main.

## Before and after

The source database contained **584,996 canonical county properties**, counted using a read-only connection. The loopback development copy carries the public projections and has zero rows in its separate underlying canonical property table. Its 9,398 occurrence rows contain 3,490 distinct printed parcel strings before identity resolution. Those strings can be aliases. The denominator for evaluated properties is the 2,911 distinct approved county identities in the publication.

| Measure | Latest advertisements, January 2027 | All published months |
|---|---:|---:|
| Listing occurrences | 419 | 9,398 |
| Verified distinct properties | 349 | 2,911 |
| Residential distinct properties | 322 | 2,751 |
| Existing or published valuations before | 0 | 0 |
| Eligible distinct properties with a point and range after | 320 | 2,737 |
| Experimental occurrences with a point and range | 321 | 7,450 |
| Point only / stale / failed / validated visible | 0 / 0 / 0 / 0 | 0 / 0 / 0 / 0 |
| Occurrences with no visible estimate after | 98 | 1,948 |
| Verified properties with no estimate after | 29 | 174 |
| Coverage of occurrences | 76.61% | 79.27% |
| Coverage of verified distinct properties | 91.69% | 94.02% |

All eligible development properties received both a point and a range. Of the 1,948 other occurrences, 1,443 lack a verified single-parcel identity, two represent bundles, 457 occurrences (160 linked properties) have unsupported property classes, and 46 (14 linked residential properties) lack finished area. Repeated advertisements explain the difference between parcel and occurrence counts. Each bundle retains its printed parcel identifiers and blank combined estimate.

## Traceable examples

| Public listing / property | Observation | Exact point | Historical bounds | Result |
|---|---|---:|---:|---|
| 1 / 370870 | 1,809 finished sq ft, 2026-11-30 | $370,726.86 | $101,628.50–$491,992.67 | Experimental in Pittsburgh FHFA 2026 Q3 dollars. The detail rounds the point to $371,000. |
| 35 / 357616 | Finished area missing, 2026-11-30 | blank | blank | The API returns `missing_living_area`. The detail explains the missing county observation. |
| 1 / 370870, controlled dry run | Same dated input, minimum increased to 265 other parcels | $370,726.86 | blank | `insufficient_reference_parcels`. No real active row had point-only status. The isolated replacement-provider test verifies switching to point-only output. |

Both live examples used `countywide_ols_fhfa_2026q3_v1` for eligibility. The published supported row was initially calculated on December 19, 2026 Eastern time. Unavailable public points and bounds stay null. Exact SQL values, API responses and export values were cross-checked. The supported and missing-area detail pages were opened in Edge. [Two-row workbook](examples/january-examples.xlsx) · [CSV](examples/january-examples.csv) · [Supported detail screenshot](examples/supported-benchmark.png)

## Release record

Development applied public migrations 002 and 003 and granted the reader SELECT on the resolved projection. The model registration digest was `7bedf429924e79465a3600ca8effab7aaa910dc95d891c66f1ae6dd690ee3de4`. Range evidence identity was `1cb78640178496fef65dd00436f9a3c07af153a1645293d84df37b8bbfdcaf4a`. Latest scope ran first as `82ae788b-9ef8-44e5-966b-6ea0e7e538ba`. The active, technically checked experimental full-scope run is `b2f28718-7859-4766-98e1-2159871362ab`. Repeating prediction and refresh returned that same ID. The database held 2,911 immutable outcomes including exclusions, and 2,911 reusable input-cache entries. The public validated table remains empty. No model training, publication to production, or research archive edits took place.

## Monthly coverage

Before scoring, every month had zero points and zero ranges. After scoring, every visible point had both bounds. Unique parcel counts below apply within each row and cannot be summed across months.

| Auction month | Occurrences | Matched properties | Residential properties | Occurrences with point and range | Distinct valued properties | Excluded occurrences | Occurrence coverage |
|---|---:|---:|---:|---:|---:|---:|---:|
| 2025-01 | 331 | 277 | 263 | 259 | 259 | 72 | 78.25% |
| 2025-02 | 302 | 249 | 238 | 236 | 235 | 66 | 78.15% |
| 2025-03 | 320 | 275 | 260 | 260 | 259 | 60 | 81.25% |
| 2025-04 | 376 | 313 | 297 | 297 | 296 | 79 | 78.99% |
| 2025-05 | 330 | 272 | 254 | 254 | 254 | 76 | 76.97% |
| 2025-06 | 389 | 326 | 308 | 307 | 307 | 82 | 78.92% |
| 2025-07 | 348 | 298 | 275 | 274 | 274 | 74 | 78.74% |
| 2025-08 | 363 | 306 | 285 | 285 | 284 | 78 | 78.51% |
| 2025-09 | 381 | 311 | 293 | 293 | 292 | 88 | 76.90% |
| 2025-10 | 387 | 323 | 298 | 296 | 296 | 91 | 76.49% |
| 2025-11 | 345 | 287 | 267 | 266 | 266 | 79 | 77.10% |
| 2025-12 | 471 | 402 | 378 | 379 | 376 | 92 | 80.47% |
| 2026-02 | 406 | 350 | 334 | 332 | 332 | 74 | 81.77% |
| 2026-03 | 426 | 351 | 327 | 327 | 326 | 99 | 76.76% |
| 2026-04 | 415 | 337 | 318 | 318 | 317 | 97 | 76.63% |
| 2026-05 | 421 | 352 | 336 | 335 | 334 | 86 | 79.57% |
| 2026-06 | 422 | 350 | 335 | 333 | 332 | 89 | 78.91% |
| 2026-07 | 445 | 374 | 349 | 347 | 344 | 98 | 77.98% |
| 2026-08 | 383 | 321 | 308 | 304 | 304 | 79 | 79.37% |
| 2026-09 | 419 | 363 | 346 | 346 | 345 | 73 | 82.58% |
| 2026-10 | 393 | 343 | 327 | 327 | 325 | 66 | 83.21% |
| 2026-11 | 473 | 422 | 396 | 396 | 395 | 77 | 83.72% |
| 2026-12 | 433 | 379 | 359 | 358 | 355 | 75 | 82.68% |
| 2027-01 | 419 | 349 | 322 | 321 | 320 | 98 | 76.61% |
| All | 9,398 | 2,911 | 2,751 | 7,450 | 2,737 | 1,948 | 79.27% |

## Export measurements and verification

Both all-month files were downloaded through the Nuxt proxy and reopened. Each contained 9,398 data rows. Times measure client request through completed download. Memory samples measure total resident memory of the local API process every 50 milliseconds. They exclude PostgreSQL, the web proxy, browser and test client.

| Format | File bytes | Elapsed seconds | API RSS before | Peak observed API RSS |
|---|---:|---:|---:|---:|
| CSV | 10,103,136 | 32.73 | 87.1 MiB | 90.5 MiB |
| XLSX | 4,227,199 | 44.97 | 89.5 MiB | 125.9 MiB |

The Edge workflow opened listing 1, checked its rounded point and range, opened listing 35 and checked its missing-area reason, then switched to December 2026. With at least three bedrooms, a minimum $250,000 estimate, an available range and descending estimate sort, the search matched 180 occurrences. Both files contained all 180 in API order. The selected-only CSV contained the one checked ID. The URL and filters survived download. Reopening the two-row January sample confirmed exact amounts, empty unavailable values, text parcel identifiers with leading zeros, typed dates and numeric Excel amounts. The first supported record's half-bath and basement garage counts were numeric zero.

The main implementation is in the [provider and batch commands](../../src/sheriff_pipeline/valuations/), [public SQL migrations](../../deploy/public-platform/), [public API and exporters](../../src/sheriff_public/), [Nuxt discovery and property components](../../apps/web/app/components/), and [private operations controls](../../admin/pages/operations.py). Regression fixtures exercise validated precedence, experimental opt-out, input changes, duplicate runs, concurrent writers, shadow comparison, activation and rollback. [Verification commands](operations.md) · [Calculation and calibration](methodology.md) · [Export columns and limits](exports.md)

The integrated Python suite passed 171 tests in 219.40 seconds with the real Edge preview enabled. It reported one Starlette test-client dependency deprecation warning. Ruff formatting and lint, strict mypy for the application, tests and private admin, Nuxt type checking and the optimized web build completed. The four standalone browser regressions passed, including the replacement-provider point-only detail and the responsive accessibility check.
