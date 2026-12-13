# Assessment parcel match preview

Read-only exploratory comparison on December 12, 2026 against the latest archived assessment export. Historical includes every stored snapshot. Published uses `current_sale_records` and includes past auctions. Upcoming uses published `LISTINGS` with `sale_status = ACTIVE` on or after the Allegheny County date of comparison.

| Measure | All stored snapshots | Published | Upcoming active |
| --- | ---: | ---: | ---: |
| Sheriff property rows | 9,787 | 9,398 | 400 |
| Parcel occurrences | 9,781 | 9,392 | 400 |
| Distinct raw IDs | 3,490 | 3,490 | 400 |
| Unique exact matches | 0 | 0 | 0 |
| Unique normalized candidates | 3,359 | 3,359 | 379 |
| Normalized identifier coverage | 96.25% | 96.25% | 94.75% |
| Unique alternate matches | 0 | 0 | 0 |
| Ambiguous distinct IDs | 24 | 24 | 5 |
| Distinct IDs without candidate, including unsupported | 107 | 107 | 16 |
| Fully matched properties | 9,402 | 9,032 | 379 |
| Partially matched properties | 0 | 0 | 0 |
| Ambiguous properties | 70 | 66 | 5 |
| Unmatched properties, excluding ambiguous and missing | 307 | 292 | 16 |
| Properties with missing IDs | 8 | 8 | 0 |
| Multiparcel properties | 2 | 2 | 0 |
| Address-only single candidates, unapproved | 78 | 75 | 6 |

Normalized matches are the full incremental gain over exact and alternate matching in these data. The historical scope has 99 unsupported distinct identifiers; eight additional supported shorthand IDs yielded no eligible unique assessment row. None of the two historical multiparcel property rows had a successful parcel match. Coverage at property level is 96.07% fully matched across historical rows, 96.11% across published rows, and 94.75% upcoming. Historical rows can represent repeated appearances of one sale or parcel.

## Evidence and review rules

The local report exports raw and proposed IDs, full match reason, candidate conflicts, normalization collisions and rows without matched IDs. The 24 historical collisions were shorthand stems with multiple county rows. Address candidates require a matching normalized street line including house number, plus a matching municipality or ZIP. The algorithm applies no fuzzy selection and promotes no match from address-only evidence. Strings remain available for side-by-side human review.

For future matching, record reference provenance and the exact strategy. Permit uniquely evidenced full IDs first. Restrict shorthand to one zero-suffix row under the whole stem, preserve alternate ID conflicts, and review differences using the official PDF, dates, municipal code, and parcel boundaries. Audit the 28 ZIP conflicts and stratify a hand-reviewed sample across normalized, ambiguous, unsupported and multiparcel rows. Store proposed decisions separately from later approvals. The current CSV provides no evidence about renumbering between the historic sale date and November 2026.
