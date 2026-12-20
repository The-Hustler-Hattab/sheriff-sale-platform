# Public platform delivery record

The public application ran locally in its two production Docker images against an isolated PostgreSQL preview. The preview used the public field projection from the configured source database. The source connection was read-only. Publication installation, refresh, role creation, fixture writes and centroid import were exercised locally.

| Phase | Implementation and files | Database work | Verification, limitations and handoff |
| --- | --- | --- | --- |
| 1 · Discovery | architecture.md, data-availability.md, database-design.md, api-contract.md, seo-strategy.md, implementation-plan.md | Inspected the actual tables, indexes, columns, document vocabulary and revision 0006_transaction_ingestion. | Latest advertisement covered January 4, 2027. Earlier results-only cycles keep their document identity. Next phase used these verified fields. |
| 2 · Publication and API | deploy/public-platform/001-publication.sql, reader.sql, refresh.sql, src/sheriff_public, tests/test_public_platform.py | Separate projection, two materialized views, reader grants, date/property indexes, empty prediction contract. | Actual migration tested in disposable schemas. Synthetic tests cover same-case outcomes, revisions, multiple parcels, missing attributes, privacy, pagination, bounded filters and errors. The preview reader lacked source-schema USAGE and coordinate INSERT. |
| 3 · Discovery | apps/web Nuxt configuration, Discovery, FilterPanel, PropertyCard, format helpers and CSS | Reads public listings, calendar and facets. | SSR returned 419 January records. Playwright exercised past months, combined filters, fast changes, URL reload, mobile layout and the empty state. |
| 4 · Details | PropertyReport, property/[slug], listing/[id] | Verified county IDs group appearances. Separate assessment and deed queries prevent multiplication. | Real detail returned 200 and an obsolete address slug returned 301. Unknown matches retain a dated occurrence page. Release publication timestamps may be absent. |
| 5 · Geography | CountyMap.client.vue, public/maps, centroids.py | Local March 2025 import joined 2,910 distinct PINs. Of the 419 latest records, 350 had verified identities and 349 had coordinates. | Checked clusters, marker selection and real map rendering. Properties without points remain in the ordinary list. A viewport filter restricts results to known locations. Points identify approximate parcel locations. |
| 6 · SEO | archive, municipality, ZIP and guide pages, metadata composable, robots and XML routes | Bounded sitemap queries select current canonical addresses. | Verified SSR HTML, real geography and month pages, unknown month 404, sitemap index and property shard 200. Arbitrary search state is noindex. |
| 7 · Investor research | useFavorites, saved page, PriceHistory, comparable and valuation endpoints | Precomputed estimates only. Comparables use eligible priced single-parcel deeds from other publicly linked properties. | Browser tests covered local bookmarks and the unavailable estimate. Sparse comparable coverage is expected. Published deed eligibility can carry a provisional event identity. No forecast was produced. |
| 8 · Release verification | Dockerfiles, Compose, Kubernetes configuration, operations.md, snapshots, browser tests | Measured with a local least-privilege login and real allowlisted data, separate from disposable synthetic regression schemas. | Both production images built and served working SSR/API requests. Deployment to a cluster requires operator-supplied registry, credentials, ingress hostname and TLS. |

## Checks executed

- Ruff format and lint passed. Strict mypy passed across 105 source and test files.
- The full pytest run passed 166 tests in 212 seconds, including the PostgreSQL regressions and archived official PDF cases. Starlette emitted one dependency deprecation warning about its TestClient HTTP transport.
- Nuxt strict type checking and production build passed. All three Playwright scenarios passed. Tests exercised SSR, month changes, bedroom and bathroom filters, numeric advanced filters, address search, reload, back navigation, saved cards, missing coordinates, marker selection, estimate disclosure, empty results and simulated API failure/recovery.
- Tested 375, 390, 768, 1024, 1440 and 1920 pixel widths. No document-level horizontal overflow was observed. The automated mobile axe scan passed its WCAG A/AA checks. This is scoped to the tested page state. A complete assistive-technology audit remains outstanding.
- Screenshots from the real local preview are in [screenshots](screenshots/). Review identified a collapsed map canvas and a clipped mobile toolbar. Both were corrected. A fast-filter test exposed a lost URL update, which was fixed before the successful run.

## Measurements

The publication snapshot contained 9,398 property occurrences, 4,112 deed projection rows and 2,911 assessment observations. Read-only EXPLAIN ANALYZE of the source occurrence and deed projections measured 18.67 s and 10.86 s respectively, supporting the decision to move those joins off the request path. On the localhost snapshot a representative indexed bedroom search executed in 0.467 ms (44 shared hits) and a property read in 0.084 ms (6 hits).

| Local Docker measurement | Result |
| --- | ---: |
| API image size, Docker inspect | 162,111,597 bytes |
| Web image size, Docker inspect | 237,617,906 bytes |
| Warm API container memory, Docker stats | 59.96 MiB |
| Warm web container memory, Docker stats | 136.7 MiB |
| Discovery SSR, median of five sequential requests | 55.8 ms |
| Filtered listings API through web proxy, median of five | 25.4 ms |
| Property API through web proxy, median of five | 7.0 ms |
| Property detail SSR including histories, median of five | 92.5 ms |
| Cold discovery client script bytes including lazy map, Resource Timing | 362,490 |
| Desktop discovery lab LCP | 664 ms |
| Desktop discovery lab cumulative layout shift | 0.00375 |
| Longest observed interaction during filter open/close | 256 ms |

These are loopback measurements with headless Edge and software WebGL. The interaction sample exceeded the 200 ms target. Field INP and production 75th-percentile Core Web Vitals require deployed traffic. Load testing under cluster CPU quotas, historical release retention checks and operator verification of the target database grants remain release tasks.

## Operations handoff

Use [operations.md](operations.md) for deployment, provider attribution, centroid import, refresh and test instructions. Original advertisements absent from the source archive cannot be reconstructed from results. Forecast publication depends on a separately validated model. Historical deed price per square foot is withheld without a reliable sale-time area. The default map uses self-hosted county and Census layers with no paid map account.
