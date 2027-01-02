# Phase 5.4 • production release review, December 28, 2026

**GO for the tested Linux worker and cross-platform parity. NO-GO for production activation.** The owner must approve each external action separately. See [ordered operator runbook](phase-5-4-runbook.md).

## Scope and audit

The starting diff from main on upgraded-model was 54 files, 4,826 insertions and 33 deletions. It included private ML tooling and model studies, the local snapshot overlay, CLI, shared dependencies, tests, FastAPI and Nuxt support. The original public API chose between the deployed OLS view and a development-only table snapshot. The development setup copies eight public projections into tables, creates a partial benchmark schema, uses local role names, suppresses OLS and lacks validated precedence. Never apply avm-local.sql, start.ps1 or the loopback publisher to the cluster.

The live read-only inspection reached Vultr postgres-prod/llc, PostgreSQL 18.3, transaction_read_only=on as app. sheriff_sale_platform.sheriff_alembic_version was 0011_blob_sync, matching repository head. Publication SQL is independently versioned through 011. No Alembic upgrade is needed. The owner app lacks CREATEROLE. sheriff_web has SELECT on the rolling publication, lacks UPDATE there and has no direct ledger access. sheriff_avm did not exist. The production experimental channel pointed to ab949c28-db2a-48d2-992e-9e03cbe94489, countywide_ols_fhfa_2026q3_v1, with 2,911 benchmark results. Its existing validated database flag is an OLS eligibility gate. It does not validate the XGBoost model.

The inspected view chain runs from occurrences, coordinates, valuations and listings through active_benchmarks and resolved_listings, then research_situs/research_listings, legal_listings with sale_notices and supplemental postponements, market_listings and rolling_market_listings. Calendar, deeds, assessments, listing_market_areas, market_quarterly_statistics, rolling_market_history, rolling_market_current and dashboard_market_current remain on their existing sources. Both before_sync materializations remain intact. A separate terminal view avoids rewriting upstream projections or refreshing their materializations. The reader sees validated rows first, then the explicitly activated experimental provider. With no AVM selection it sees the previous resolver. A changed identity, assessment, location or physical attribute suppresses a stale AVM row. Multi-parcel and unverified listings cannot acquire a point. OLS in FHFA Q3 dollars stays separate from nominal USD.

The local trial used a new Windows port 55497 database postgres as avmtest on **18.3**. One consistent read-only snapshot supplied the eight existing public projections and six OLS ledger tables. Real projection rows were materialized as test tables. Independently, the synthetic migration test ran the actual source schema and publication 001–011 plus 012 and 013 in disposable schemas. The original avm_local database and Docker volumes were not used for this upgrade.

## Database execution record

| Operation | Disposable 18.3 | Existing avm_local | Production llc |
|---|---|---|---|
| Ingestion schema/data changes | NOT REQUIRED | NOT REQUIRED | NOT REQUIRED |
| Source copy into test tables | APPLIED AND VERIFIED | NOT REQUIRED | NOT REQUIRED |
| Publication 012 and cache 013 | APPLIED AND VERIFIED | NOT REQUIRED | CREATED BUT NOT APPLIED |
| DBA worker role and owner grants | APPLIED AND VERIFIED | NOT REQUIRED | CREATED BUT NOT APPLIED |
| Registration, input snapshot, prediction import and historical membership | APPLIED AND VERIFIED | NOT REQUIRED | CREATED BUT NOT APPLIED |
| Experimental activation and rollback rehearsal | APPLIED AND VERIFIED | NOT REQUIRED | CREATED BUT NOT APPLIED |
| Materialized refresh | NOT REQUIRED | NOT REQUIRED | NOT REQUIRED |
| AVM API availability | APPLIED AND VERIFIED | APPLIED AND VERIFIED | CREATED BUT NOT APPLIED |

The live application was left unchanged. No live API rollout, Kubernetes mutation, Azure upload or Secret change took place. After Docker recovery the existing avm-db container was restarted with its original volume. Its avm_local database retained all 9,400 occurrences and 2,737 estimates. Edge verified the application at http://localhost:3000/sheriff-sales, including the map and both exports. The separate disposable preview ran on 3054/8054, then stopped. The original development flag remains supported. Registration, ledger and DDL rollback are separate. Roll back the channel and API, retain history, and use a verified backup for damage recovery.

## Release evidence

- Model allegheny_residential_xgb_v1_bf6fcc73dfaa_105650729aa6, trained through 2025-06-30. No new training. The selected model, original OLS and private research remain unchanged.
- The deterministic ZIP is 3,506,454 bytes. SHA-256 is 87d3961adc2eddee5df9aa4ed15a4292f9a6559d09cc3e851ea3a27f30537840. It contains point.ubj, q80-0.ubj, q80-1.ubj, inference-only manifest.json and checksums.json. The immutable image pins the external ZIP digest. The native smoke test expects $379,630.52, $90,886.95 and $493,244.31 for an all-missing synthetic vector. These are never displayed as property data.
- The reference is the December 27, 2026 valuation day, not a live market feed. Subject features and a minimised two-year eligible sales pool are separate PostgreSQL inputs. Neither is uploaded with the model. The inputs command pins the reviewed source, verifies its property hash and refuses drift. The API projection alone lacks full quality, geography, property and comparable evidence. **Future input preparation needs an independently reviewed refreshed feature snapshot and reference hashes.** The worker cannot manufacture new evidence from the public cards. Its refresh mode can advance only an already active version and only to a newer approved date. Incremental scoring reuses approved equal fingerprints and expected results. Full scoring recomputes all rows. The schedule must remain suspended until this operational feed is established and tested.
- The worker holds a session advisory lock while scoring and uses one consistent repeatable-read snapshot. No publication locks are held during inference. It limits the approved input blobs to 64 MiB combined, scores 128 subjects per batch, uses a two-year grid with strict recording cutoffs, a 320 MB DuckDB budget and one native thread. Final staging is transactional and serialized with promotion. A concurrent ingestion change is checked against current identities and the live resolver also suppresses changed inputs. The worker reads pending and cached views and executes the restricted stage function. It cannot update the six shared tables directly, activate a first model, change versions or mark a run validated. The owner alone registers packages, approves evidence and chooses a release.
- Reconnected after commit. Test input digest 84e32c128dffed4957fee786ffada128ef63690c852cfc63fdbd6fd9f4e6a8db, run 84e32c12-8dff-ed49-57fe-e786ffada128, validated false. All 2,911 unique properties matched reference cents and eligibility, with 2,737 points, 160 unsupported classifications and 14 unusable areas. All 9,400 listing IDs remained unique with zero unexplained omissions. The resolver has 128 columns. The original OLS channel was unchanged. Repeated imports produced one release. Altered outputs failed, and reverting to OLS, restoring XGBoost, validated precedence and staleness tests passed.
- Standalone Windows full scoring took 12.31 s with 313 MiB peak working set. Test-process peak reached 346 MiB. Repeat processing reused 2,911 rows in 0.51 s. The independent fixture comparison passed on Windows. The experimental 80% range covered only 35 of 64 recent sheriff sales. No guarantee, validation or appraisal claim is justified.
- Ruff, strict mypy, frontend type checking and production build passed. Host Node 22.12 emitted an engine warning. Use Node 24 for release. PostgreSQL suite 236 passed and 5 optional skips before the added release tests. Subsequent checks passed 11 public migration/API tests, five release tests and two Edge workflows. After Docker recovery the default suite passed 185 tests with 61 fixture-dependent skips and one warning. The database release checks and browser tests were run separately with their fixtures enabled. Browser checks covered 24 cards, detail, map marker and popup, filtered sort, suppression, desktop, mobile, CSV and XLSX. Outputs are private under data/avm/screens54. actionlint passed all workflows. kubeconform strict passed the CronJob, API Deployment and Service against Kubernetes 1.32. Cluster-specific admission and live schedule states were not inspected.

## Linux Docker verification

Docker Desktop 25.0.3, local worker image ID sha256:325f553ed0be3d9c7d3b9388a8288bc433e3b134ac7e09a5da51a52776d456c8. This is a local image ID only. Deployment must use the registry digest from the approved workflow. Each run used a fresh container, read-only root, one CPU, 1 GiB memory, no extra swap and a 768 MiB temporary filesystem. Memory is the kernel cgroup high-water mark, which differs from Windows process working set.

| Trial | Seconds | Peak MiB | Result |
|---|---:|---:|---|
| Network-disabled parity | 12.87 | 143.79 | Exact digest across all 2,911 reference records |
| Full PostgreSQL 18.3 replay | 12.08 | 145.21 | 2,737 estimates and 174 suppressions reconciled |
| Same-version incremental replay | 0.88 | 84.39 | 2,911 reused, same run UUID |

The network-disabled benchmark compared property ID, point and both endpoints to the cent, reason, evidence and comparable count. Database trials used the same verified ZIP mounted read-only and the isolated Windows PostgreSQL 18.3 fixture through Docker Desktop. Neither exercised Azure. The existing 100m CPU and 256Mi memory requests and 1 CPU and 1Gi limits are retained for the initial suspended job. This test measured the CPU limit, not performance under a contended K3s node. Check node capacity and manual Job metrics before scheduling.

## Merge behavior and gates

The existing API and web push workflows match this branch on main and can roll out their respective services under their existing environment gates. The API manifest sets PUBLIC_AVM_RELEASE=0. A later deployment of that manifest also resets the flag, so reconcile it during release review. PUBLIC_EXPERIMENTAL_ESTIMATES remains required. PUBLIC_AVM_LOCAL selects only the legacy isolated preview. Simultaneous AVM flags are rejected. No model dependencies enter the API image.

The broad ingestion workflow still validates, builds and tests on main. Both the registry push and deploy job now require manual dispatch. This affects all ingestion changes. The existing deploy.sh explicitly suspends both jobs on intentional redeployment, despite older documentation suggesting preservation. Keep activate.sh and its evidence gates. Do not dispatch ingestion for an AVM-only release. The valuation workflow builds and imports on relevant pull requests. It has no main push trigger. Only a manual main dispatch with deploy_suspended=true publishes a digest and applies a suspended CronJob. No workflow executes migrations, registration, a manual valuation Job, activation or unsuspension. No live schedule was changed.

| Stage | Recommendation |
|---|---|
| Code and disposable Windows tests | GO for review |
| Linux container and parity | GO for the tested model, image and snapshot. Repeat on image or model changes |
| Roles and migrations | GO for DBA review only. NO-GO to execute without backup, target verification and authorization |
| Private model storage | NO-GO until data owner approves container, scoped SAS, retention and upload |
| Worker and manual Job | NO-GO pending cluster capacity, approved registry digest, permissions and explicit deployment approval |
| Experimental activation | NO-GO pending fresh reconciliation, review of recent errors and separate authorization |
| Scheduled refresh | NO-GO pending renewed feature evidence, manual Job, health checks and schedule approval |
| Validated publication | NO-GO. Out of scope and unsupported by current evidence |
