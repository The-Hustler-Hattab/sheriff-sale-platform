# Development runbook

Use PowerShell from the repository root. The publisher needs the private frozen research directory and separate local matching evidence. The public reader and web server only read the publication. Use separate publisher and reader logins. Install the existing locked environments with `uv sync --locked --group admin` and `npm ci --prefix apps/web`.

## Setup and migration

Set `VALUATION_DATABASE_URL` in the operator environment to a SQLAlchemy PostgreSQL URL on loopback and `VALUATION_ENVIRONMENT` to `development`. Provide a native PostgreSQL publisher DSN in `PUBLISHER_DSN` and the read-only SQLAlchemy URI in `PUBLIC_DATABASE_URL`. Keep credentials outside git. For the current development snapshot, the source views were already populated and the migrations and role grants below have already run.

```powershell
$env:VALUATION_ENVIRONMENT = 'development'
# On a new publication only, install 001 first.
psql $env:PUBLISHER_DSN -v ON_ERROR_STOP=1 -f deploy/public-platform/001-publication.sql
psql $env:PUBLISHER_DSN -v ON_ERROR_STOP=1 -f deploy/public-platform/002-experimental-benchmarks.sql
psql $env:PUBLISHER_DSN -v ON_ERROR_STOP=1 -f deploy/public-platform/003-benchmark-evidence.sql
# On the current application revision also install the research integration.
psql $env:PUBLISHER_DSN -v ON_ERROR_STOP=1 -f deploy/public-platform/004-property-research.sql
# New reader group only. For an existing group apply the resolved_listings grant alone.
psql $env:PUBLISHER_DSN -v ON_ERROR_STOP=1 -f deploy/public-platform/reader.sql
```

## Score, check and switch

```powershell
uv run sheriff-pipeline valuations audit
uv run sheriff-pipeline valuations register --model-version countywide_ols_fhfa_2026q3_v1
uv run sheriff-pipeline valuations build-ranges
uv run sheriff-pipeline valuations predict --scope latest --dry-run
uv run sheriff-pipeline valuations predict --scope latest
$run = uv run sheriff-pipeline valuations predict --scope sheriff-sales --batch-size 200 | ConvertFrom-Json
uv run sheriff-pipeline valuations validate --run-id $run.run_id
uv run sheriff-pipeline valuations publish --channel experimental --run-id $run.run_id
uv run sheriff-pipeline valuations report
uv run sheriff-pipeline valuations history
uv run sheriff-pipeline valuations refresh
```

Use `--month 2026-12` or `--property-id 370870` to prepare or diagnose a bounded subset. Subset runs seed the input cache. Restart after interruption with the same command. Completed subsets are reusable, and an interrupted transaction rolls back its unfinished work. One advisory lock serializes operator actions. The cache includes features, model and range identity, quality policy, and eligibility date transitions. A full run captures one repeatable-read population. One channel row switches its entire membership. Invalid or changed public inputs suppress old points. The time and range belong to the selected prediction. Case totals and independent parcel estimates are never added together.

Set `VALUATION_AUTO_REFRESH=1` in the development ingestion worker to refresh after successful ingestion, backfill, reprocessing or persisted parcel matching. Configure the publisher for the same database as ingestion. The refresh checks the already active version, refreshes actual materialized source projections, evaluates changed features and checks the entire run before switching. In the projection-only snapshot the source projections are ordinary tables. Schedule the same lightweight refresh periodically to record age-related exclusions. Repeating an unchanged run reuses its ID. Views check age at read time, even between runs.

Use **Pipeline operations** in the private Streamlit application for the same commands. Version history provides the UUID for checks, activation and rollback. Write actions require confirmation of the publication target. The execution monitor records failures and command output. Audit reports per-month counts. Build-ranges reports observed subgroup errors. Prediction output includes exclusions.

## Start, disable or roll back

```powershell
$env:PUBLIC_EXPERIMENTAL_ESTIMATES = '1'
$env:PUBLIC_SITE_ORIGIN = 'http://127.0.0.1:3190'
uv run --group public-api uvicorn sheriff_public.api:app --host 127.0.0.1 --port 8190
# In a second PowerShell window
$env:NUXT_API_ORIGIN = 'http://127.0.0.1:8190'
$env:NUXT_PUBLIC_SITE_ORIGIN = 'http://127.0.0.1:3190'
$env:NITRO_HOST = '127.0.0.1'
$env:NITRO_PORT = '3190'
npm run build --prefix apps/web
node apps/web/.output/server/index.mjs
```

The reader enables the experimental channel only for the exact value `1`. Remove the variable and restart the API to disable it. Approved existing estimates take precedence. To revert a switch use `uv run sheriff-pipeline valuations rollback --channel experimental --run-id $previousRunId`, where the ID comes from a previously activated full run. Fresh requests read the switched version. Calendar/facet caches contain no estimate values.

## Recover evidence

Verify the manifest against the local v3 report, original read-only inputs and private crosswalk. Restore the original versioned files from backup. Where only frozen upstream inputs survive, follow the offline replay command in [the research report](../countywide-regression.md) with a **new** output directory. Reconcile the expected digests before restoring verified files to the evidence directory. Preserve the existing research archive. A mismatch stops registration/scoring. If row evidence is missing but a prior verified registration recorded size support, a new run can still compute eligible points. An unavailable or unverified crosswalk withholds bounds. A previously activated valid snapshot remains intact on failure.

## How to replace v1

Add an immutable backend provider and new manifest under its own version. Declare required features, units, dated input policy, price basis, validity window and range method. Add the new loader to the operator CLI's version dispatch. Extend the feature projection only when the new provider needs additional approved inputs. A new basis, feature schema or calibration needs a new versioned identity. Register the digest and evidence. Keep old rows and artifacts.

Use separate calibration data and untouched time- and parcel-separated testing. Compare with the sheriff-linked baseline on identical parcels, inspect size-band bias, range coverage, width and eligibility. Generate a full shadow membership and compare paired results with `uv run sheriff-pipeline valuations history --run-id $oldId --compare-run-id $newId` before approving a switch. The comparison reports coverage on intersecting parcel IDs and computes average point changes only for a shared basis. The isolated fixture in `tests/test_benchmarks.py` switches a range-bearing provider to a different-basis point-only provider, then reactivates the original run. Approve experimental activation separately from any future validated release. The validated publication retains its own gates.

## Manual release boundary

The CLI deliberately accepts only an explicitly configured loopback development database. For production an authorized operator must separately review the immutable artifacts, held-out evidence, public grants and resource limits, stage and verify the release against a source-consistent copy, and adapt the publisher connection policy through the normal release process. Apply the numbered public migrations before upgrading readers. Keep experimental reads opt-in. No production execution is part of the development run.


## Verify a development release

Set `TEST_POSTGRES_URL` to a disposable database distinct from the configured ingestion target. The suite creates and removes randomized schemas there. Set `SHERIFF_TEST_PDF_DIR` to the official PDF fixtures. To include the real snapshot browser test, start both preview processes and set the optional preview variables before pytest.

```powershell
$env:VALUATION_PREVIEW_URL = 'http://127.0.0.1:3190'
$env:VALUATION_SAMPLE_DIR = (Resolve-Path docs/valuation/examples).Path
uv run ruff format .
uv run ruff check .
uv run mypy --strict src tests
uv run pytest
npm run typecheck --prefix apps/web
npm run build --prefix apps/web
Push-Location apps/web
$env:PLAYWRIGHT_CHANNEL = 'msedge'
npx playwright test
Pop-Location
```

The opt-in real browser test expects the December development snapshot with the January 2027 latest advertisement. Omit the sample directory to keep generated downloads in the pytest temporary directory.
