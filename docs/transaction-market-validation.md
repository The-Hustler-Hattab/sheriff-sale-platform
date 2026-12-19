# Phase 3.4 market validation

Run `uv run sheriff-pipeline transactions market-preview`. This reads the configured
PostgreSQL database using one REPEATABLE READ, READ ONLY transaction. It does not
acquire ingestion locks, create temporary PostgreSQL tables, migrate, or write
classifications. Source rows, latest source-specific classification history,
canonical events, parcel links, assessment memberships and documented listings
come from that same snapshot. The transaction's snapshot identifier and timestamp
are retained. Source and event counts must reconcile before report publication.

Completed reports are in `data/reports/transactions/market-validation/<run>/`.
`summary.json` is written last; interrupted directories are not dashboard reports.
The private subdirectory contains whitelisted event facts, source hashes, feature
memberships, documented listing property IDs and bounded evidence samples. It
contains no owner names, street addresses, connection URLs or credentials. Local
private files are gitignored, not encrypted or assigned new filesystem permissions;
keep this directory within the existing private workspace.

Replay an existing completed snapshot without database access:

```powershell
uv run sheriff-pipeline transactions market-preview --evidence data/reports/transactions/market-validation/<run>
```

Replay verifies the SHA-256 of every input, re-evaluates typed event facts and
writes a new report, retaining the original snapshot identity and a hash of its
parent summary. It never combines evidence from different database snapshots.
The rule version and rule implementation hash identify the decision logic.

## Evidence and policy

Verification performed December 14, 2026:

* [Official dataset guidance](https://data.wprdc.org/dataset/real-estate-sales)
  explicitly documents H as shared multi-parcel consideration. One deed amount
  cannot be treated as a separate price for each constituent parcel.
* [Official field dictionary](https://data.wprdc.org/dataset/real-estate-sales/resource/5bbe6c55-bce6-4edb-9d04-68edeb6bf7b1)
  defines sale descriptions as the county's revisable market-value categorization
  and instrument descriptions as descriptions of the recorded transfer document.
  It does not provide a complete enumerated code crosswalk. Its stated date format
  differs from the archived ISO-formatted data; the existing lossless ISO parser
  is retained and malformed values are flagged rather than guessed.
* [County corrective deed instructions](https://www.alleghenycounty.us/Services/Property-Assessments-and-Real-Estate/Recording-Documents/Deeds/Filing-a-Corrective-Deed)
  require identification of the original deed and the correction. They support
  distinguishing corrections from new market transactions, but do not independently
  establish the dataset's CO or 99 code mappings.
* The former validation dictionary CSV still returned HTTP 404. Public response
  hashes and retrieval status are retained in `official_evidence.json` in each
  report and in `transaction-phase-3-4-official-evidence.json` beside this document.
  Response bodies are not exported because general website pages contain names.

`transaction-market-preview-v2` uses exact **source-reported pairs**, not purported
independent dictionary verification. The published descriptions corroborate what
each observed pair says; legal deed contents and the full crosswalk remain
unverified. All original pairs remain in private event evidence and aggregate
`codes.json`. No `dictionary_verified` database value is changed.

The preview accepts only 0 / VALID SALE together with DE / DEED, SW / SPECIAL
WARRANTY, GW / GENERAL WARRANTY or WD / WARRANTY DEED, plus complete coherent
transaction identity, a confirmed active parcel link, one parcel, attributable
positive nonnominal consideration and usable chronological dates. A coherent
PROVISIONAL identity is defensible for this **proposed analytical cohort**, but
does not become CONFIRMED. Unknown instruments and validation pairs, conflicting
identities and contradictory labels require review. An invalid/nominal price
alone never proves that a transfer is non-market.

Exact county labels for sheriff transfers, love-and-affection transfers and
corrective transfers support exclusions. Ambiguous identity, missing links or
consideration, unusable dates and contradictory or unsupported pairs take
precedence and stay in review even if another label suggests exclusion.
Consequently some v1 exclusions become review, never automatically eligible.
The conservative cohort is not a claim that every reviewed transfer is invalid.

Multiple parcels always withhold individual prices in this phase. A coherent
$180,000 three-parcel deed contributes $180,000 once to deed-level reporting and
zero individual parcel prices. No equal-split allocation is invented. Ambiguous
identity or conflicting amounts also withhold deed totals. Legitimate repeated
sales retain distinct canonical events; neither grouping by parcel nor selecting
only its latest sale is used to deduplicate events.

## Audit definitions and output grain

Ingestion counts two independent source-local booleans. `conflicting` means more
than one event signature under a deed book/page. `uncertain` means a missing/zero
reference, date, reported consideration or instrument. Publication chooses
UNRESOLVED first, then CONFLICTING, then PROVISIONAL. Thus mutually exclusive
persisted statuses hide the intersection. `overlap.json` directly counts both
flags, their intersection and their union per existing classification.
`resolution_reconstruction.json` compares reconstructed status with the database.
Cross-release correction matching can add conflict flags; differences must be
reviewed rather than assuming that source-local reconstruction captures them.

`identity.json` is the actual stored status cross-tab. `eligible_quality.json`
includes explicit zero counts and distinguishes missing **reported** consideration
from missing or conflict-withheld **canonical** consideration. `transitions.json`
and `reasons.json` have exactly one decision and primary reason per event per
cohort; `flags.json` is deliberately overlapping. `cohorts.json` includes distinct
original parcel identifiers and distinct resolved properties within each cell.
Distinct parcel counts cannot be added across decisions because repeat sales can
place the same parcel in several cells.

The documented sheriff-listed cohort includes events touching any resolved
property with a stored approved LISTINGS link. It excludes result-only links.
It is a subset of the county cohort, not a disjoint second population; it is not
limited to sales before listing and does not mean that the deed itself is a sheriff
sale. For a multi-parcel event, all constituent parcels are counted even if only
one has a documented listing.

`features.json` independently reports dated residential/positive-area readiness
using explicit assessment source membership, the most recent observation on or
before sale, and its effective interval. Ambiguous same-date memberships are not
ready. `public_before_sale` only checks source modification metadata; it is not
proof of contemporaneous public availability. Later observations are separately
labeled `later_proxy` and never make historical features ready. Phase 3.1B remains
deferred. No later-area price-per-square-foot estimate enters the strict cohort.

Private samples select up to five existing-eligible events per observed exception
and five apparently clean events using the smallest
SHA256(`source_hash:event_id:phase34-sample-v1`) values. Zero-count categories have
no sample. These reproducible checks cannot establish an error-free population.
The entire whitelisted event projection is available privately for further review.

The Historical Transactions dashboard reads only completed local reports, explains
each table's grain and limitations, and reveals private sampled event reasons only
when requested. It does not rerun the audit or offer a publication operation.
