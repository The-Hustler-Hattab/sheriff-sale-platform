# Rolling neighborhood market intelligence

This report documents the strict release. The [estimated dashboard release and current operating status](estimated-recent-turnover.md) records the subsequent publication and Linux worker verification.

The local property search now publishes a twelve-month market report through September 30, 2026. Qualified annual statistics cover 7,813 of 9,398 sheriff listing occurrences (83.1%), including 328 of 400 upcoming active listings (82.0%). An applicable residential inventory is missing for that period. All 130 municipalities, all 90 Pittsburgh neighborhoods and all 400 active listing occurrences therefore have **Insufficient Data** for a current activity score. Historical periods with contemporaneous inventories are available in the map period selector. [Open property search](http://localhost:3000/sheriff-sales).

## Baseline and coverage

The quarterly report and v1 research files are preserved. The baseline has 584,996 identities and 582,783 verified geographic assignments. The published transaction source has 510,313 rows and 467,576 canonical events. The reviewed classification yields 99,328 eligible events, of which 77,048 have residential price evidence and 76,393 have historical living area. The original 24,354 stored area-quarters yield 13,041 public rows. The quarterly view covers 6,927 listings and 2,524 verified parcel identities. The annual calculation reuses the same eligible events, qualifying residential evidence, and approved parcel relationships. [Quarterly baseline and source provenance](neighborhood-market-intelligence.md).

Each missing quarterly listing appears once below. Distinct property counts use verified county IDs only. Zero verified IDs means the number of underlying properties cannot be established. The same parcel can appear in several sheriff occurrences.

| Primary reason | Occurrences | Verified distinct properties | Historical | Upcoming active | Other upcoming |
|---|---:|---:|---:|---:|---:|
| Parcel association requires review | 1,343 | 0 | 1,282 | 59 | 2 |
| Applicable quarter has 1–4 sales | 868 | 327 | 837 | 30 | 1 |
| No sales in applicable quarter | 157 | 59 | 148 | 7 | 2 |
| Ambiguous parcel association | 66 | 0 | 61 | 5 | 0 |
| Unmatched parcel identifier | 26 | 0 | 23 | 3 | 0 |
| No printed parcel identifier | 8 | 0 | 8 | 0 | 0 |
| Multiple parcels without a single approved identity | 2 | 0 | 2 | 0 | 0 |
| Identified parcel without a matched centroid | 1 | 1 | 0 | 1 | 0 |
| Total | 2,471 | 387 verified IDs | 2,361 | 105 | 5 |

No remaining occurrences required a separate invalid-coordinate, nonresidential, or publication-join explanation. Residential describes the surrounding sale sample. A listing itself may be nonresidential.

| Cohort | Occurrences | Quarterly coverage | Annual coverage, ≥5 sales | Distinct verified properties with annual coverage |
|---|---:|---:|---:|---:|
| Historical | 8,979 | 6,618 | 7,470 | 2,766 |
| Upcoming active | 400 | 295 | 328 | 328 |
| Upcoming stayed or postponed | 19 | 14 | 15 | 15 |

Annual statistics add 886 occurrences of coverage overall. Distinct verified properties with coverage increase from 2,524 to 2,855. By published status, quarterly to annual coverage changes from 4,522 to 5,102 of 6,066 postponed occurrences, 1,152 to 1,322 of 1,639 completed, 958 to 1,060 of 1,290 stayed, and zero to one of three unsold. Upcoming active coverage rises from 73.8% to 82.0%. Each listing prefers its approved Pittsburgh neighborhood when it has at least five eligible sales, then uses its approved municipality. Read the annual geography and identifier in the download to identify the fallback. Five sales qualify descriptive statistics. Scores have separate requirements.

## Inventory and completeness

Each full dated county assessment snapshot contributes one observation per distinct parcel whose rows consistently identify residential class R. These counts include unsold properties. Each parcel contributes at most once per level. County totals include parcels without geographic assignments. The November 30, 2026 assessment identified 523,753 residential parcels. Of those, 1,782 lacked an unambiguous assignment to the countywide subgeographies. The neighborhood count covers Pittsburgh only. [County assessment release](https://data.wprdc.org/dataset/property-assessments).

| Geography | Areas evaluated | Latest inventory allocated | Areas with ≥5 annual sales | Areas with current score |
|---|---:|---:|---:|---:|
| County | 1 | 523,753 | 1 | 0 |
| Municipality | 130 | 521,971 | 115 | 0 |
| Pittsburgh neighborhood | 90 | 118,888 | 59 | 0 |
| Census tract | 394 | 521,971 | 338 | 0 |
| County portion of ZCTA | 118 | 521,971 | 89 | 0 |

The latest qualifying quarter had 79 municipalities, 27 neighborhoods, 216 tracts and 72 ZCTAs with public statistics. The longer period raises those counts to 115, 59, 338 and 89. The [current area inventory and coverage file](../data/reports/neighborhood/verification/current-areas.csv) names each evaluated geography and states its score availability.

The December 14 transaction publication covers source records through December 8. The eligible recording delay had a median of six days, a 90th percentile of 21 days, a 95th percentile of 29 and a 99th percentile of 60. There were no negative delays. The last eligible sale in the archive was in October and the latest eligible recording was November 18. The release ends on the last whole month at least the greater of 60 days and the observed 99th-percentile delay before the source watermark. An absence of recent transactions alone cannot establish completion. The eligible event counts fell from 1,114 in June to 982 in July, 906 in August, 820 in September and 610 in October. A single reviewed cumulative release supplies these counts. The archive cannot independently establish that every interim provider release arrived. Monthly counts, source publication date and hashes accompany the run. A changed or stale upstream source blocks publication.

Annual turnover divides distinct eligible residential parcels sold in the preceding twelve months by the full inventory observed on or before the end date and at most 92 days earlier. Nineteen historical inventory reporting ends and one current sales reporting end support the release. November inventory cannot supply a September denominator. Changing parcel boundaries, 2025 centroids, geographic coverage and changing property mix limit retrospective comparison. Historical snapshots were retrieved subsequently.

Countywide, the latest twelve months had 9,181 eligible residential sales on 9,155 parcels, including 9,067 sales with living area. Median price was $280,000 and median price per square foot was $193.45. Median price grew 5.66% year over year, 19.15% over three years and 33.48% over five years. Volume changed −0.13%. Monthly sales consistency was 0.9951. Confidence was Limited.

## Score comparison and confidence

V1 scored 109 of 721 geographies in 2020, including zero neighborhoods. Its municipal quarter momentum reached 775%. The archived municipal comparison reported −0.33. Recomputing tie-aware Spearman on the published integer scores gives −0.340 across 39 municipalities.

The proposed composite weights turnover, volume growth, price growth, price-per-square-foot growth and consistency at 40%, 15%, 15%, 20% and 10%. They can be changed through the input manifest's weights object (turnover, volume, price, ppsf, consistency, integer percentages summing to 100). Both raw statistics and same-geography, same-end-date, same-window component percentiles are stored. Consistency measures the chance that two distinct sale observations fall in different months, divided by its value under evenly distributed activity. The pair-count correction reduces the automatic advantage of large samples. Growth compares adjacent equal-length windows. Three- and five-year differences compare equal windows shifted by the indicated number of years.

The comparison uses 20 reporting ends, three windows and 733 geographies. December 2019 to December 2020 is the latest usable one-year holdout. September 2019 to September 2020 is the other municipal annual comparison. These pairs overlap, and cannot establish independent predictive performance. Longer-window comparisons also share sales across adjacent years. The validation file records individual peer counts, sensitivity at 20/30/50 sales, equal-weight results, extrema, rank correlation and mean absolute score change. [Full validation results](rolling-market-validation.json).

| Municipal 12-month model | Sept pair Spearman | Dec holdout Spearman | Mean holdout score change | Association with next turnover | Association with next transaction count |
|---|---:|---:|---:|---:|---:|
| Proposed composite | −0.001 | −0.17 | 2.31 | 0.43 | −0.08 |
| Equal weights | −0.35 | −0.51 | 2.51 | 0.28 | −0.13 |
| Turnover alone | 0.72 | 0.71 | 1.55 | 0.74 | 0.15 |

December 2020's composite scored 39/130 municipalities and 0/90 neighborhoods using 12 months, 78 and 24 using 24 months, and 66 and 16 using 36 months. Raising the 12-month composite threshold to 30 or 50 left 26 or 15 municipalities. Turnover alone scored 71/130 municipalities (54.6%) and 22/90 neighborhoods (24.4%). Equal weighting changed 18 of 39 municipal composite scores in that period. Even among qualifying groups, annual municipal volume growth ranged from 64.9% to 272.7%. The annual public score uses the descriptive turnover percentile. For example, the December 2020 Pittsburgh city popup reports 1,160 sales, 0.98% turnover, activity 1 and High confidence. The weak association with later sales volume provides no basis for a buyer-demand or forecasting claim. Monotone transformations preserve percentile order, and clipping introduces ties at the extremes. Across 2,037 scored twelve-month area-period observations, clipping turnover to the 5th and 95th percentiles within each comparison group changed zero deciles. Shrinking toward the same-period pooled turnover rate with a fixed weight of 100 inventory parcels changed 30 deciles, each by one point. Neither sensitivity changed a December 2020 municipal or neighborhood decile. The public score uses the unadjusted turnover ranking.

The public score requires 20 distinct annual sold parcels, inventory of at least 100, 12 months with county sale evidence and at least five qualified geographic peers. Tied values share midranks. Deciles map to 1–10 with the upper endpoint capped at 10. The composite additionally requires 20 current and prior sale and living-area observations. Missing components suppress it. A public 9–10 is Very High Activity, 7–8 High, 5–6 Moderate, 3–4 Low and 1–2 Very Low. The score uses sales and inventory only.

Confidence is Insufficient Data below five sales. It is Limited for missing period inventory, fewer than 20 sales, or activity in fewer than 75% of months. High requires at least 60 observations in current volume, prior volume and current living-area sample, plus activity in at least 90% of months. The remaining qualifying observations are Moderate. This is an evidence rubric. It is not a calibrated confidence interval. Active listing counts include geographically assigned upcoming ACTIVE listing notices at refresh time. Historical periods omit that operational count.

## Deployment and verification

| Component | Status on llc at 144.202.30.99:30432 as app |
|---|---|
| Ingestion migration | APPLIED AND VERIFIED. Alembic head 0009_rolling_market. |
| Publication | APPLIED AND VERIFIED. Public SQL 009 and the earlier 006–008 views. |
| Historical backfill | APPLIED AND VERIFIED. 43,980 rows in the current release across 20 period ends and 12/24/36-month windows. Earlier runs retained. |
| Monthly workflow | APPLIED AND VERIFIED for manual execution. Release 2 reproduced the annual CSV digest from release 1 and recorded component weights. Replaying the complete CLI again returned release 2 with the same annual digest. |
| Scheduled deployment | CREATED BUT NOT APPLIED. The CronJob manifest is suspended. Its Linux worker image was built locally and its installed refresh CLI was verified. No Kubernetes context was configured on this workstation. |
| API | APPLIED AND VERIFIED on the rebuilt local Compose deployment. Historical and current views, property details and real downloads exercised. |
| Dedicated reader permissions | CREATED BUT NOT APPLIED on llc. A database role administrator must provision the login and group. On disposable PostgreSQL, sheriff_web read all 43,980 history rows and lacked database CREATE, ingestion schema USAGE, public schema CREATE and public parcel-table DML. |

The configured API currently connects as app. Its transaction setting is read-only, but its account owns application and public objects, inherits pg_database_owner, has database and schema CREATE, can access ingestion tables, and has INSERT, UPDATE, DELETE and TRUNCATE on the audited tables. It lacks superuser, CREATEROLE, CREATEDB and BYPASSRLS. Do not reuse its connection string as a public reader credential.

1. From a DBA connection in pgAdmin on llc, run **deploy/public-platform/provision-market-reader.sql** in Query Tool. Set a password on sheriff_web in Login/Group Roles, or use the psql password prompt. Set the local or deployment secret PUBLIC_DATABASE_URL to the sheriff_web connection. Preserve POSTGRES_URL for ingestion. Restart the local site with the commands below. Review inherited PUBLIC privileges on the installation before declaring the reader verified.
2. Before a monthly refresh, finish current assessment and transaction ingestion, regenerate the reviewed residential export, evidence summary, original matching key and full inventory manifest. Retain archive members and centroids on the data volume. Update data/neighborhood-inputs.json to identify the matching release. Use the generated manifest below as the starting configuration. Same-input runs reuse the release, and failed database transactions retain the preceding committed data. If a source check fails, repair or restore the reviewed upstream files, then retry.
3. A cluster operator must verify the intended context, namespace, existing schedules, PVC capacity and available worker image. The repository schedules ingestion at 05:00 and hourly from 08:00 through 18:00. The existing claim requests 10 GiB. Selected archive inputs on this workstation occupy about 2.57 GiB before extraction, DuckDB spill, caches, output and other workloads. The sample runs on the 16th at 03:30 America/New_York and forbids overlapping jobs. Use the existing namespace, image registry, ingestion ConfigMap and Secret. Install the suspended CronJob, run one manual verification job and inspect its logs before deciding whether to enable recurrence.

```powershell
Set-Location 'C:\Users\moham\Documents\ChatGPT\sheriff-sale-platform'
uv run python -c "from pathlib import Path; from sheriff_pipeline.rolling_market import Inputs; p=Path('data/neighborhood-inputs.json'); p.exists() or p.write_text(Inputs().model_dump_json(indent=2))"
uv run sheriff-pipeline neighborhood refresh --root data --inputs data/neighborhood-inputs.json
uv run sheriff-pipeline neighborhood refresh --root data --inputs data/neighborhood-inputs.json --apply
./start.ps1
Invoke-RestMethod http://localhost:3000/api/v1/rolling-periods
kubectl config current-context
kubectl get cronjobs,pvc -A
docker build -f deploy/public-platform/Dockerfile.neighborhood -t sheriff-neighborhood-pipeline:0.1.0 .
# Provide that image to your existing cluster through its approved image workflow.
# Select the verified ingestion namespace in the active context before continuing.
kubectl apply -f k8s/neighborhood-monthly.yaml
kubectl get cronjob sheriff-neighborhood-monthly
kubectl create job --from=cronjob/sheriff-neighborhood-monthly sheriff-neighborhood-check
kubectl logs -f job/sheriff-neighborhood-check
```

The DBA can alternatively use the following psql commands from the repository root. Supply the existing administrative login name in SHERIFF_DBA_USER and enter passwords only at the prompts. Provide PUBLIC_DATABASE_URL through the existing secret configuration and restart the API. To leave the schedule suspended during recovery, use the final Kubernetes command.

```powershell
psql -h 144.202.30.99 -p 30432 -d llc -U $env:SHERIFF_DBA_USER -v ON_ERROR_STOP=1 -f deploy/public-platform/provision-market-reader.sql
psql -h 144.202.30.99 -p 30432 -d llc -U $env:SHERIFF_DBA_USER -c '\password sheriff_web'
./start.ps1
kubectl patch cronjob sheriff-neighborhood-monthly --type merge -p '{"spec":{"suspend":true}}'
```

Use pgAdmin Query Tool on llc after reconnecting. Run the privilege checks from the dedicated API session after switching the credential. The reader should return false for the write and ingestion checks.

```sql
SELECT current_database(),current_user;
SELECT version_num FROM sheriff_sale_platform.sheriff_alembic_version; -- ingestion account
SELECT reporting_end,count(*) FROM sheriff_sale_public.rolling_market_history GROUP BY 1 ORDER BY 1;
SELECT geography,count(*),sum(latest_inventory),count(activity_score) FROM sheriff_sale_public.rolling_market_current GROUP BY 1;
SELECT count(*),count(DISTINCT listing_id),count(*) FILTER (WHERE rolling_transactions>=5) FROM sheriff_sale_public.rolling_market_listings;
SELECT has_database_privilege(current_user,current_database(),'CREATE'),
       has_schema_privilege(current_user,'sheriff_sale_platform','USAGE'),
       has_schema_privilege(current_user,'sheriff_sale_public','CREATE'),
       has_table_privilege(current_user,'sheriff_sale_public.market_parcel_areas','INSERT,UPDATE,DELETE,TRUNCATE');
```

## Verification artifacts

The live CSV and Excel downloads returned the same three listings. All 156 comparisons of the 26 annual fields in the two files agreed with the published database rows, including blanks, timestamps, signed changes, score availability and municipality fallback. The Excel image shows the downloaded annual cells transposed for readability. The screenshots use December 2020 for the historical activity and turnover maps.

[Activity map](../data/reports/neighborhood/verification/activity-map.png) · [Turnover map](../data/reports/neighborhood/verification/turnover-map.png) · [Geographic popup](../data/reports/neighborhood/verification/area-popup.png) · [Property market section](../data/reports/neighborhood/verification/property-market.png) · [Eight-quarter trend](../data/reports/neighborhood/verification/historical-trend.png) · [Filters](../data/reports/neighborhood/verification/filters.png) · [Excel](../data/reports/neighborhood/verification/excel-export.png) · [Mobile layout](../data/reports/neighborhood/verification/mobile-map.png).

[Downloaded CSV](../data/reports/neighborhood/verification/market-export.csv) · [Downloaded workbook](../data/reports/neighborhood/verification/market-export.xlsx) · [Hashed calculation manifest and monthly counts](../data/reports/neighborhood/rolling/3115be81c0ebc2317844efe8d45227a7ea1830189f80e8bc92b339dcbd911620/manifest.json).

The isolated backend run passed all 187 tests in 246.53 seconds with zero skips. Five official PDF reference cases and the reprocessing case used local archived documents, and both live browser workflows used the rebuilt local application. The live research assertion now checks each provider against the published verification state. The original and rolling listing views both had zero verified provider links on the two sample properties. An earlier simultaneous disposable-schema run triggered the existing cross-schema protection. An isolated database resolved the interference. One upstream Starlette deprecation warning remains. Ruff formatting, Ruff lint, strict mypy, Nuxt type checking, the production build and ten desktop/mobile Playwright tests passed. The disposable PostgreSQL server was stopped after verification.

During offline worker verification, the archive guard detected a mismatching September 2017 assessment file. Its cause was not established. A fresh download from the recorded WPRDC resource matched the original archived SHA-256 8d2f4ef9dcfbb3ff845f4f9ba457230185117a165be19e7c4638aba78216e69e. The mismatching file was preserved under .tmp/rolling-2017-before-recovery-2f89ed390b01f2ef9b41c3493d160c562abd7c7ec7515cae48c31cab38b4c9ff.csv before restoring the verified source at its configured path. Neither the failed run nor the local file recovery changed database records. [September 2017 source](https://data.wprdc.org/dataset/2b3df818-601e-4f06-b150-643557229491/resource/2514a4e4-5842-4dca-aff6-099bcd68482c).

The last resource-limited Linux replay did not produce a completed release. The local Docker daemon became unavailable during that run. The Windows CLI applied and replayed release 2 successfully. Cluster installation and an end-to-end Linux job remain pending.
