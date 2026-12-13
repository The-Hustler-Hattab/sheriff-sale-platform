# Extended parcel identifiers and matching quality

## Results on December 13, 2026

Both comparisons used the same 25 sheriff snapshots, the same America/New_York comparison date and the November 30 county publication. Its SHA-256 was `fbfca59d40e612f626fcec52f7f292a7d271efccf3a2bf562b1b67b04d18b457`. The configured PostgreSQL database was queried read-only. All 67 private CSV rows reconciled to live unresolved upcoming occurrences by occurrence ID and printed parcel ID. For each of its 13 proposed lookups, independently parsing the live printed ID produced the diagnostic PARID. The application reads neither diagnostic file.

| Scope | Occurrences | Persisted approvals | Proposed approvals | Added | Removed | Net | Open |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Historical | 9,781 | 8,294 | 8,294 | 0 | 0 | 0 | 1,487 |
| Published | 9,392 | 7,953 | 7,953 | 0 | 0 | 0 | 1,439 |
| Upcoming | 400 | 333 | 333 | 0 | 0 | 0 | 67 |

The upcoming open occurrences belong to 57 sale records. Of 333 persisted upcoming approvals, 308 are in the residential feature denominator and 302 have bedrooms, both bath counts, finished living area and year built. The other 25 properties have other uses. Vacant and auxiliary lots are outside that residential completeness measure. The report retains available features and missing values on their own parcel.

### What the audit log establishes

The original v1.1 run recorded 9,781 events. The v1.2 application recorded another 9,781. Among upcoming occurrences, 263 retained an approval, 70 moved from review to matched and seven moved from matched to review. This independently reconciles 270 initial approvals to 333. Across history, 1,523 gained and 153 lost approval. All recorded events in this comparison were automated or ambiguity decisions by the pipeline. There were no recorded manual overrides.

The December 12 v1.2 application at 10:52 p.m. Eastern and the December 13 repeat at 1:45 p.m. Eastern have separate local job reports. The repeat found the same decisions, rule version, source and evidence and reported zero new events. A read-only status check after the Phase 2.6 comparison still counted **19,562** events. A first explicit v1.3 reevaluation would record new rule/evidence for 9,781 occurrences despite the identical approval counts.

## Extended lookup and limits

The `extended-parid-v1` parser accepts an explicitly hyphenated numeric sheet, single ASCII block letter, numeric lot, fourth alphanumeric segment and optional fifth alphanumeric segment. Component widths are at most 4, 1, 5, 4 and 2, respectively. It preserves the printed segments, uppercases for comparison and left-pads within those widths. An absent fifth segment contributes 00. Examples include `249-B-230-D27 → 0249B002300D2700` and `297-C-187-0-1 → 0297C00187000001`. The three-part lookup still uses its original uniqueness and zero-suffix checks. Malformed or oversized segments remain unresolved.

Among 281 historical occurrences outside the old supported forms, 264 satisfied the extended grammar. Of those, 259 had an exact full member, five had no exact member, and 17 of the original 281 fell outside the grammar. The spellings `216-P-104-D` and `216-P-104-000D` yield the same county key across three occurrences. The comparison records both spellings and holds all three. Each occurrence retains its original ordinal.

The 259 exact members include 103 corroborated candidates for manual verification, 139 requiring unit verification, five requiring co-located parcel verification, nine with conflicting location or use, and three collisions. These are occurrence counts. The full membership query checks the selected county publication. A reused assessment version can originate in an earlier source. Membership in the current observation set determines availability.

| Upcoming extended evidence | Count | What to check |
| --- | ---: | --- |
| Corroborated candidate | 5 | Montier Street, New London Lane, Collins Road, Lindenwood Drive and Maple Drive each have a full member with compatible recorded location. Verify the printed ID against independent parcel-specific evidence. |
| Unit verification needed | 7 | An address, matching suffix or house number alone does not establish unit identity. Six candidates lack a county unit value. College Park Drive has a county unit and a shared situs, while the sheriff street ends in an unlabeled 2. |
| Co-located vacant parcel | 1 | The Church Street Extension candidate has the expected full suffix and vacant use, but shares its situs. Verify the specific parcel. |

All 13 upcoming extended IDs had an exact county member. A second read-only query confirmed that every candidate belonged to the same publication as its persisted decision. Twelve candidates had both bedroom and living-area values on their own parcel. The thirteenth was the vacant Church Street Extension lot; neither field was populated. The evaluator exposes the full proposed ID, other stem members, competing alternate IDs, unit, class, use and location differences. No extended candidate receives automatic approval from this hypothesis. The supporting SQL was a reference for the lookup. The application recomputes keys from raw strings and resolves the configured schema.

## Shared sites, vacancy and source discrepancies

Twelve upcoming occurrences have shared situs as their sole blocking flag. Sharing a location does not make the parcel IDs interchangeable. At 524 Lincoln Hall Road the IDs distinguish a house and a residential auxiliary building. At 4709 Walnut Street the county lists one office and two vacant commercial parcels. At 439 Parkwood Road it lists a house and a vacant parcel. The comparison panel displays each county PARID with its own class, use and unit. Sheriff bid amounts stay at their existing sale grain.

Nineteen upcoming address disagreements carry a vacancy annotation. Eighteen county candidates report vacant land. The remaining candidate reports single family. The sheriff's page 29 prints unnumbered TERRACE ST – VACANT LAND for 255-G-32, while that county candidate is 220 LIBERTY ST. A missing number and a printed zero are separate observations. Neither can positively identify a parcel.

The following original PDF pages were visually checked. Dates identify the auction document, and page numbers include the cover. The local occurrence report supplies the document hash and linked page for each row.

| Printed parcel and case | Source observations | Disposition |
| --- | --- | --- |
| 185-K-268 | January 6, 2025 results p. 32, MG-15-000099, reads “Entrace.” January 4, 2027 listing p. 2, GD-17-013196, reads “ENTRANCE.” | Keep the separate cases and the recurring spelling discrepancy. |
| 563-D-263, MG-18-000573 | March 2, 2026 results p. 84 names Pittsburgh as municipality. January 4, 2027 listing p. 20 names Pleasant Hills. Both postal lines say Pittsburgh. | Compare the legal municipality independently of postal city. |
| 449-E-79, MG-23-000685 | August 3, 2026 results p. 43 prints Althea Drive. January 4, 2027 listing p. 76 prints ALTHEA RD. | Preserve the different street types and dated evidence. |
| 87-K-93, MG-26-000503 | January listing p. 80 visibly prints **5806** MORROWFIELD AVE. The stored extraction reads **806**. The county gives **5806**. | Material extraction discrepancy near the column boundary. Keep the existing occurrence on hold pending a source-level correction and reprocessing. |
| 960-F-207, MG-25-000701 | January listing p. 77 visibly prints **987** FREEPORT RD. The county gives **995**. | Material disagreement between printed and county house numbers. |
| 464-K-51, MG-26-000042 | January listing p. 72 visibly prints “Mckeesport, PA 1513” and gives McKees Rocks in the municipality column. | Preserve the malformed printed ZIP and the extracted postal line. No ZIP repair or parser change was made. |

## Preview, review and rollout

```powershell
uv run sheriff-pipeline assessments compare-rules
uv run sheriff-pipeline assessments match --reevaluate --dry-run
uv run sheriff-pipeline assessments match-status
```

The first two commands use the same evaluator in repeatable-read, read-only transactions. Each writes a versioned local report under the configured data directory. Open the summary JSON for scoped totals and recorded transitions. The occurrence CSV and JSON retain raw strings, candidate and approved IDs, decision differences, hashes, original sheriff pages, reasons and comparison dates.

In **Parcel matching analysis**, select **Explore read-only comparison evidence**. Choose a snapshot population and investigation group. Select an occurrence, then a source page to compare historical observations of that printed identifier. Group counts overlap. The displayed county publication and comparison date identify the report being viewed. **Inspect persisted parcel decisions** opens the existing manual workflow, where the current source and latest decision are rechecked before a single confirmed, attributed write.

Begin with the five corroborated candidates. Independent evidence linking the explicit parcel and, where relevant, the unit is still required for manual verification. Document that evidence and the reviewer. Retain the other holds pending parcel-specific evidence or corrected source data. Generate a new preview after a county publication or sheriff reprocessing. An operator may explicitly record v1.3 evidence with `uv run sheriff-pipeline assessments match --reevaluate` after reviewing its projected audit volume. This phase requires no migration.

## Verification

All 92 tests passed using disposable PostgreSQL and archived official PDFs. Ruff formatting and lint passed. Strict mypy checked 64 application, dashboard and test files. Regression coverage includes malformed and colliding suffixes, competing alternate IDs, shared addresses with distinct uses, publication changes, manual review, immutable audit events and repeat runs. The running localhost dashboard displayed 13 extended, 12 shared-only, 19 vacancy/address and three recurring upcoming occurrences. Selecting the earlier Entrace case changed both the displayed sheriff address and the linked PDF page. The comparison and reevaluation dry run produced byte-identical occurrence CSV and JSON evidence.
