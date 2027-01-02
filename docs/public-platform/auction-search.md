# Auction search and filters

## Which records appear first?

The web search compares the printed dates returned by `GET /api/v1/auctions` with the current date in America/New_York. It uses the latest advertised month when the URL has no date criteria. A date or period with only upcoming auction dates defaults to Advertised, including the whole sale day through local midnight. There is no reliable auction cutoff time in the publication. Past dates, mixed periods, an unbounded All auction dates search and an unavailable calendar default to All properties.

An explicit `status` in the URL always wins. For example, `?month=2027-01&status=all` shows every January occurrence. Removing the status chip restores the date-based default. Clear all returns to the route’s defaults, including any scope inherent in an archive URL. The web app passes the effective status to listings, map, preview and downloads. Direct API users who omit status still receive all matching records.

## Reading status and counts

The search uses the resolved `status` in `sheriff_sale_public.rolling_market_listings`, which already accounts for subsequent published results and eligible postponements. Advertised is the display name for `ACTIVE`. It does not guarantee availability. Original notice wording, normalized source status and reported auction outcomes remain distinct. CSV and Excel data columns retain the existing status codes. The Excel summary uses display labels.

`GET /api/v1/listings` returns two additional fields.

- `status_counts` contains counts by code, before paging. Only codes with matches are returned. The interface renders missing known codes as zero, exposes new codes and groups blank or null values under `UNKNOWN`.
- `latest_record_update` is the maximum document update timestamp for the same set, or null when unavailable. It describes the latest matching record update, not a live availability check or a site refresh.

One grouped query replaces the previous total query. It applies the shared predicates except status, including bounds and market geography. It counts distinct listing IDs within each status. A listing ID identifies one occurrence with one resolved status. Two appearances of the same parcel can count twice. All properties sums the buckets. The selected bucket determines the paginated total. Markers use the same criteria, restricted to verified coordinates and the existing 500-point limit. Changing page or sort does not reload map points.

## Filter inventory

| Location | API fields |
| --- | --- |
| Search and primary controls | `q` for address, municipality, ZIP or parcel, `month`, `saleType`, `use` (county property use), `bedsMin`, `bathsMin`, `status` |
| Map | `bbox` from Search this area, paired `areaLevel` and `areaCode` from a market layer |
| Auction information | `year`, `date`, `category` |
| Location | `municipality`, `zip`, `district`, `neighborhood` |
| Property characteristics | `type` (county class), `style`, `condition`, `garage`, `stories`, ranges for `built`, `beds`, `baths`, `living`, `lot` |
| Financial information | Ranges for `assessed`, `value`, `caseCost` |
| Legal and court information | `caseNumber`, `plaintiff`, `defendant`, `attorney` |
| Historical transactions | `previousFrom`, `previousTo`, `previousPrice` range for the previous eligible deed |
| Advanced analytics | `scored`, `confidence`, `marketAvailable`, `valued`, `ranged`, ranges for `activity`, `turnover`, `annualChange`, `threeYearChange`, `fiveYearChange`, `marketPrice`, `marketSales` |
| Result controls | `sort`, `page`, `limit` |

Ranges take inclusive Min and Max suffixes. Each filled endpoint counts as one field. Bedroom and bathroom minimums are shared with the primary bar so exact values can be entered in the dialog. They are excluded from the More filters count and the dialog-wide reset. Section reset clears the fields in that section. Cancel and Escape discard the draft. After 350 ms of inactivity, a valid changed draft requests `GET /api/v1/listings/count` with the effective search. A new edit or closing the dialog cancels that request. Preview failure leaves the apply action available.

The county class groups broad categories. Property type uses the more specific county use to distinguish single-family homes. Sale type follows the published sale label and remains separate from foreclosure category. The new `caseCostMin` and `caseCostMax` filter the entire case’s cost and tax bid. No separate opening bid or unrestricted previous-sale date is available in the publication.

## Query cost

The public API pool disables PostgreSQL JIT compilation on its own connections. EXPLAIN showed that join estimates on the expanded publication were large enough to trigger compilation, even for small result pages. The read-only default, 4.5-second statement timeout and 500-point marker limit remain in place. The metadata cache now fills its categorical choices from one aggregate query with independent sorted, distinct arrays capped at 500 entries per field.

## Compatibility

No database migration, backfill, refresh, permission update or new dependency is needed. For a future release, update the API before the web client. The marker response adds status, bedrooms, bathrooms and living area. The new client also needs status counts, the preview route and the explicit all-status selector. The original API clients can keep using their existing query parameters.
