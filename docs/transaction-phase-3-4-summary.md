# Phase 3.4 — actual production audit and eligibility preview

The configured production database was audited on December 14, 2026 at
19:31:28.991728 America/New_York using PostgreSQL snapshot `1453:1453:` with
`transaction_read_only=on`. Production records, classifications, history and schema
were not changed. No production migrations or temporary tables were executed.

Published source ID **1**, original rule **transaction-preview-v1**, SHA-256:

`fd54fad552fb582e19b4c13f16d35877acea67193d56062064861a2d1340fbd9`

The read-only snapshot contained **467,576 canonical events**, exactly the Phase
3.3 baseline, including **101,192 currently eligible events**. Final proposed
decisions use **transaction-market-preview-v2**, replayed offline from the verified
production snapshot. The report records both the rule implementation hash and all
evidence file hashes. See [policy and evidence definitions](transaction-market-validation.md).

## Actual identity audit

| Existing classification | Confirmed | Provisional | Conflicting | Unresolved | Total |
|---|---:|---:|---:|---:|---:|
| ELIGIBLE | 0 | 101,192 | 0 | 0 | 101,192 |
| EXCLUDED | 0 | 199,781 | 3,713 | 3,814 | 207,308 |
| REVIEW | 0 | 159,060 | 0 | 16 | 159,076 |
| Total | 0 | 460,033 | 3,713 | 3,830 | 467,576 |

Reconstructed independent source flags reproduce **6,327 conflicting events** and
**3,830 uncertain events**. Their measured intersection is **2,614**, all currently
EXCLUDED. Their distinct countywide union is **7,543**. Within ELIGIBLE, conflicting,
uncertain, intersection and union are **all zero**. The intersection was computed
from event-level boolean membership, not inferred from the ingestion totals.

The discrepancy between 6,327 ingestion conflicts and 3,713 persisted CONFLICTING
statuses is explained exactly: publication assigns UNRESOLVED before CONFLICTING.
The 2,614 events with both flags therefore appear as UNRESOLVED. All reconstructed
statuses match the stored states; no cross-release discrepancy was observed.

Within existing ELIGIBLE, there were **zero** unresolved parcel links, actual
multi-parcel events, missing reported consideration, missing/withheld canonical
consideration, conflicting consideration, malformed dates, unusable dates or
contradictory validation/instrument pairs. There were **1,864 unsupported instrument
cases**, all routed to review. These include 1,711 fiduciary deeds, 78 quitclaim
deeds, 20 declarations, 15 limited-warranty deeds, 11 administrator deeds, and
29 other instruments. Their county validation label is VALID SALE; the conservative
preview does not treat this alone as sufficient support for their instrument type.

## Proposed cohorts and exact transitions

| Scope | Decision | Events | Distinct original parcels | Distinct resolved properties |
|---|---|---:|---:|---:|
| County | Eligible | 99,328 | 85,863 | 85,863 |
| County | Excluded | 120,315 | 101,875 | 101,875 |
| County | Review | 247,933 | 216,301 | 216,267 |
| Documented sheriff-listed | Eligible | 46 | 43 | 43 |
| Documented sheriff-listed | Excluded | 118 | 101 | 101 |
| Documented sheriff-listed | Review | 185 | 157 | 157 |

County decisions sum to **467,576**; documented sheriff-listed decisions sum to
**349**. The latter cohort overlaps the county population and means an event
touches an approved, documented LISTINGS property. It does not mean the transfer
itself was a sheriff sale. Parcel counts are distinct within cells, not additive
across cells, because legitimate repeat sales remain separate events.

| County transition | Events |
|---|---:|
| ELIGIBLE → ELIGIBLE | 99,328 |
| ELIGIBLE → REVIEW | 1,864 |
| EXCLUDED → EXCLUDED | 120,315 |
| EXCLUDED → REVIEW | 86,993 |
| REVIEW → REVIEW | 159,076 |

All other transitions are zero. No formerly excluded/review event becomes eligible.
Sheriff-listed transitions are 46 eligible→eligible, 2 eligible→review, 118
excluded→excluded, 64 excluded→review and 119 review→review.

Primary exclusions comprise **87,276 related-party**, **17,512 corrective** and
**15,527 sheriff** transfers. Primary review reasons comprise **215,659 unsupported
codes/instruments**, **23,961 shared multi-parcel consideration**, **6,327 conflicting
identities**, **1,216 uncertain identities**, **630 unusable dates**, **114 insufficient
market evidence**, **15 unresolved links**, and **11 nonpositive/nominal prices**.
Secondary flags overlap; primary reasons alone form a partition. Ambiguous evidence
always takes precedence over an exclusion label.

Eligible county consideration is **$26,445,911,298**, counted once per canonical
single-parcel event. Sheriff-listed eligible consideration is **$7,315,905**. Other
decision groups retain separate coherent deed-level totals, with zero individual
parcel prices. The three-parcel $180,000 regression confirms one deed amount and
no invented parcel allocation.

## Feature evidence, samples and unresolved documentation

**Zero proposed eligible events** have qualifying dated residential classification
and positive square footage at or before sale. **97,740 county eligible events**
have later residential-area proxy evidence; **1,588** do not. Sheriff-listed counts
are **44 later proxies** and **2 without such evidence**. No proxy is admitted to
strict historical feature readiness; Phase 3.1B remains deferred.

Five apparently clean events and five distinct unsupported-instrument events were
selected reproducibly. Original CSV bytes matched the published source hash;
every sampled deed reference had exactly one raw row and all sampled original
codes, instruments and dates matched. Private samples show all flags and original
descriptions. This bounded check found no additional defect but cannot prove
countywide completeness or substitute for reviewing deed images.

The full validation-code dictionary remains unavailable: its former official URL
returned HTTP 404. Official WPRDC guidance verifies the H shared-price issue and
the field meanings; published descriptions supply source-reported meanings for
exact observed pairs. The county's corrective-deed guidance corroborates the
nature of corrections, but does not independently verify CO/99 code mappings.
Therefore this is a conservative analytical **proposal**, not a verified legal
deed crosswalk or a production classification update. Undocumented instruments,
missing historical assessments and independent deed verification remain unresolved.

## Execution and verification

Executed from the repository root:

```powershell
uv run sheriff-pipeline transactions market-preview
uv run sheriff-pipeline transactions market-preview --evidence data/reports/transactions/market-validation/20261215T003128Z-ab35a99b
uv run ruff format .
uv run ruff check .
uv run mypy --strict src tests
uv run mypy --strict admin
uv run pytest --basetemp=.scratch/phase34-final-suite -q
```

For PostgreSQL tests only, `TEST_POSTGRES_URL` pointed to disposable local PostgreSQL
17.12 on port 55144, database `postgres`, role `tx_test`; fixture schemas were
created and removed there. `SHERIFF_TEST_PDF_DIR=.scratch` supplied cached official
PDF fixtures. `UV_NO_SYNC=1` and a workspace `UV_CACHE_DIR` reused installed tools.
The local cluster was stopped after testing.

The complete suite passed **119 tests in 144.53 seconds**. Final targeted checks
also passed after tightening ambiguous-evidence precedence. Ruff passed; strict
mypy passed **78 source/test files** and **19 administration files**. A live localhost
Streamlit agent-API check verified report selection, quality tables and the private
sample toggle, with no exceptions, deprecation warnings or jobs launched. The
temporary server was stopped afterward.

The successful production CLI audit took **134.03 seconds**. Development exposed
a Windows native failure with the large in-memory DuckDB projection; local analytics
now use temporary disk-backed storage, one worker, a 512 MB DuckDB buffer limit,
and narrow sample ranking before attaching event detail. The complete production
CLI and full-size offline replay completed successfully afterward. These are
elapsed times, not measured process-memory maxima. Incomplete development runs
lack `summary.json` and are excluded from the dashboard.
