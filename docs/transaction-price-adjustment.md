# Historical price adjustment — Phase 3.5

`transactions adjust-prices` preserves frozen Phase 3.4 eligibility and nominal consideration, then computes independent regional housing and purchasing-power adjustments. It does not classify production events, allocate bundled consideration, select comparable properties, or estimate individual appreciation.

## Sources and interpretation

| Measure | Series | Geography and coverage | Frequency / units | Revision policy |
|---|---|---|---|---|
| Housing market | FHFA `ATNHPIUS38300Q`, direct FHFA CBSA 38300 rows | Pittsburgh MSA; single-family Enterprise mortgage purchase and refinance/appraisal observations | Quarterly, not seasonally adjusted; 1995Q1=100 | Historical estimates can change with additional repeat transactions and mortgage data |
| Primary purchasing power | BLS `CUUR0100SA0` | Northeast urban, all items, all urban consumers | Monthly, not seasonally adjusted; 1982–84=100 | Generally final when published; corrections remain possible |
| Purchasing-power sensitivity | BLS `CUUR0120SA0` | Middle Atlantic urban: NJ, NY, PA; all items, all urban consumers | Monthly, not seasonally adjusted; December 2017=100 | Same CPI policy; first complete quarter is 2018Q1 |

FHFA's Pittsburgh series supplies regional housing movement for the full sale period, but its MSA is broader than Allegheny County. Market eligibility does not establish that every sale is a single-family property or fits Enterprise mortgage coverage. Northeast CPI supplies the requested longer history; Middle Atlantic is geographically narrower but starts later. Neither CPI series is a county housing-price measure. Series remain separate throughout the output.

Definitions were checked against [FHFA datasets](https://www.fhfa.gov/data/hpi/datasets), [FHFA methodology FAQ](https://www.fhfa.gov/faqs/hpi), [Federal Reserve series identity](https://fred.stlouisfed.org/series/ATNHPIUS38300Q), [BLS CPI FAQ](https://www.bls.gov/cpi/questions-and-answers.htm), and [BLS 2018 geographic revision](https://www.bls.gov/cpi/additional-resources/geographic-revision-2018.htm). The actual observations come directly from the [FHFA metro CSV](https://www.fhfa.gov/hpi/download/quarterly_datasets/hpi_at_metro.csv) and BLS public API, not from a substitute series.

The downloader archives complete response bytes under `data/raw/transactions/price-indexes/<run>/`. BLS requests use non-overlapping ten-year ranges beginning in 2012 for Northeast and 2017 for Middle Atlantic. The manifest records each exact request URL, provider, retrieval timestamp, SHA-256, any HTTP Last-Modified header, normalized observations and metadata. Loading an archive verifies hashes and reparses the raw files to check normalized values. Data directories are ignored by Git.

## Calculation and safeguards

Use the sale date, not recording date, to select the calendar quarter. FHFA quarterly values are used directly. CPI requires exactly three distinct valid monthly observations in that quarter and uses their arithmetic mean. Annual BLS M13 observations are not monthly inputs. Duplicate periods, nonfinite or nonpositive indexes, wrong series IDs and disagreements with archived bytes are rejected. Missing observations and incomplete quarters create explicit coverage gaps; they are never interpolated.

`adjusted = nominal × reference_index / sale_index`, using Decimal precision 50. The factor is preserved without cents quantization; the final price is rounded to cents with `ROUND_HALF_UP`. This finite decimal precision is recorded; recurring ratios are not claimed to be exact rational values. The $180,000 / 150 / 180 example produces $216,000.00.

The default reference is the latest completed calendar quarter present in both FHFA and Northeast CPI in the selected snapshots. Middle Atlantic does not determine that default but uses exactly the same reference. An explicit missing reference leaves only affected measures null. A future/incomplete reference withholds adjustments and is flagged. Each event remains present even when one or all series are unavailable.

Retrospective results identify the retrieved vintage. Retrieval proves availability by that time, not by a guessed earlier release date. `--as-of YYYY-MM-DD` treats the cutoff as the end of that calendar date in America/New_York. Values are withheld if the reference quarter ends after the cutoff, the selected vintage was not demonstrably available by it, or the sale is later. Current archives cannot establish an earlier historical vintage; a historical run needs a genuinely contemporaneous archive. HTTP Last-Modified is retained only as a hint. This prevents current-vintage retrospective reporting from masquerading as a historical forecast.

## Frozen cohort and D610

Before calculating prices, the workflow verifies hashes for the Phase 3.4 events, source register, area evidence and documented LISTINGS membership. Event rule versions and source hashes must match the selected manifest. Canonical event IDs must be unique; legitimate repeat sales on one parcel survive. Accepted events must have one resolved parcel/property, a sale date, and coherent positive attributable parcel/deed consideration. Bundles or conflicting evidence cannot enter through a mislabeled eligible row. Totals are recalculated and reconciled to that particular frozen input.

Phase 3.4 retained listing membership without listing dates. A fresh run therefore creates a separate, hashed supplement from approved historical LISTINGS links in a PostgreSQL repeatable-read, read-only transaction. It records its own snapshot and the market manifest hash; it does not refresh transaction prices or eligibility. Only SELECT/SET statements are issued by this supplement. Archived replay makes no database connection.

D610 intersects frozen membership with these dates and requires `sale_date < earliest cutoff`. The cutoff is document publication when no later than auction, otherwise the auction-date proxy; missing cutoffs and same-day/after-cutoff sales are counted explicitly. The report identifies the cutoff basis. The private D610 file retains all membership events for checking the filter.

Historical residential-area readiness requires an unambiguous latest observation dated on/before the sale, class R, positive area, and a validity interval covering the sale. A qualifying later observation is counted independently as a proxy. Both can exist for one event; the intersection is reported. Missing/unusable area means neither is available. Market eligibility and these feature checks remain separate. Phase 3.1B remains deferred.

## Commands

From the repository root, fresh official downloads and a read-only listing supplement:

```powershell
uv run sheriff-pipeline transactions adjust-prices --evidence data/reports/transactions/market-validation/20261215T003527Z-132f144e
```

Exact offline replay of the measured run:

```powershell
uv run sheriff-pipeline transactions adjust-prices --evidence data/reports/transactions/market-validation/20261215T003527Z-132f144e --indexes data/raw/transactions/price-indexes/20261215T005722Z-6632eaae --listing-evidence data/derived/transactions/price-listings/20261215T005724Z-17a44c50 --skip-db --reference-quarter 2026Q3
```

Add `--as-of 2020-12-31 --reference-quarter 2020Q4` to inspect historical-cutoff behavior. The December 2026 archives will be flagged as unavailable by that cutoff, not silently reused. With `--skip-db` and no listing supplement, price analysis still works but D610 is explicitly unavailable. With no `--indexes`, official network downloads are requested even when `--skip-db` is set.

## Output contract and dashboard

Each completed run is saved under `data/reports/transactions/price-adjustments/<run>/`. The completion marker is `summary.json`; incomplete runs have no such marker and are not shown in the dashboard.

- `private/adjusted-sales.csv`: one row per eligible event, identifiers, original consideration and sale date, sale/reference quarters, and each series' two indexes, factor, adjusted price and null reason. No personal names or credentials are exported.
- `manifest.json` and `summary.json`: rule/source lineage, input hashes, index metadata and vintage, reference/configuration, event/parcel totals, factor ranges, listing provenance and output hashes.
- `coverage.json`, `gaps.json`, `year_comparisons.json`: matched before/after medians and denominators, unavailable counts and periods by series geography and sale year.
- `cpi_sensitivity.json`: both CPI results on identical covered IDs from 2018Q1, including the median paired Middle Atlantic-minus-Northeast difference. This differs from subtracting two medians.
- `d610.json` and `private/d610-events.csv`: membership, actual cutoff reconciliation and independent area categories.

DuckDB uses a temporary on-disk database, one thread and a 512MB memory limit, reusing the project's bounded analytics conventions. Runtime in the manifest measures local verification, calculation and report writing; it excludes preceding downloads and PostgreSQL supplement collection.

Historical Transactions displays saved series/vintage/reference metadata beside coverage, gaps, annual comparisons, CPI sensitivity and D610 counts. Help and captions explain denominators, nulls and limitations. The configuration toggle exposes explicit jobs through the existing allowlisted job manager; rendering or changing a filter never launches work. Archived paths are constrained to the configured data directory. Sale-level files remain private local evidence.

See [actual results and verification](transaction-phase-3-5-summary.md). Historical backfill, comparable-property selection, model training and hypothesis testing are deferred.
