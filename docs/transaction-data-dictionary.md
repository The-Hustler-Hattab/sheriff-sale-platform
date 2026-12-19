# Transaction data dictionary

The private raw table preserves the county column order and text representation. All 26 fields have missingness, distinct counts and text-length ranges in `fields.csv`. Source values and any original whitespace remain recoverable from the immutable downloaded bytes. [Official field definitions](https://data.wprdc.org/dataset/real-estate-sales/resource/5bbe6c55-bce6-4edb-9d04-68edeb6bf7b1)

| Fields | Interpretation in this analysis |
|---|---|
| _id | DataStore row identifier within a release. Used for ordered fallback downloads. |
| PARID | Full county parcel identity. Preserve leading zeros and unit suffixes. |
| FULL_ADDRESS, PROPERTYHOUSENUM, PROPERTYFRACTION, PROPERTYADDRESSDIR, PROPERTYADDRESSSTREET, PROPERTYADDRESSSUF, PROPERTYADDRESSUNITDESC, PROPERTYUNITNO, PROPERTYCITY, PROPERTYSTATE, PROPERTYZIP | Situs and mailing locality components. Local source evidence only. Addresses do not establish parcel identity. |
| SCHOOLCODE, SCHOOLDESC, MUNICODE, MUNIDESC | County geographic labels. Trend tables group by trimmed municipality. |
| SALEDATE, RECORDDATE | Deed sale day and recording day. The export uses year-month-day, including 2022-06-21 and 2022-07-06 on the same record. Parse calendar dates separately. |
| PRICE | Nominal reported consideration in dollars. Stored as decimal in analytics. May cover every parcel on a deed. |
| DEEDBOOK, DEEDPAGE | Text reference components. Some books are alphanumeric. Blank components and numeric zero placeholders require review. |
| SALECODE, SALEDESC | County market-validity classification at the release date. A later review may revise either. |
| INSTRTYP, INSTRTYPDESC | Recorded instrument. Sheriff's deeds, treasurer's deeds, court orders and corrective instruments supply additional exclusions. |

The local events table records the decision, primary reason, overlapping reasons and number of rows and parcels sharing the reference. The linked table adds canonical activity, first listing cutoff, earliest scheduled auction, area evidence, observation age and availability indicators. Dollar-per-square-foot summaries require positive residential area supported as of sale. Blank aggregate cells indicate unavailable evidence. Refer to `sources.csv` for observation, source modification, publication and retrieval timestamps.

