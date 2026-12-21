# Estimated recent residential turnover

The dashboard uses the frozen twelve months ending September 30, 2026. Its subsequent inventory was observed November 30, **61 calendar days later**. The original strict history and the explicit-date API retain zero current scores. Default dashboard routes, filters and exports use estimated_recent_turnover_v1 where qualified.

The source is the official Allegheny County property assessment bulk release, archived by content hash with the download URL and retrieval timestamp. The ASOFDATE column records the observation date. Nineteen archived historical observations span October 2016 through December 2020. There is no suitable September 2026 observation in the reviewed inventory. [County catalog](https://data.wprdc.org/dataset/property-assessments).

## Validation and coverage

A historical substitution held sales, peer membership and cutoff fixed and used the nearest later recorded inventory within each candidate limit. The groups below overlap across limits. A 30- or 60-day limit excludes the current observation. Extending to 180 days would admit older substitutes without improving current coverage.

| Maximum days | Historical area-periods | Cutoffs | 95th percentile absolute inventory change | Changed integer scores |
|---:|---:|---:|---:|---:|
| 30 | 913 | 6 | 0.027% | 4 |
| 60 | 1,023 | 7 | 0.165% | 10 |
| 90 | 1,294 | 8 | 0.102% | 10 |
| 180 | 1,448 | 9 | 0.093% | 12 |

At 90 days the largest historical inventory difference reached 7.44% and the largest score difference was three points before the stability screen. The public rule requires three or more historical inventory pairs at most 90 days apart for that area, with every observed relative change at most 2%. A 2% larger denominator reduces turnover by about 1.96%, while a 2% smaller denominator increases it by about 2.04%. Past stability cannot bound subsequent construction or reassessment. The 2% screen is an operational safeguard, not a confidence interval. [Validation output](recent-turnover-sensitivity.csv).

Strict prior inventory takes precedence. An estimated score requires at least 100 residential parcels, 20 distinct eligible sold parcels, complete county monthly sales evidence and five peers at the same level. Confidence for the current estimates is Limited. County turnover has no county peer rank. No future inventory enters the strict historical scores. The estimate describes a completed sales period using information released subsequently.

| Geography | Scored / evaluated |
|---|---:|
| Municipalities | 66 / 130 |
| Pittsburgh neighborhoods | 26 / 90 |
| Census tracts | 172 / 394 |
| ZCTAs | 65 / 118 |
| Upcoming active sheriff listings | 274 / 400 (68.5%) |

Pittsburgh scored 2 at 1.404% turnover, Penn Hills 5 at 1.838%, Ross 9 at 2.591%, Shaler 5 at 1.819%, Bethel Park 8 at 2.412% and Mount Lebanon 10 at 2.799%.

## Database and operations

| Component on llc at 144.202.30.99:30432 | Status |
|---|---|
| Ingestion migration | NOT REQUIRED. Reconnected as app and verified revision 0009_rolling_market. |
| Dashboard publication and population | APPLIED AND VERIFIED. Public SQL 010 adds a materialized dashboard and updates the listing view. |
| Strict historical backfill | NOT REQUIRED. The strict history remains separately queryable. |
| Dashboard refresh and API | APPLIED AND VERIFIED. Default and explicit-date municipal endpoints verified, together with the live map, property page and downloaded files. |
| Dedicated reader | CREATED BUT NOT APPLIED on llc. The app login has neither superuser nor CREATEROLE. Both proposed roles were absent. |
| Recurring schedule | CREATED BUT NOT APPLIED. No Kubernetes context was configured. |

### Reader cutover

1. Connect to llc in pgAdmin as a DBA authorized to create roles and grant privileges on the named publication objects. Execute [provision-market-reader.sql](../deploy/public-platform/provision-market-reader.sql) once in Query Tool. Existing ingestion grants stay intact.
2. Set a strong password for sheriff_web in pgAdmin Login/Group Roles → Properties → Definition, or use the interactive psql command below. Keep it in your existing secret store.
3. Open a separate pgAdmin connection to llc as sheriff_web. Run [verify-market-reader.sql](../deploy/public-platform/verify-market-reader.sql). This checks reads on all nine required objects, schema access, elevated memberships, ownership and effective business-table write permissions. The script passed as an actual login on disposable PostgreSQL.
4. Only after verification, set PUBLIC_DATABASE_URL in the local private .env or existing deployment secret using the sheriff_web login, the existing host/port/database and connection options. URL-encode the password. Preserve POSTGRES_URL for ingestion. Recreate the API and verify the site. Restore the prior PUBLIC_DATABASE_URL and recreate the API if startup fails.

```powershell
Set-Location 'C:\Users\moham\Documents\ChatGPT\sheriff-sale-platform'
psql -h 144.202.30.99 -p 30432 -d llc -U $env:SHERIFF_DBA_USER -c '\password sheriff_web'
./start.ps1
Invoke-RestMethod http://localhost:3000/api/v1/rolling-market/municipality
```

### Monthly installation

The CronJob calls the reviewed refresh with --archive-assessment and --apply. It archives the official current resource using its ETag and content hash, verifies approved transaction and assessment inputs, calculates dated inventories and statistics, and refreshes the strict and dashboard projections inside the same publication transaction. Conflicting versions for one observation date require review. A newly archived assessment must also be ingested by the upstream assessment workflow before it passes the publication freshness check. Archive collection can complete even if downstream publication is withheld.

In the existing ingestion namespace, ensure the data PVC contains the upstream inputs including neighborhood-inputs.json, current and historical archives and transaction evidence. Use the existing ingestion ConfigMap and secret. Build/load the image through the cluster's existing self-hosted image workflow. Substitute the actual context and namespace in the following commands. Keep the job suspended while verifying it.

```powershell
kubectl config get-contexts
kubectl --context $env:SHERIFF_CONTEXT -n $env:SHERIFF_NAMESPACE get cronjobs,pvc
docker build -f deploy/public-platform/Dockerfile.neighborhood -t sheriff-neighborhood-pipeline:0.2.0 .
kubectl --context $env:SHERIFF_CONTEXT -n $env:SHERIFF_NAMESPACE apply -f k8s/neighborhood-monthly.yaml
$jobName='sheriff-market-check-'+(Get-Date -Format yyyyMMddHHmmss)
kubectl --context $env:SHERIFF_CONTEXT -n $env:SHERIFF_NAMESPACE create job --from=cronjob/sheriff-neighborhood-monthly $jobName
kubectl --context $env:SHERIFF_CONTEXT -n $env:SHERIFF_NAMESPACE logs -f job/$jobName
kubectl --context $env:SHERIFF_CONTEXT -n $env:SHERIFF_NAMESPACE wait --for=condition=complete job/$jobName --timeout=4h
```

Review job exit status, current reporting period and scored count before unsuspending. Replaying a failed refresh with the same verified files preserves committed runs.

### Manual execution evidence

The Linux worker completed on Docker Desktop with one CPU, a 2 GiB limit, the real data volume, the reviewed inputs manifest, official assessment archiving enabled and --apply against llc. It reconciled 77,048 eligible residential sales, reused the existing assessment archive, reproduced the annual digest 3115be81c0ebc2317844efe8d45227a7ea1830189f80e8bc92b339dcbd911620 and published release 2. The subsequent connection verified all 43,980 strict history rows, zero strict current scores and 329 estimated geographic scores. This is **APPLIED AND VERIFIED** for the manual Linux execution. A cluster-side Job still requires a configured context. The manifest rendered with kubectl kustomize, with the schedule suspended.

The tested local site returned the estimated score, denominator date, method and confidence on the map and property page. CSV and Excel for listings 3, 4 and 6 matched their API and PostgreSQL values. [Map](../data/reports/neighborhood/verification/estimated-map.png) · [Property report](../data/reports/neighborhood/verification/estimated-property.png) · [CSV](../data/reports/neighborhood/verification/recent-market.csv) · [Excel](../data/reports/neighborhood/verification/recent-market.xlsx).

After a successful cluster-side manual Job, an operator who has verified the intended context, namespace, image, upstream schedules and PVC can enable recurrence with the following command. It was not run here.

```powershell
kubectl --context $env:SHERIFF_CONTEXT -n $env:SHERIFF_NAMESPACE patch cronjob sheriff-neighborhood-monthly --type merge -p '{"spec":{"suspend":false}}'
kubectl --context $env:SHERIFF_CONTEXT -n $env:SHERIFF_NAMESPACE get cronjob sheriff-neighborhood-monthly
```

Final verification passed all 187 backend tests with zero skips, strict mypy across 133 source files, Ruff formatting and lint, Nuxt type checking, the production build and all ten Playwright tests. Edge crashed during an earlier valuation test. The isolated retry and the complete repeat run both passed. An upstream Starlette deprecation warning remains.
