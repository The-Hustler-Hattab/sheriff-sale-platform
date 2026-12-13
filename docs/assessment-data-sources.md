# Allegheny County assessment sources

Verified December 12, 2026 in America/New_York. The catalog is maintained by the Western Pennsylvania Regional Data Center (WPRDC) and the County organization is the publisher of record. The Office of Property Assessments maintains the assessment data. The WPRDC catalog names Mary Beth Snyder as steward and lists LandHelp@AlleghenyCounty.us. [Official WPRDC catalog](https://data.wprdc.org/dataset/property-assessments) · [CKAN package metadata](https://data.wprdc.org/api/3/action/package_show?id=property-assessments)

Package ID `2b3df818-601e-4f06-b150-643557229491`. CKAN package modification was **2026-12-01 10:57:36 UTC**. The bulk resource metadata was modified at **04:55:31 UTC** and the API metadata at **05:57:36 UTC** on December 1. WPRDC lists daily underlying changes and monthly publication. The examined export says **November 30, 2026** in `ASOFDATE`, with `TAXYEAR=2026` on all rows. One verified release, plus dated archive resources, does not establish the timing or punctuality of every monthly release.

| Resource | Verified ID | Role |
| --- | --- | --- |
| [Current complete CSV](https://data.wprdc.org/dataset/property-assessments/resource/9a1c60bd-f9f7-4aba-aeb7-af8c3aaa44e5) | `9a1c60bd-f9f7-4aba-aeb7-af8c3aaa44e5` | 435,386,690 bytes, uncompressed CSV, 584,996 rows and 86 columns. Served as `text/csv` with ETag and Last-Modified. |
| [Current DataStore API](https://data.wprdc.org/dataset/property-assessments/resource/65855e14-549e-4992-b5be-d629afc676fa) | `65855e14-549e-4992-b5be-d629afc676fa` | JSON via CKAN, 584,996 returned total, 86 assessment fields plus CKAN `_id`. Suitable for filtered parcel lookups. |
| [Official field dictionary](https://data.wprdc.org/dataset/property-assessments/resource/c665470c-ee72-4f0d-b772-4f09c2145f2a) | `c665470c-ee72-4f0d-b772-4f09c2145f2a` | 86 source field entries, CSV. The served file required Windows-1252 decoding. |
| [County user guide PDF](https://data.wprdc.org/dataset/property-assessments/resource/cc4bafd2-25b6-41d7-83aa-d16bc211b020) | `cc4bafd2-25b6-41d7-83aa-d16bc211b020` | County collection, parcel conventions, assessed values, appeals, and operational limits. |
| [2016 archive](https://data.wprdc.org/dataset/property-assessments/resource/43bf0e48-aadd-4c39-a2c1-b1f247656c0b) | `43bf0e48-aadd-4c39-a2c1-b1f247656c0b` | ZIP of published 2016 uploads. |
| [2017 archive](https://data.wprdc.org/dataset/property-assessments/resource/ca74478b-1fd0-4050-848e-32d3767af61e) and [September CSV](https://data.wprdc.org/dataset/property-assessments/resource/2514a4e4-5842-4dca-aff6-099bcd68482c) | `ca74478b-1fd0-4050-848e-32d3767af61e`, `2514a4e4-5842-4dca-aff6-099bcd68482c` | Archived ZIP and standalone CSV. |
| [2019 archive](https://data.wprdc.org/dataset/property-assessments/resource/abb205ca-6ec1-4bf1-b7d9-f9fb23478161) | `abb205ca-6ec1-4bf1-b7d9-f9fb23478161` | 273,308,418-byte ZIP, described as August through November. |
| [2020 archive](https://data.wprdc.org/dataset/property-assessments/resource/42c37141-aaff-46ef-9c76-faf4ef7b041a) | `42c37141-aaff-46ef-9c76-faf4ef7b041a` | 412,200,118-byte ZIP, selected exports. Inner dates require inspection. |

The package also links [Parcels N’at](https://parcelsnat.org), the county real estate search, and a deprecated API resource. No 2021–2026 retrospective annual assessment sequence was verified in this package. The separate [transaction dataset](https://data.wprdc.org/dataset/real-estate-sales) advertises transaction coverage since 2013 and a separately published 2012 resource. Transactions are distinct from assessment-characteristic vintages.

## Bulk and API

Use [datastore_search](https://data.wprdc.org/api/3/action/datastore_search?resource_id=65855e14-549e-4992-b5be-d629afc676fa&limit=0&include_total=true) for counts, field metadata, and filtered lookups. CKAN supports `limit`, `offset`, and JSON filters. A request for 32,001 rows at the final offset reported a cap of 32,000. No numeric request-rate limit was verified. [CKAN DataStore reference](https://docs.ckan.org/en/latest/maintaining/datastore.html)

The catalog describes identifier and date formatting differences between bulk and API. The CSV has a ZIP field named `PROPERTYZIP` and supplies raw text. Readers can erase leading zeros by inferring numbers. The observed API declared `PARID`, `PROPERTYZIP`, `MUNICODE`, `RECORDDATE`, and `SALEDATE` as text and `ASOFDATE` as a date. Both data surfaces had the same assessment column names and row count on retrieval. WPRDC’s ETL metadata reports bulk replacement and API upserts by `PARID`. Count equality supplies a cross-check, while row equivalence and deletion behavior require separate validation. WPRDC advertises server-side spatial filtering for the bulk DataStore relation. The downloaded CSV has no coordinates, geometry, or census tract. Separate parcel boundaries or the [WPRDC Property API](https://tools.wprdc.org/property-api/) are geographic supplements.

| Use | Recommendation |
| --- | --- |
| Initial ingestion | Download the complete CSV once and save the SHA-256, headers, and source observation. |
| Refresh | Check the catalog weekly around the monthly release. Send conditional HTTP requests and persist only a changed hash. Run the profile and review before publishing. |
| Individual lookup | Filter the API by the full text `PARID`, or use the retained local snapshot. |
| History | Inspect specific archive members and their tax year and as-of dates. Record coverage gaps. |
| Model training | Align dated assessment observations with validated market transactions. Preserve data vintages and never substitute the latest parcel features for older observations. |

## Reuse and limitations

The catalog applies [CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/). It permits commercial reuse without a copyright attribution condition. Preserve attribution for provenance using “Allegheny County Office of Property Assessments, distributed by WPRDC,” the resource URL, as-of date, and hash. Third-party rights and privacy rules can apply independently of the dedication.

Dwelling detail is oriented toward residential parcels. Assessment changes pass through posting and appeals. Zero house numbers can reflect vacant or changed structures, $0 property or sale values need semantic review, and delay in recording deeds affects recent transaction availability. The county guide describes earlier transactions with placeholder dates and limited commercial structural coverage. [County user guide](https://data.wprdc.org/dataset/property-assessments/resource/cc4bafd2-25b6-41d7-83aa-d16bc211b020)
