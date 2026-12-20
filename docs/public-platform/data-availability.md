# Data availability

Read-only catalog discovery found 16 tables and 11 views in sheriff_sale_platform. At inspection, one current LISTINGS document covered January 4, 2027 and 23 current RESULTS documents covered January 2025 through December 2026. One failed and one superseded results document were outside the published selection. Only plpgsql was installed.

| Feature | Availability | Evidence and boundary |
| --- | --- | --- |
| Auction calendar, archives, status | AVAILABLE | source_documents.is_current, document_type, sale_date and sale_records.sale_status. Results-only dates cannot establish original advertisements. |
| Official source, freshness | AVAILABLE | source_url, published_at when known, updated_at. Download time does not establish publication time. |
| Address, municipality, ZIP, parcel search | PARTIALLY AVAILABLE | sale_properties address fields and parcel_ids. Some events have no published property row. |
| Repeated appearances, multiple parcels | PARTIALLY AVAILABLE | sale_records by date, sale_number and case_number, sale_properties and parcel ordinals. Only verified single-parcel identities support property-level histories. |
| County characteristics and assessment history | PARTIALLY AVAILABLE | current_enriched_sale_properties gates property_id by review/current evidence. Assessment observations and change intervals identify observed values. Bedrooms, full/half bathrooms, finished area, lot, year, style, grade, condition, exterior, basement, HVAC, school district and basement garage spaces are nullable. Garage coverage is limited to basement spaces. |
| County land/building/total values | PARTIALLY AVAILABLE | property_assessments county values, in dollars, with assessment_as_of_date. |
| Nominal deed history | PARTIALLY AVAILABLE | confirmed transaction_parcels and current_property_transactions. Market eligibility follows the persisted current source decision. Shared deed consideration cannot be allocated. Offline market-preview decisions are unpublished. |
| Cost and tax bid, reported result | PARTIALLY AVAILABLE | sale_records.cost_and_tax_bid and sale_price. These belong to the auction case, even if multiple parcels are described. |
| Photographs | UNAVAILABLE | No licensed property images in the ingestion schema. |
| Map points and spatial comparisons | REQUIRES ENRICHMENT | No coordinate columns or PostGIS. Join an authorized WPRDC centroid export by exact county PARID offline. Retain source, vintage and accuracy. |
| Estimated market value, prediction bounds | REQUIRES MODEL DEVELOPMENT | Countywide and sheriff regression reports are retrospective. No validated predictions are published. |
| Comparable sales | PARTIALLY AVAILABLE | Requires eligible single-parcel deed observations plus sufficiently similar verified assessed properties. Review-only classifications cannot qualify. |
| Auction availability, next scheduled date | PARTIALLY AVAILABLE | Show a printed continuation date or dated advertisement with attribution. Elapsed time supplies no outcome. |
| Favorites | AVAILABLE | Local browser storage only. |

Geography source under evaluation: [WPRDC parcel centroids](https://data.wprdc.org/dataset/parcel-centroids-in-allegheny-county-with-geographic-identifiers).
