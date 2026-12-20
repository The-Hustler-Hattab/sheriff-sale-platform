# External property research

The investor detail page groups real estate searches, maps and imagery, official records and address tools next to property characteristics. The same panel works on historical occurrence pages. **Research tools** on a card or map preview fetches that occurrence's details only when opened. External anchors open a new tab with referrer and opener isolation. They use plain anchors without Nuxt prefetch, provider scripts, images or API calls.

## What the resolver knows

The original Nuxt report, search cards and MapLibre previews already received public listing and county IDs, printed parcel strings, address, municipality, ZIP, centroid and source document fields. The existing FastAPI search, validated/experimental valuation resolution, canonical pages and streaming CSV/write-only XLSX exporter are reused. The sheriff parser separately stores the locality printed on the address line in sale_properties.city. Migration 004 exposes that city and state only for the same listing ID and original street. Municipality remains a separate county jurisdiction. A development snapshot supplies these two locality fields from the same published sheriff rows.

The resolver reuses the existing sheriff street normalizer, retains unit identifiers and leading zeros, checks the ZIP or ZIP+4, and prefers a numbered recognizable street with a postal locality. If the postal city is missing it can use state and ZIP. Missing street numbers, unmatched narrative, ambiguous ranges, multiple addresses and multiparcel descriptions suppress address queries. The original address remains available in the record. A unit absent from the source cannot be inferred. Street View, satellite and parcel-map viewpoints use county-matched, in-bounds centroids. They locate an approximate site. FEMA opens a search for the visitor to interpret.

## Supported destinations and evidence

| Provider | Resolution and verification policy |
|---|---|
| Google Maps, Street View, satellite | No keys. Maps prefers latitude/longitude and falls back to a URL-encoded address. The panorama and satellite actions require usable coordinates. Imagery can be absent or depict neighbors. [Official Maps URL specification](https://developers.google.com/maps/documentation/urls/get-started) |
| County property records | The county search results link to GeneralInfo.aspx with an ID. The canonical GeneralInfo route with only the exact 16-character ID returned **both** 0230-K-00012-0000-00 and 6 Michigan Rd for development listing 1. Generated record links rely on the county's verified, singular property identity. Other occurrences open county search. [County parcel search](https://realestate.alleghenycounty.us/search) · [Verified example](https://realestate.alleghenycounty.us/GeneralInfo?ID=0230K00012000000) |
| County GIS | The county GIS Viewer redirect resolves to Experience Builder app 68f5e4ae2f5b47b78cefcdf019e154bd. Its map widget is widget_1 and its web map contains the Web_Parcels map service. Use the documented map_1 viewpoint with WGS84 longitude/latitude and scale. This centers the map and leaves boundary interpretation to the viewer. With missing coordinates the visitor opens the viewer homepage. [County GIS directory](https://www.alleghenycounty.us/Government/Department-Directory/Geographic-Information-Systems-GIS) · [Viewer](https://experience.arcgis.com/experience/68f5e4ae2f5b47b78cefcdf019e154bd/) · [Esri parameter reference](https://doc.arcgis.com/en/experience-builder/latest/build-apps/url-parameters.htm) |
| FEMA | The MSC search accepts an address, place or coordinates. Send the address if usable, otherwise the centroid, otherwise the portal. Link type identifies the search. No classification or risk rating is imported. [FEMA MSC](https://msc.fema.gov/portal/home) · [Published MSC AddressQuery example](https://hfsrb.illinois.gov/content/dam/soi/en/web/hfsrb/projects/projectdocuments/2016/16-023/2016-05-27-16-023-application.pdf#page=53) |
| Google address search | URL-encode the standardized situs as a search query. Names, legal case identifiers and unrelated source text are excluded. |
| Zillow | Accept an operator-verified canonical homedetails URL carrying a numeric ZPID. Optional data access requires a separately authorized provider agreement. [Zillow](https://www.zillow.com/) · [Zillow developer data products](https://www.zillowgroup.com/developers/api/public-data/public-records-api/) |
| Redfin | Accept an exact Pennsylvania property URL with its numeric Redfin home ID. Redfin documents address and unit searches in its consumer interface. [Redfin search instructions](https://support.redfin.com/hc/en-us/articles/45454725122075-Searching-for-a-property-or-address) |
| Realtor.com | Accept a verified realestateandhomes-detail URL with the provider's M-number. Provider feed agreements are separate from public navigation. [Realtor.com](https://www.realtor.com/) · [Address lookup](https://www.realtor.com/myhome/) |
| Homes.com | Accept a verified /property/ URL carrying its alphanumeric ID. [Search instructions](https://www.homes.com/support/2022/07/19/how-do-i-search-for-homes/) · [Listings sources](https://www.homes.com/support/2022/07/18/where-does-homes-com-get-all-their-listings/) |
| Sheriff advertisement and results | The source document type and recorded outcome determine which link applies. Only county sheriff HTTPS PDF paths on the approved host are offered. A whole auction document can cover many properties. |

No authorized commercial identifier feed or address-to-detail API was present. All four public search interfaces support a human entering an address. A stable, provider-supported prefilled address URL applicable across this population was not established. The commercial buttons prefer a verified property page. Otherwise Google receives a plain query with the provider domain followed by the full standardized address, including unit and ZIP when published (for example, `realtor.com 164 WARRENDALE BAKERSTOWN RD, MARS, PA 16046`). If only a verified parcel ID is available, the search uses that identifier and Allegheny County, PA. Missing both leaves the link unavailable. Search results depend on indexing and require the visitor to check the match. The same link type is recorded in exports. A direct URL must come from a verified manual match or an authorized feed including the complete canonical URL. The importer extracts its provider ID and checks the exact host, path and competing identities. A matching URL pattern alone does not attest to the property match. Provider names are used as plain text. No partner affiliation, active listing, proprietary listing content or special API attribution is asserted.

## Database and operations

From the repository root in PowerShell, point `PUBLISHER_DSN` at the intended development PostgreSQL database with migrations 001–003 installed. In an existing installation with the public reader group, migration 004 grants access to the new allowlisted view. A new reader group can be provisioned afterward using the repository's reader setup script. The API login receives SELECT on research_listings. Private mappings, source evidence and revisions stay with the publisher.

```powershell
psql "$env:PUBLISHER_DSN" -X -v ON_ERROR_STOP=1 -f deploy/public-platform/004-property-research.sql
$env:RESEARCH_ENVIRONMENT = 'development'
# Set RESEARCH_DATABASE_URL to the operator's loopback postgresql+psycopg2 connection in this shell.
uv run sheriff-pipeline research-links prepare --auction-month 2027-01
uv run sheriff-pipeline research-links audit
uv run sheriff-pipeline research-links populate
uv run sheriff-pipeline research-links validate
uv run sheriff-pipeline research-links report --provider zillow
uv run sheriff-pipeline research-links refresh --property-id 370870
uv run sheriff-pipeline research-links import --file docs/property-research/verified-mappings.csv
uv run sheriff-pipeline research-links import --file authorized-mappings.csv --dry-run
uv run sheriff-pipeline research-links import --file authorized-mappings.csv
```

Prepare, populate without a file, audit, report and refresh resolve the actual current publication in bounded batches. Existing ingestion and parcel/coordinate enrichment flow through the public views on their next refresh. Verified mappings join once by property ID and exact county parcel ID. Corrected or unresolved links cease to match. Deterministic URLs require no background writes, additional cache, or per-property external query. Public detail responses and exports use the current database transaction. No public management endpoints exist.

**Authorized mapping CSV header**

```csv
property_id,county_parid,provider,url,verification_source,match_method,verified_at,is_active
```

Use exact public property ID and canonical county parcel ID, a supported provider key, a checked canonical property URL, a private source citation, manual or authorized_feed, an ISO timestamp with timezone, and true or false. Compare street number, unit and situs against the authorized source. An identical reimport reuses the active record. A changed record requires review and `--force`. Two properties cannot share an active provider ID. Disable with the existing ID and URL and false. Updates and withdrawals preserve prior rows. A failed CSV rolls back as a unit. Dry runs roll back row changes. Row limit and month filters apply to audits. Import filters are provider and property ID. Batch size controls the public cursor.

The private Streamlit page **Operate → External property links** uses the same importer and validation logic. It shows environment switches, link classes and counts by provider, month and population, verification dates, recent failures, unresolved properties and stale attestations. Age over 365 days queues a review. No remote availability checker runs automatically. Operators may disable a stale record. The mapping form and CSV upload require confirmation.

Rollback the public reader/web build to a revision supporting the previous projection first. Then run `psql "$env:PUBLISHER_DSN" -X -v ON_ERROR_STOP=1 -f deploy/public-platform/rollback/004-property-research.sql`. This removes the research views while retaining private evidence and history. Reapplying 004 restores the views.

## Configuration and extension

Enable outbound navigation with `RESEARCH_LINKS_ENABLED=true`. Set a key's uppercase name followed by `_ENABLED` to false to suppress its URLs. Provider keys are zillow, redfin, realtor, homes, google_maps, google_street_view, google_satellite, county_gis, county_records, fema, address_search, sheriff_ad and sheriff_result. Defaults enable each requested provider. Match API, admin and CLI settings and restart the affected process. The web server needs no provider settings or credentials. For local Compose, set the flags in deploy/public-platform/.env and recreate the API with `docker compose up -d api` from that directory. For a shell-run API, set the flag before launch, for example `$env:ZILLOW_ENABLED = 'false'`. Set it to 'true' and restart to re-enable.

The registry and resolver are in [research.py](../src/sheriff_public/research.py). Extend a provider's label, category, allowed canonical host, ID-bearing path and deterministic resolution strategy there. Add a private database constraint migration for any new persisted provider, then update the typed importer and identity tests. The UI and export link columns consume registry output. New service permissions and licensing must be reviewed independently.

## API, exports and verification

GET /api/v1/listings/{listing_id} and GET /api/v1/properties/{property_id} add research_links, research_address and research_parcel_id. Each action supplies category, provider key, label, available flag, verification flag, classified URL and explanation. Search and map payloads stay small. Compact clients fetch one local occurrence only on demand. The CSV and Excel endpoint retains its existing filter, sort and selection behavior. Research URLs use the same resolver as the detail endpoint. Blank cells and link-type indicators distinguish unavailability from a provider homepage. Excel uses native external hyperlinks to display provider labels. Large workbooks continue the ordered rows onto numbered Properties sheets to respect Excel's per-worksheet hyperlink capacity. Summary uses the entire exported population.

Implementation also touches [the public API](../src/sheriff_public/api.py), [response models](../src/sheriff_public/models.py), [exporter](../src/sheriff_public/exports.py), [publications](../deploy/public-platform/), [CLI](../src/sheriff_pipeline/research_links.py), [private admin](../admin/pages/research.py), [detail panel](../apps/web/app/components/PropertyResearch.vue) and [compact menu](../apps/web/app/components/ResearchMenu.vue). The reader image includes only the existing lightweight shared situs normalizer from the ingestion package.

```powershell
uv sync --locked --group admin
uv run --group admin ruff format .
uv run --group admin ruff check .
uv run --group admin mypy --strict src tests
uv run --group admin mypy --strict admin
# TEST_POSTGRES_URL must select a disposable database separate from the ingestion source.
# Set SHERIFF_TEST_PDF_DIR to the existing official PDF fixtures.
uv run --group admin pytest
npm run typecheck --prefix apps/web
npm run build --prefix apps/web
Push-Location apps/web
$env:PLAYWRIGHT_CHANNEL = 'msedge'
npx playwright test
Pop-Location
# With the December development snapshot served locally
$env:RESEARCH_PREVIEW_URL = 'http://127.0.0.1:3190'
uv run pytest tests/test_research_browser.py
```

[Measured coverage and verification](property-research/coverage.md) · [Desktop](property-research/research-desktop.png) · [Mobile](property-research/research-mobile.png) · [Excel example](property-research/property-research.xlsx) · [CSV example](property-research/property-research.csv)


## Implementation inventory

| Area | New files | Updated files |
|---|---|---|
| Provider and public API | `src/sheriff_public/research.py`, `py.typed` | `src/sheriff_public/api.py`, `models.py`, `queries.py`, `exports.py` |
| Private operations | `src/sheriff_pipeline/research_links.py`, `admin/pages/research.py` | `src/sheriff_pipeline/cli.py`, `admin/app.py` |
| Investor interface | `PropertyResearch.vue`, `ResearchMenu.vue` | `PropertyCard.vue`, `CountyMap.client.vue`, `PropertyReport.vue`, `main.css`, `shared/types.ts` under apps/web |
| Publication and configuration | `004-property-research.sql` and its rollback under deploy/public-platform | `reader.sql`, `Dockerfile.api`, `compose.yaml`, `.env.example` |
| Automated checks | `tests/test_research_links.py`, `tests/test_research_browser.py` | `tests/test_public_platform.py`, `apps/web/tests/discovery.spec.ts`, `apps/web/tests/fixture.mjs` |
| Documentation and examples | This guide, coverage tables and JSON, two screenshots, CSV and XLSX examples in `docs/property-research/` | README and the public-platform and valuation operations guides |
