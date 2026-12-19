# Historical transaction sources

Verified December 13, 2026, Eastern time. Allegheny County publishes the Real Estate Division's recorded transfers through WPRDC under Creative Commons CCZero. Credit the county and WPRDC and cite the archived resource and hash. Late recording, reviews of market validity and corrections can change earlier years. The county also cautions that its sale history can be incomplete. [Sales catalog](https://data.wprdc.org/dataset/real-estate-sales) · [Combined CSV and field definitions](https://data.wprdc.org/dataset/real-estate-sales/resource/5bbe6c55-bce6-4edb-9d04-68edeb6bf7b1)

The catalog text describes 2013 onward and monthly updates. Machine-readable metadata specifies 2012 onward, daily changes and daily publication. December 13 metadata gives 07:01:42 UTC for the combined resource's modification. The latest observed sale was December 8. Treat the most recent month and year as partial. The combined dump has 26 columns and 510,313 logical records. DataStore independently returned 510,313. The catalog ETL observation of 510,441 exceeds the live count by 128. The ETL figure is unsuitable as a release control total. [Package metadata](https://data.wprdc.org/api/3/action/package_show?id=real-estate-sales)

| Release | Resource ID | Bytes | SHA-256 |
|---|---|---:|---|
| Combined | 5bbe6c55-bce6-4edb-9d04-68edeb6bf7b1 | 110,230,050 | fd54fad552fb582e19b4c13f16d35877acea67193d56062064861a2d1340fbd9 |
| 2012 | 910b5e61-dee4-4a59-bee5-ad3660a8ab89 | 7,147,814 | f6be324887f8183971c4fb6ebe97030d6148dba20a96748d69991247d08595d4 |
| 2025 | 57b84145-f9eb-493b-a78f-9bc803413d99 | 6,771,875 | 615ffb09ab9df9308e42ad08a3fc7efb4d0d884d9e91011b4fa226a72be747be |

The catalog lists annual files for 2012 through 2026. Every transfer in each tested annual release has a corresponding combined row after numeric price normalization on full PARID, both dates, deed reference, price, validation pair and instrument. Full source-text equality across business fields matched 226 of 33,651 in 2012 and 109 of 31,564 in 2025. An integer price in the annual file can have a decimal suffix in the combined file. No conflicting code pairs were observed on matching parcel, sale date and book/page in either comparison. Use the combined version for all reported totals. Retain both vintages when a future comparison finds revisions.

The assessment catalog supplies selected 2016, 2017, 2019 and 2020 vintages. The standalone SEP-2017 file contains an October 1, 2017 observation, and its resource modification is October 2 UTC. The date inside the file determines observation time. The production comparison used a November 30, 2026 source, modified December 1 UTC, retrieved December 12 Eastern. Its database publication timestamp was empty. Modification and retrieval provide separate evidence about availability. [Assessment archive inventory](assessment-data-sources.md) · [2017 CSV resource](https://data.wprdc.org/dataset/property-assessments/resource/2514a4e4-5842-4dca-aff6-099bcd68482c)

