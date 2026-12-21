# Neighborhood market intelligence

The quarterly baseline below is retained for comparison. The [rolling release report](rolling-market-intelligence.md) records the subsequent deployment and current coverage.

## Public release and data readiness

Open the local [property search](http://localhost:3000/sheriff-sales). Select a map layer for quarterly sales volume, nominal median price, median price per square foot, or a same-quarter median comparison over one, three or five years. Select **Show map** on mobile. The property report chooses a Pittsburgh neighborhood when the latest publishable quarter is available and otherwise labels its municipality fallback. Search, map markers, counts and downloads share the neighborhood, area median price and quarterly transaction count filters. The workbook adds a Neighborhood Statistics worksheet.

On December 21, 2026 UTC the configured database was **llc** on **144.202.30.99:30432**, connected as **app**. The initial read-only audit counted 510,313 transaction source rows, 467,576 current canonical events, 584,996 properties and 584,996 current assessments. The existing public centroid table held 2,910 listed parcel IDs. PostgreSQL did not offer PostGIS for installation. The application uses Shapely STRtrees locally.

The live database retained 101,192 ELIGIBLE, 207,308 EXCLUDED and 159,076 REVIEW canonical events under the persisted policy. Its only published transaction source hash matched the frozen reviewed source (fd54fad552fb582e19b4c13f16d35877acea67193d56062064861a2d1340fbd9). The upstream reviewed v2 evidence contains 99,328 eligible events across 85,863 parcels. Counts of canonical events and source rows agree with the historical reference. The frozen v11 event file and its parcel identity key are checked against the countywide manifest. An unambiguous prior residential classification supports 77,048 sales across 69,126 parcels. Of these, 76,393 support price per square foot. Missing living area therefore removes 655 events from the area-based metric only. The remaining 22,280 eligible events lack qualifying residential evidence. Prices are nominal. The upstream as-of assessment join blocks later observations. Archive retrieval dates preclude claiming these reconstructed facts were available to historical investors. [Residential cohort decisions](countywide-residential-dataset.md) and [v2 transaction exclusions](transaction-market-validation.md).

## Geographic inputs and coverage

The release catalog records the request URLs, retrieval times, output CRS, attribution and SHA-256 for each archived boundary input. Ingestion uses full-resolution geometries and an indexed point-in-polygon join. Polygon edges can return multiple candidates. County membership is checked before assigning an area. Rendering simplifies separate geometry copies and clips ZCTA display polygons to the county. A ZCTA represents a statistical area, and can cross the county line. The full geometry sources stay under data/raw. [Boundary release catalog](../src/sheriff_pipeline/geographic_releases.json).

| Source | Use and reuse |
|---|---|
| WPRDC March 2025 county parcel centroids | Countywide interior parcel label points with exact PIN, latitude and longitude. Dataset marked CC0, including commercial reuse. The pre-existing local CSV hash is ed1ff0344cc18b9285d1540003e4b85fd92a54cd6095ae548a35d44b81c8b5d5. Its original retrieval time is unknown. [Dataset](https://data.wprdc.org/dataset/parcel-centroids-in-allegheny-county-with-geographic-identifiers) |
| Census 2020 TIGERweb | County, county subdivisions, census tracts and ZCTAs. U.S. federal public-domain data, attributed to the Census Bureau. Repackaged and simplified for display. [TIGER documentation](https://www2.census.gov/geo/pdfs/maps-data/data/tiger/tgrshp2023/TGRSHP2023_TechDoc.pdf) |
| City of Pittsburgh neighborhood boundaries | City hood_no identifiers and 90 polygons, credited to the City. WPRDC specifies Creative Commons Attribution, which allows commercial reuse with credit. Display geometries are simplified. The catalog records the retrieved release because an official effective date was unavailable. [Dataset](https://data.wprdc.org/dataset/neighborhoods2) and [license terms](https://creativecommons.org/cc-licenses/) |

Of 585,387 archived point rows, 585,313 intersected the county, one municipality, one tract and one ZCTA each. The county check rejected 74. Pittsburgh neighborhood polygons covered 142,798 points. Spatial matches covered 582,783 of the 584,996 distinct property identities in the archived county inventory (99.62%). Countywide residential sales had 77,036 municipality and tract matches (99.98%), including 13,627 neighborhood matches. Outside Pittsburgh a missing neighborhood is expected. Reruns keep unmatched reasons in the match CSV and conflicting PINs out of the published parcel subset.

## Statistics and experimental scoring

The SQL publication omits the latest observed quarter to reduce recording-lag exposure and requires five sales per area-quarter. This is a coarse release rule. It does not audit recording delays month by month. The latest released period was 2026Q3. Shadyside had 31 residential sales on 31 parcels, a median price of $578,000, a median of $279.77 per square foot, and an interquartile price range of $262,500 to $769,000. Same-quarter changes require 20 sales at both endpoints. Differences between medians also reflect changes in the mix of homes sold.

Experimental v1 uses turnover (30%), yearly sales volume growth (20%), yearly median price growth (20%), yearly median price-per-square-foot growth (20%) and Q4 sales growth against the previous Q4 (10%). Turnover divides distinct residential parcels sold by residential parcel inventory from the full county assessment release observed within 92 days of year end. Annual prices and distinct parcels are computed from events. The validation uses fixed geographic definitions retrospectively. It excludes insufficient data, incomplete components, inventories below 100, and samples with fewer than 20 prices per square foot in either annual period. Growth cannot be calculated against zero. At least five eligible peers of the same geography are required. The zero-to-one percentile is the average rank among ties, minus one, divided by peer count minus one. An integer score is one plus the floor of ten times the weighted percentile, capped at ten. Each output includes the raw component values and percentiles where supported. The minimum pair sample and weights are configurable in Policy.

| 2020 geography | Evaluated | Scored at 20 | Scored at 30 | Scored at 50 | Changed integer score under equal weights |
|---|---:|---:|---:|---:|---:|
| Municipality | 130 | 39 | 26 | 15 | 15 |
| Pittsburgh neighborhood | 90 | 0 | 0 | 0 | 0 |
| Tract with identified residential inventory | 387 | 18 | 0 | 0 | 4 |
| County portion of ZCTA with inventory | 114 | 52 | 35 | 19 | 16 |

The 10-sale sensitivity gave the same coverage as 20 because the independent 20-sale price-per-square-foot safeguard still applied. Both 2019 and 2020 yielded 109 scorable groups among 721. In 2020, Dormont scored 10, Oakmont 5, and Carnegie 2. Across groups scorable in both years, correlations of integer scores were −0.33 for municipalities, −0.26 for tracts and −0.39 for ZCTAs. Q4 momentum reached 775% for municipalities and 1,060% for ZCTAs. A small prior quarter can generate extreme growth even when the annual sample passes. Retrospective scores incorporate sources retrieved later and do not establish predictive validity. The UI withholds a current activity score. Complete distributions and component rows are in data/reports/neighborhood/scores-2019.json, scores-2020.json and their adjacent CSVs.

## Database and operations

| Item | Configured target status |
|---|---|
| PostGIS installation | NOT REQUIRED. Unavailable on target, Shapely fallback verified |
| Alembic ingestion | APPLIED AND VERIFIED. Revision and head 0008_market_statistics |
| Public SQL 006, 007 and 008 | APPLIED AND VERIFIED |
| Geographic source ingestion | APPLIED AND VERIFIED in the local archive. Source geometry is stored on disk |
| Matching | APPLIED AND VERIFIED for the public subset of 2,910 parcel IDs. Full county match CSV resides locally |
| Quarterly statistics and historical backfill | APPLIED AND VERIFIED. 24,354 rows in run 1, 13,041 public rows |
| Score population | PARTIALLY APPLIED. Retrospective files only, no current or historical database score publication |
| Reader permissions | FAILED for the requested grant to sheriff_public_reader because this role does not exist. The configured API account app already owns the views and succeeded in read-only sessions |
| Public refresh | APPLIED AND VERIFIED. 9,398 unique listing occurrences, 6,927 with a qualifying area |
| API | APPLIED AND VERIFIED via localhost:3000 from the rebuilt web and API containers |

A local replay took 2.01 seconds to parse and simplify boundaries, 40.38 seconds to match countywide points, and 11.95 seconds to compute the quarterly summaries. The PostgreSQL statistics table and indexes occupied 4,898,816 bytes. Raw display GeoJSON sizes ranged from 103,248 bytes for neighborhoods to 608,852 bytes for ZCTAs. The live municipality overlay returned 41,561 bytes in 243 ms, Shadyside history in 208 ms, and a three-row filtered property search in 328 ms. These single local measurements include the remote database connection. Peak worker memory was not reliably measured.

From the repository root in PowerShell, replay or refresh using the reviewed inputs. Supply PUBLIC_PUBLISHER_URL through the environment from the existing publisher configuration, and POSTGRES_URL and POSTGRES_SCHEMA through the repository environment. Omit -Apply to run locally. The local refresh command uses cached boundary files when hashes match. It refuses unexpected provider revisions. For new upstream sale data, first produce a new validated countywide residential event export and matching key using the existing transaction pipeline.

```powershell
Set-Location 'C:\Users\moham\Documents\ChatGPT\sheriff-sale-platform'
uv run sheriff-pipeline neighborhood discover
$events = 'data/reports/transactions/countywide-residential/v11/countywide-events.csv'
$key = 'data/derived/transactions/capstone-listings/pseudonym.key'
./deploy/public-platform/refresh-neighborhood.ps1 -Events $events -ParcelKey $key -RefreshBoundaries -Apply
uv run sheriff-pipeline neighborhood statistics --events $events --key $key --centroids data/parcel_centroids_2025_march.csv --matches data/reports/neighborhood/parcel-matches.csv --output data/reports/neighborhood/statistics.csv --validate-year 2020 --inventory-manifest data/derived/transactions/county-assessments/v1/manifest.json
./start.ps1
```

For a monthly Windows Task Scheduler task, select the repository as **Start in** and invoke pwsh with **-File deploy/public-platform/refresh-neighborhood.ps1 -Events <reviewed-event-path> -ParcelKey <matching-key-path> -Apply**. Update the upstream snapshot path after ingestion. Use -RefreshBoundaries for reviewed geographic revisions. No recurring job was installed. Identical statistics reuse the committed run. The listed-parcel refresh commits as one transaction. Retry failed stages with the same verified inputs. Preserve earlier runs and source archives for recovery.

In pgAdmin, connect to llc and use Query Tool for verification. The application owner can run these reads. If a dedicated read role is desired, a role administrator must create it and configure a login before granting access. Existing local API access already works.

```sql
SELECT current_database(), current_user;
SELECT version_num FROM sheriff_sale_platform.sheriff_alembic_version;
SELECT * FROM sheriff_sale_platform.market_statistic_runs;
SELECT run_id,count(*) FROM sheriff_sale_platform.market_quarterly_statistics GROUP BY run_id;
SELECT geography,count(*) FROM sheriff_sale_public.market_quarterly_statistics GROUP BY geography;
SELECT count(*),count(DISTINCT listing_id),count(market_level) FROM sheriff_sale_public.market_listings;
SELECT to_regrole('sheriff_public_reader');
```

## Remaining scope

The public release provides quarterly sales metrics and area price comparisons. A recording-completeness audit at monthly granularity, current-period inventory, coverage-adjusted score validation, active sheriff listing counts by area, current turnover, and scored historical database publication remain outstanding. Score/turnover layers and filters, score-related export columns, price-change filters and export columns remain outstanding. The public map has hover/tap value inspection and a legend. Selecting a polygon shows a summary and links to matching property listings. Automatic geography switching remains outstanding. Full-county historical relationships and score runs currently reside in archived files. Monthly refresh of upstream evidence still requires the transaction and assessment pipeline.

## Verified release checks

Ruff formatting and lint checks passed. Strict mypy passed on the backend. The Nuxt type check and production build passed. Ten Playwright tests passed across desktop and mobile layouts, including layer switching and property market history. The rebuilt local deployment returned HTTP 200 for a filtered property page, its area history, and the corresponding marker, CSV and XLSX requests. The CSV and workbook each returned three properties for the same filtered page, and the workbook contained two distinct area summary rows. A separate replay produced byte-identical spatial assignments and quarterly statistics. Year-specific component distributions and threshold results are retained in the [validation report](neighborhood-market-validation.json).

The final PostgreSQL-backed pytest run completed with 177 passing tests, 8 skips and one upstream Starlette deprecation warning. The disposable PostgreSQL container was stopped after verification.
