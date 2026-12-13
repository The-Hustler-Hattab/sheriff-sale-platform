# Allegheny County parcel identifiers

The county guide defines a 16-character alphanumeric parcel ID derived in many cases from the map, lot and block system. County forms display an example as `0002-E-00251-0000-00`. WPRDC’s block areas explain that the first four digits identify the map index and the next letter identifies the block. The observed compact export uses 4 + 1 + 5 + 4 + 2 components and preserves zeros. The county uses this identifier to join assessment data and parcel GIS. [Assessment user guide](https://data.wprdc.org/dataset/property-assessments/resource/cc4bafd2-25b6-41d7-83aa-d16bc211b020) · [County appeal instructions](https://www.alleghenycounty.us/files/assets/county/v/3/government/property-assessments-and-real-estate/documents/2026-howto_onlineweb.pdf#page=7) · [County block areas](https://data.wprdc.org/dataset/allegheny-county-block-areas)

The December 12, 2026 analysis covered 584,996 distinct county PARIDs. Every row had a 16-character uppercase ID. In the most frequent shape, digits occupy every position except the block letter (577,063 rows). Another 7,933 use additional letters in different positions. The most frequent alternate shape places a letter in the last position of the four-character suffix segment (5,797 rows). Another 1,205 have a letter in the first position of that segment. One example has an alphanumeric lot, `0494B0003A000000`. Ten-character stems do not uniquely identify all parcels. There were 29,407 rows with a nonzero last six characters.

The directory of historical aliases is incomplete. `ALT_ID` has 26,073 populated rows and 25,974 distinct values in the examined export. The dictionary describes it as the pre-2007 ID in municipalities converted to the standard. It does not identify all past parcel renumberings. A unit display field is separate, and suffixes that resemble unit codes need a parcel-level check. The source does not justify a general rule for converting a printed condo unit into suffix characters.

| Printed sheriff ID | Full county candidate observed in this export |
| --- | --- |
| `230-K-12` | `0230K00012000000` |
| `465-R-86` | `0465R00086000000` |
| `173-G-275` | `0173G00275000000` |

The report `parcel_patterns.json` lists every observed raw shape and count in both datasets. A symbol `9` represents a digit and `A` an ASCII letter. In the 9,781 historical sheriff occurrences, the leading shapes were `999-A-999` (4,437), `999-A-99` (2,174), `99-A-999` (1,170), and `9999-A-999` (544). Examples of the 99 distinct unsupported IDs include `124-G-106-1` and `282-B-342-E201`. Raw layout can include inconsistent spacing or a supplement. Keep the string, source document and page for review.

## Comparison rules

1. Compare the original strings first. Keep all property array elements and preserve source order in PostgreSQL.
2. For an already complete compact or dashed ID, trim surrounding whitespace and fold case for the search representation. Keep every alphanumeric segment and leading zero.
3. For three-part shorthand only, left-pad the sheet to four and lot to five digits. Look up **all** county rows in that stem. Only propose a unique normalized match when the single county row has the zero suffix. Any competing variant makes the shorthand ambiguous.
4. Use a unique exact alternate ID only when it does not disagree with an eligible canonical result. Keep historical aliases distinct from current PARIDs.
5. Leave unsupported forms and ambiguous candidates unresolved. Keep addresses as corroborating evidence and send candidate conflicts for review.

The single-letter block rule describes this export and the documented map format. Cases outside the verified full-format or shorthand rules require source evidence. Exact string comparison remains case-sensitive. A normalized candidate is not proof that the historical sheriff record and the current county parcel describe the same extent.
