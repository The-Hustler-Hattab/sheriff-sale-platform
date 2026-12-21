# Downloading search results

Choose **Download results** beside the count and sort controls. The dialog defaults to all matching occurrences. Choose Excel for typed cells, dates and identifiers or CSV for exchange with other tools. Check individual records or use **Select current page**. Selection survives paging and sorting and clears when the search changes. **Clear selection** removes every checked record. Downloading leaves the URL, filters and map position intact. A map viewport limits the export after **Search this area** applies it to the search.

## Public interface

`POST /api/v1/listings/export` accepts the same search object as `GET /api/v1/listings`. A selected request intersects public occurrence IDs with every filter on the server. Use `scope: "all"` to include records beyond the visible page, `"page"` for the requested page and limit, or `"selected"` with an array of positive listing IDs. Results follow the requested order with occurrence ID as the stable tiebreaker.

```json
{"format":"xlsx","scope":"all","search":{"month":"2026-12","bedsMin":3,"valueMin":250000,"ranged":true,"sort":"estimate"}}
```

Search supports year, exact auction date, month or all dates, address/parcel search, status, municipality, ZIP, district, class, use, condition, style, beds, baths, finished area, lot area, year built, market estimate, county assessment, previous price/date, stories, basement garage, displayed estimate availability, range availability and geographic bounds. Numeric range keys accept the same Min and Max suffixes as the discovery API. The estimate sort places unknowns last. The [public search schema](../../src/sheriff_public/models.py) defines all accepted names, bounds and defaults.

## File contents

The Properties sheet and CSV use the same [column allowlist](../../src/sheriff_public/exports.py). One row represents one advertised or archived occurrence. They include public listing and parcel identifiers, address, municipality, state, ZIP, district, auction month/date, source publication, status, case/sale identifiers and reported whole-case amounts. Residential features include bedrooms, bathrooms, finished/lot area, year built, stories, condition, style, exterior, basement, garage and reported HVAC. Valuation columns distinguish approved and experimental points and bounds, point per finished square foot, currency, version, evidence digests, price basis, historical coverage, calculation time, observation date and unavailable reasons. Assessment components, eligible prior sale date/price/count, coordinates, accuracy, source links, update time and export time follow.

The source exposes a whole-case cost and tax bid. An official opening bid cannot be inferred from it. Previous sale price per square foot requires reliable area at the time of that sale. The current assessment does not establish that area. Neighborhood, detailed construction grade and separate cooling data are absent from the allowlisted projection.

Summary counts occurrences, then summarizes linked, distinct properties with observations. Values are grouped by channel, price basis and model version. Unverified identities do not enter the parcel denominator. Municipality and status groups count occurrences. Data Dictionary provides units, source and missing-value semantics. Methodology explains sources, ranges and limitations. Associated Parcels appears for multiparcel advertisements and contains each printed identifier without an allocated case amount.

Excel retains text identifiers, numeric amounts and typed dates. Blank cells represent unavailable data. Zero remains numeric zero. CSV has a UTF-8 BOM, quoted fields, ISO dates and unformatted monetary values. Spreadsheet applications can coerce identifier text when opening CSV. Formula-like strings are escaped for CSV and stored as explicit text in Excel.

## Resource controls

The API uses a batched PostgreSQL cursor, a write-only workbook and a 1 MiB spool threshold before spilling to a temporary file. It streams the prepared response in 64 KiB chunks. The default limits are 25,000 rows per file, two concurrent preparations and 20 starts per minute per worker. Configure `PUBLIC_EXPORT_MAX_ROWS`, `PUBLIC_EXPORT_CONCURRENCY` and `PUBLIC_EXPORTS_PER_MINUTE` in the reader service. A 413 response asks the visitor to narrow the search. A 429 response includes Retry-After. Queries have a 30-second statement timeout. Files are closed at response completion or cleanup. No background service or external storage is required.

The historical December example contains 180 real public occurrences across multiple result pages. [Excel workbook](examples/december-filtered.xlsx) · [CSV](examples/december-filtered.csv) · [Browser dialog](examples/download-dialog.png)


## Sheriff roles and results

Search and downloads accept saleType, category, caseNumber, plaintiff, defendant
and attorney as case-insensitive partial terms. Names are published case roles.
The Properties sheet and CSV join explicit groups with " | ". Ambiguous names
stay together. Excel also contains Legal Parties keyed by listing, sale and
case. Each listing occurs once on Properties, including multi-parcel cases.

Official flags reproduce marked headings without a legal interpretation.
Printed dates are separate from publication and system update times.
A subsequent result has separate remarks, flags, printed date, link and page.
Empty cells include withheld sensitive text. The cost and tax bid and auction
price are whole-case figures. Never sum them over repeated property rows.
Previous price is an eligible county transaction, assessment is a county
observation, and benchmarks and bounds are model outputs. See the
[rollout and field inventory](../public-platform/sale-notices.md).
