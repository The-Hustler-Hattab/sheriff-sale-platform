# Assessment data quality

The November 30, 2026 export contains 584,996 valid parsed rows and 86 columns. All metrics use full data. The DuckDB reader rejected zero rows. Counts cover parcel rows, so the residential count includes vacant residential land. Residential uses the official `CLASS=R` code, and commercial uses `CLASS=C`. The vacant group uses observed `USECODE` and description pairs for 100, 110, 300 and 400. Vacancy is a use category that can overlap class.

| Scope | Rows | Bedrooms complete | Full baths complete | Half baths complete | Finished sqft complete |
| --- | ---: | ---: | ---: | ---: | ---: |
| County | 584,996 | 76.81% | 76.80% | 76.00% | 76.82% |
| Residential | 523,753 | 85.53% | 85.51% | 84.63% | 85.53% |
| Residential without those vacant-use codes | 458,078 | 97.78% | 97.77% | 96.76% | 97.79% |
| Commercial | 35,869 | 1.66% | 1.66% | 1.55% | 1.66% |
| Vacant use | 73,545 | 0.04% | 0.04% | 0.04% | 0.04% |

Completeness uses nonblank rows divided by scoped rows and does not validate a field’s semantics. There were 104 blank county street fields. The county had 85,300 zero house numbers and 8,191 blank last sale prices. The marked vacancy group has a small number of filled building fields warranting context review, such as delayed reporting or changed use. Residential rows lack the year-built field at the same rate as finished area. The raw source CSV uses UTF-8, commas, a single header, double quotes and doubled embedded quotes. Empty fields and whitespace-only values count as missing in the analytical report. Dollar values and dwelling attributes are checked as decimal text. Actual dates include `MM-DD-YYYY` and the run field uses `DD-MON-YY`.

There were zero missing PARIDs, duplicate PARIDs, exact duplicate rows, and malformed parcel IDs under the observed full 16-character shape. There were no negative values in the profiled numeric fields, invalid nonblank date strings under the verified formats, construction years outside the 1600–2026 review range, unknown general class codes, or mismatches in `COUNTYLAND + COUNTYBUILDING = COUNTYTOTAL` where all terms parsed. These checks do not validate claimed values or exact parcel identity. Old conventional dates, zero dollar amounts, and other plausible placeholders can pass type checks.

The match preview associated 3,356 distinct county rows with historical sheriff properties. None of those rows had missing street name, county municipality or ZIP. In 9,402 matched property/identifier pairs, 28 supplied ZIP prefixes disagreed. Municipality and street changed-`text` counts were 2,072 and 6,392. Normalization for these conflict comparisons is deliberately light, so punctuation, aliases, and joining separate house-number fields cause many differences. Cross-check source pages and actual property changes before adopting these as errors.

The complete versioned report contains exact column missingness, distinct counts, examples, and distribution bins. Density, condition, occupancy, commercial building size and apparent duplicates should follow their specific source definitions. No source rows were removed from the archived export.
