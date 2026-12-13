# Parcel rule comparison and review

## Run and inspect

Run `uv run sheriff-pipeline assessments compare-rules` against the configured schema. PostgreSQL supplies one repeatable-read, read-only snapshot for the county membership, sheriff properties, decisions and New York comparison date. The command prints the path of its versioned local report. Keep the entire directory together. The summary identifies the county publication and sheriff document hashes. The occurrence CSV and JSON link each decision to its original property, ordinal, printed identifier, PDF page, comparison components and county candidates. A single eligible identifier candidate can still fail the location checks. A machine proposal does not establish independently reviewed correctness.

Use `uv run sheriff-pipeline assessments match --reevaluate --dry-run` to preview the application counters. Once the operator accepts the comparison, `uv run sheriff-pipeline assessments match --reevaluate` applies decisions using the same evaluator. Re-run the comparison if a sheriff snapshot, county publication or review decision changes. After applying, use `assessments match-status` and `assessments enrichment-report` to inspect persisted results. All subcommands use the `uv run sheriff-pipeline` prefix. Phase 2.5 uses the existing schema at revision `0004_enrichment`.

## How the rule evaluates evidence

- Start from the original ID and ordinal. Full county IDs retain their suffix. Three-part shorthand requires one member across the entire county stem, a zero suffix and no competing alternate ID. Additional segments such as E201 remain available as diagnostic evidence. A postal address cannot independently nominate a parcel.
- Compare positive house numbers, both numeric range endpoints, street names, directional tokens and terminal street types. Preserve extensions, rear, unit and condominium text. An unknown terminal annotation, missing address or unverified spelling stays unresolved. FIRST/1ST and MT. VERNON/MOUNT VERNON remain separate because the available evidence does not establish an independent street alias.
- Peel recognized terminal wards and use labels from the end, one at a time. A printed ward needs a matching county municipality ward. The legal municipality and ZIP5 must agree. Postal city does not establish legal municipality. Mount Oliver/Mt. Oliver and Green Tree/Greentree are explicit municipal aliases. [Pennsylvania municipal roster](https://dced.pa.gov/local-government/municipal-statistics/municipalities/) · [Allegheny County municipal index](https://apps.alleghenycounty.us/website/munimap.asp) · [County treasurer municipality spellings](https://www.alleghenycountytreasurer.us/Other-Taxes/Hotel-Room-and-Short-Term-Rental-Tax/Short-Term-Rental-Ordinances)
- Check commercial or industrial labels against county class and use description. Vacant and auxiliary labels need corresponding county use evidence. Compare normalized situs plus ZIP across the entire county membership. Any shared location enters review. At 4709 Walnut the three PARIDs describe an office and two vacant commercial parcels. At 439 Parkwood one of the two parcels is vacant. At 524 Lincoln Hall one of the two parcels is a residential auxiliary building. Each parcel retains its own characteristics.
- Audit prior approvals and cross-snapshot contradictions in the location given for a repeated raw ID. Detached occurrences retain their append-only history. Each active occurrence is evaluated independently.

## Read-only comparison on December 12, 2026

The November 30 county publication had hash `fbfca59d40e612f626fcec52f7f292a7d271efccf3a2bf562b1b67b04d18b457`. The comparison covered 25 sheriff snapshots. Eight historical property rows lacked identifiers and two carried multiple IDs.

| Scope | Property rows | Sale records | Occurrences | Distinct raw IDs | Persisted approvals | Proposed approvals | Gains | Previously approved, flagged | Unchanged |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| All snapshots | 9,787 | 9,192 | 9,781 | 3,490 | 6,924 | 8,294 | 1,523 | 153 | 8,105 |
| Published | 9,398 | 8,819 | 9,392 | 3,490 | 6,644 | 7,953 | 1,460 | 151 | 7,781 |
| Upcoming active | 400 | 375 | 400 | 400 | 270 | 333 | 70 | 7 | 323 |

All-snapshot proposed approvals cover 2,911 distinct county parcels. The 153 flagged approvals comprise 119 shared locations and 34 recurring identifier conflicts. Among upcoming occurrences, four share a situs and three have recurring conflicts. The 67 proposed upcoming exceptions comprise 59 requiring review, five ambiguous and three unmatched. The comparison found zero persisted manual verifications. No estimate of the correctness of the 333 proposed links follows from these counts.

All 2,857 private CSV occurrences were located by occurrence ID. Their property IDs, raw strings and persisted statuses also agreed. Of the 2,336 address-only conflicts, the independent screen passed 1,617 and the evaluator proposed approval for 1,445 of those. In the upcoming population, 68 of the 77 screened occurrences pass. Eight share a location in the complete county publication and 318 First Street retains an unverified FIRST/1ST difference. Two other upcoming occurrences account for the remaining gains. The CSV has no runtime role in evaluation or review.

Of the 270 persisted upcoming approvals, 269 were residential, with 265 carrying all five core physical attributes. One had another use and lacked those five attributes. Among the 333 proposed approvals, 308 would be residential and 302 would have complete core attributes. The other 25 would have other uses and none would have all five residential attributes. The persisted coverage report also includes assessed value and transaction fields.

## Original source checks

| Original PDF page | Printed evidence and disposition |
| --- | --- |
| [January listing, page 9](https://sheriffalleghenycounty.com/wp-content/uploads/2026/12/January-Sale-List.pdf#page=9) | 75-B-273 has 3601 Mexico St and a 27th ward label. The unique zero-suffix county candidate corroborates both. |
| [January listing, pages 11 and 43](https://sheriffalleghenycounty.com/wp-content/uploads/2026/12/January-Sale-List.pdf#page=11) | The proposed Atwood association preserves 219–223. The two Duncan records retain house numbers 5302 and 5306 and have different PARIDs. |
| [January listing, page 72](https://sheriffalleghenycounty.com/wp-content/uploads/2026/12/January-Sale-List.pdf#page=72) | The printed postal line for 400 32nd Street ends in 1513. Extraction retained that malformed line in the address, and the municipality column says McKees Rocks. Keep the printed and extracted evidence for review. |
| [January listing, page 50](https://sheriffalleghenycounty.com/wp-content/uploads/2026/12/January-Sale-List.pdf#page=50) | The PDF itself repeats “Street” at 709 Latrobe and prints McKeesport in the postal line and McKees Rocks in the municipality column. |
| [January listing, page 59](https://sheriffalleghenycounty.com/wp-content/uploads/2026/12/January-Sale-List.pdf#page=59) | The third tract, 20-F-83, prints a literal 0 before 20TH WARD and labels the parcel vacant. The first tract, 20-F-80, prints the street with a regular ward separator. Keep the tract associations distinct. |
| [September results, page 83](https://sheriffalleghenycounty.com/wp-content/uploads/2026/09/Sept-2026-Sale-Results.pdf#page=83) | The original prints 278TH WARD for 1423 Woodland Avenue. County ward corroboration fails. |

The four anomalous property entries were visually inspected in the archived PDFs. The truncated postal line exposes a parsing limitation on malformed input. The repeated street word, literal zero and implausible ward are visible in the source. None justified changing the PDF parser or inventing county values.

## Human review and recovery

Open **Parcel matching analysis → Inspect persisted parcel decisions**. Learning Mode explains how to compare the original PDF, county candidate, rule transformations and decision history. Generate a local rule comparison first to display proposed evidence alongside the persisted record. For verification or correction, enter the full current county PARID and inspect its situs. For rejection or an unresolved hold, supply the reason. Confirm a single occurrence with the reviewer’s name. A confirmed change writes one event through the existing decision workflow.

The review form checks the county publication and latest audit event under row locks. A stale form or retired occurrence must be reloaded. A failure rolls back the transaction. An unresolved hold remains in the queue on subsequent automated runs. To recover from an incorrect decision, inspect its prior audit event and submit a new explained correction or rejection. Original sheriff arrays and audit records remain available. Keep the private export in Downloads and generated evidence under the ignored data directory.

## Verification

Ruff formatting and lint passed, and strict mypy checked 62 files across the application, dashboard and tests. All 71 tests passed with disposable PostgreSQL and the archived official PDFs. The running localhost Streamlit app exposed the review controls on an isolated fixture. A separate Streamlit regression exercised the comparison expander, the confirmation guard and a single audited decision.

Against the configured database, `compare-rules` and `match --reevaluate --dry-run` returned identical scope counters for the same publication. The preview projects 9,781 audit events on first application because each occurrence receives a new rule version and evidence, including occurrences whose disposition stays the same. A subsequent read-only status check still found 6,924 matched decisions and 9,781 existing audit events. The disposable tests verified that repeating identical evaluations and manual submissions adds no redundant history.

