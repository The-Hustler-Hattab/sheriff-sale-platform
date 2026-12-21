# Run the public site

Use PostgreSQL with the existing sheriff_sale_platform ingestion schema at revision 0007_sale_notice. The public migration is independently versioned. Test the migration and refresh on a disposable copy before scheduling a release.

For existing installations follow the [notice upgrade and recovery steps](sale-notices.md).

## Publish

1. Connect as a dedicated publisher with permission to create the public schema, read the source tables and reference properties(id). Run `psql "$PUBLISHER_DSN" -v ON_ERROR_STOP=1 -f deploy/public-platform/001-publication.sql` once, then apply `002-experimental-benchmarks.sql`, `003-benchmark-evidence.sql`, `004-property-research.sql` and `005-sale-notices.sql` from the same directory. Use the native PostgreSQL URI format with psql.
2. A DBA runs reader.sql once, provisions a fresh login with no ownership or other group memberships, and grants it sheriff_public_reader. Inspect effective privileges, including grants inherited from PUBLIC. The login should read only the granted relations listed in `reader.sql` in the application schemas. Store the login URI in the deployment secret using postgresql+psycopg2://.
3. After the ingestion and match jobs finish, run refresh.sql with the publisher role. The three materialized views refresh atomically. Ordinary readers can wait on the refresh lock. Schedule refreshes outside peak traffic.
4. Archive the [March 2025 WPRDC centroid release](https://data.wprdc.org/dataset/parcel-centroids-in-allegheny-county-with-geographic-identifiers/resource/3fab7152-3f11-4788-8372-4c33f86ea813). With PUBLIC_PUBLISHER_URL set, run `uv run --group public-api python -m sheriff_public.centroids path/to/parcel_centroids_2025_march.csv`. The importer uses exact verified county PINs and removes ambiguous points. The vintage date represents the month of the release. A centroid locates a parcel approximately and does not identify a building entrance. Rerun after adding properties.
5. A future validated model publisher can write valuations in one transaction. Require documented out-of-sample coverage, model and data quality and methodology before releasing any row.

## Local services

Set PUBLIC_DATABASE_URL in the API process environment. From the root run `uv run --group public-api uvicorn sheriff_public.api:app --host 127.0.0.1 --port 8000`. Use Node 24.15 or later in the 24 series. In apps/web run `npm ci` followed by `npm run dev`. The web server proxies the API on loopback by default. Set NUXT_API_ORIGIN for a different API address, NUXT_PUBLIC_SITE_ORIGIN for canonical URLs and NUXT_PUBLIC_SITE_NAME for branding. Production web builds use `npm run build` and `npm run preview`.

For Compose, copy deploy/public-platform/.env.example to a private .env alongside it, set the reader URI and run `docker compose up --build` from that directory.

## Kubernetes

Build the API from the repository root with `docker build -f deploy/public-platform/Dockerfile.api .` and the web image with `docker build apps/web`. Push through the installation's normal release process. Replace image references, site origin, host, TLS secret and optional ingress class in kubernetes.yaml. Provision the sheriff-public-reader Secret with key url. Only the Nuxt service has an ingress. Set ingress request limits and compression according to the installed ingress controller. The manifests are templates and require operator deployment.

Both containers run without root privileges. The API bounds read latency, connection pool size, response page sizes and marker counts. Use GET /api/v1/health for readiness. Inspect the API OpenAPI description at /api/openapi.json on the API service.

## Basemap terms and cost

The default map serves local generalized [municipal boundaries](https://services1.arcgis.com/vdNDkVykv9vEWFX4/arcgis/rest/services/AlleghenyCountyMunicipalBoundaries/FeatureServer), [county rivers](https://data.wprdc.org/dataset/allegheny-county-major-rivers) and [U.S. Census transportation lines](https://tigerweb.geo.census.gov/arcgis/rest/services/TIGERweb/Transportation/MapServer). Preserve county and Census attribution. The map incurs the site's static bandwidth costs and has no per-tile provider charge. The WPRDC centroid release lists CC0. Its approximate coordinates describe the archived parcel vintage. The map has no street-level detail beyond the bundled generalized layers.

NUXT_PUBLIC_MAP_STYLE may point to a licensed MapLibre style. Supply the provider's required attribution, logo, traffic allowance and commercial plan when applicable. Provider charges depend on usage and plan. [MapTiler commercial terms](https://www.maptiler.com/terms/cloud/).

## Verification

Run the four root AGENTS.md quality commands. TEST_POSTGRES_URL must identify a disposable database distinct from the ingestion database. For browser tests build apps/web, install Playwright Chromium or set PLAYWRIGHT_CHANNEL=msedge, then run `npx playwright test` in apps/web. The test configuration launches a dedicated synthetic publication on 8174 and a localhost SSR process on 3174. Published screenshots come from a separate read-only local preview of real records.

Geographic layers, quarterly statistics, source licensing, scoring validation and refresh procedures are documented in [Neighborhood market intelligence](../neighborhood-market-intelligence.md).
