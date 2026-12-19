# D610 sample expansion: evidence audit v1

This is a separate, versioned evidence investigation. It does not alter the frozen 59-property dataset, its regression, the v2 market classification, production data, or schema. No new regression or hypothesis test was performed. The same latest-eligible-sale-first and five-year historical residential-area rules are used throughout. Review of this evidence is required before adopting any expanded study population.

## Results and cohort boundaries

| Cohort | Eligible events before cutoff | Selected parcels | Prior residential area | Five-year-ready | Cutoff and interpretation |
|---|---:|---:|---:|---:|---|
| A. Existing strict sample | 85 | 77 | 61 | **59** | Earliest documented listing publication; reproduced |
| B. Additional recovered historical listing evidence | Not yet safely measurable | Not yet safely measurable | Not yet safely measurable | **0 newly admitted** | Six PDFs recovered; capture dates are upper bounds on availability, not proven first-listing dates |
| C. Additional assessment evidence | No newly verified vintages | — | — | **0 newly admitted** | Existing 2016–2020 historical snapshots remain in use |
| D. Official-results-supported, auction-date proxy | 283 | 256 | 198 | **194** | Strictly before earliest recorded results-auction date; no documented first-listing date |
| E. Combined, documented-listing standard | 85 | 77 | 61 | **59** | No new events satisfy the required documented listing cutoff |
| E, alternative including D | 368 | 333 | 259 | **253** | 59 documented plus 194 disjoint proxy observations; not the strict pre-listing cohort |
| F. Later-only assessment proxy | — | 13 documented + 50 results-proxy | 0 prior usable | **0 strict** | Later observations are not historical area evidence |

For A, 16 selected properties lack usable prior residential area and two have usable prior area older than five years. For D, 50 have only later-area evidence, eight have neither usable prior nor later area, and four have qualifying prior area older than five years. Zero latest-date ties were found in D. The 194 have a prior residential classification and positive area within five calendar years; no missing price index removes a nominal observation. The datasets retain one selected event per parcel and exclude ambiguous ties.

The official results demonstrate that the sheriff's office recorded a property in an auction results document, which is relevant evidence of sheriff-sale exposure. They do **not** establish the date on which it first appeared in a listing. A market sale before the auction might have occurred after the property was already listed. Consequently the 194 are clearly labeled **auction-date-proxy candidates**, not verified pre-listing sales or additions to the primary research dataset. This distinction remains even where an archived pre-auction listing PDF is found. Results may include postponed or stayed properties; exposure is not proof that the auction completed or that the preceding market transaction was a sheriff transfer.

## Listing recovery

The 27 local sheriff PDFs and existing approved historical snapshot were reviewed. The official sheriff site and WordPress media inventory had previously exposed the October 2026 listing used in the frozen sample. An Internet Archive CDX search returned 21 monthly page captures; 19 pages were retrieved. Their listing links include March/April/September/December 2025 and other months. A page capture establishes that a link was present, not that the linked PDF was captured or that its original publication date is known.

The CDX index confirmed PDF captures for seven links. Six original or revised listing PDF files were actually retrieved and parsed: auction months **August and October 2024, September 2025, June, September and October 2026**. The December 2024 indexed PDF returned 404 on retrieval. The March, April and December 2025 links were found in captured pages, but no successful PDF capture was located; direct current URLs returned 404 or timed out. Two page captures could not be fetched. This is the available search result, not proof that no other official archive exists.

The six recovered PDFs contained **2,200 printed parcel occurrences**. The existing case-plus-parcel normalization and previously approved links resolved **1,613 occurrences**, spanning **1,191 distinct approved parcels**; **587 occurrences** remained unresolved and zero had competing approved matches. Sixty-nine selected results-proxy parcels overlap these captured listings, including **58** of the 194 five-year-ready proxy candidates. These are overlap counts, not 58 new strict observations: their true first publication dates and sale-before-first-listing status remain unverified. Revisions and repeated appearances are not additive.

Four [WPRDC sheriff archives](https://data.wprdc.org/dataset/sheriff-sales) were downloaded and hashed: archive bid list **10,631 rows** (auction dates 2015–2022), results **13,452 rows** (2010–2022), postponement list **6,831 rows** and postponement results **7,426 rows** (record dates 2006–2022). The official [data dictionary](https://data.wprdc.org/dataset/1876f595-d8a2-4eb2-a64c-ebedf2afa4df/resource/f4e02a7c-e025-49f5-8839-2c1978446a93/download/sheriff-sales-data-dictionary.pdf) distinguishes master bid and postponement lists. The archived CSVs do not supply a dependable full parcel identifier or independently verified historical publication timestamp for every row. Case/address-only joins require corroboration and were not automatically approved.

## Assessments and parcel review

The refreshed official assessment catalog still exposes selected **2016, 2017, 2019 and 2020** files, already acquired and projected in Phase 3.1B. No additional verified pre-October-2016 or 2022–2024 dated snapshots were identified in that catalog. The existing source manifest retains 20 members, 19 unique hashes, observation dates from 2016-10-03 to 2020-12-01, source URLs and acquisition metadata. Member publication dates remain unknown where unsupported. No snapshot is backdated and no later observation is used as a strict historical feature.

A separate repeatable-read PostgreSQL snapshot, explicitly `transaction_read_only=on`, exported **1,487 active unmatched/review occurrences**: **1,389 REVIEW_REQUIRED**, **70 AMBIGUOUS**, and **28 UNMATCHED**. Using the repository's reversible parcel normalization against active full identities, **1,367 review-required occurrences** have one candidate identity, representing **533 distinct candidate parcels**. Seventy ambiguous occurrences have multiple identities, and 50 occurrences have no candidate. A single normalization candidate is not an approval: parcel suffixes, addresses, case identity and source membership require corroboration.

The 533 candidate parcels include **33 v2-eligible events on 31 parcels**; **31 events on 29 parcels** occur before the associated result-auction date. These are *potential review leads*, not new qualifying sample observations: the sheriff links remain unapproved, documented first-listing dates are absent, and five-year area availability has not been established for all candidates. No production match was altered.

## Market-review exclusions

Frozen v2 events were scanned at canonical-event grain against already approved sheriff properties. **1,296 REVIEW events on 995 properties** occur before an associated earliest result-auction date; **1,174 events on 911 properties** carry an undocumented-code-or-instrument flag. These are broad, overlapping review leads, not estimable additions: other flags include identity, bundle prices, contradictory or unsupported codes, and a result-auction proxy does not prove a first-listing cutoff. For example, the flagged set includes 39 FD and 143 QC instrument occurrences, but known instruments can also occur alongside undocumented validation codes. It would be incorrect to promote the entire set or treat those counts as mutually exclusive.

The Pennsylvania Department of Community and Economic Development [assessment guide](https://www.paassessors.org/getmedia/0da5b22b-00f8-4b01-ae68-a1632002b988/Self_Evaluation_Guide_for_County_Officials_6-13-2018.pdf) documents STEB numeric validation/rejection codes. It does not establish equivalence with Allegheny's original transaction code/instrument fields. The county [sales dataset](https://data.wprdc.org/dataset/real-estate-sales) warns that multi-parcel consideration is not an individual parcel price and refers to its own validation dictionary; that full dictionary and independent instrument definitions remain unavailable. **Zero REVIEW events were promoted.**

## Geography, time and opportunities

`coverage.json` gives selected and five-year-ready counts for each cohort by sale year and municipality. The strict sample contains selected sales from 2012–2026; its 59 ready properties occur in 2017–2025. Results-proxy candidates span 2012–2026; the 194 ready properties occur in 2016–2025. Among results-proxy selections, Penn Hills has **19/22** ready, 19th Ward Pittsburgh **8/11**, Upper St. Clair **9/10**, Bethel Park **7/8**, and Monroeville **6/8**. Current municipality labels are descriptive and do not prove historic boundary membership.

The most useful next evidence is: (1) original publication timestamps or dated first-listing documents for the 194 proxy candidates, especially the 58 already present in captured listing PDFs; (2) dated assessments before October 2016 and near 2022–2024 sales; (3) manual corroboration of the 29 pre-auction candidate parcels; and (4) the county validation/instrument dictionary and deed-level evidence for a bounded review subset. None of these potential gains is guaranteed.

## Reproducibility and privacy

`data/reports/transactions/research-expansion/v4/` contains the documented cohort, results-auction-proxy candidate dataset, a clearly labeled combined candidate dataset, sample funnel, source manifest, evidence investigation, quality counts, coverage and summary. The combined dataset includes auction-date proxies and is **not** a verified pre-listing sample. Pseudonymous IDs and event year do not make data anonymous; keep files private. `source-manifest.json` records URLs, local source hashes, captured listing dates and acquisition status, assessment member observation dates, publication uncertainty and read-only snapshot provenance. Archive CSVs and extracted review identifiers are stored locally, outside Git.

The core cohort calculation replays offline, preserving existing evidence and the original regression artifacts:

```powershell
uv run sheriff-pipeline transactions research-expansion --baseline data/reports/transactions/price-adjustments/20261215T010622Z-31469eb3 --inventory data/derived/transactions/capstone-discovery/inventory-v2 --assessments data/derived/transactions/capstone-assessments-v2 --listings data/derived/transactions/capstone-listings --research-baseline data/reports/transactions/d610-research/phase36-41-42 --output data/reports/transactions/research-expansion/replay
```

The optional source-search, parcel-candidate and REVIEW-event investigations were run separately; their aggregate outputs and archived evidence are retained, but their exploratory scripts are not yet integrated into the replay command. Thus the current replay reproduces the core cohort comparison, not the full online discovery investigation. This is an explicit remaining implementation limitation.

The full repository suite passed **148 tests in 173.25 seconds**, using a separate disposable local PostgreSQL instance that was stopped afterward. Ruff and strict mypy passed; the focused expansion replay test passed after the final funnel addition. The final offline replay reproduced the summary and all six core output hashes exactly. The complete suite ran before the final funnel-only output change; the focused test and type/lint checks were rerun after it. Cached official PDFs were used as test fixtures. Test log: `.scratch/expansion-tests.log`.



