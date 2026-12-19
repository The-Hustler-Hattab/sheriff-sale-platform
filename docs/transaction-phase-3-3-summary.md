# Phase 3.3 implementation and measured findings

Measured December 14, 2026 against PostgreSQL 17.12 in a disposable, loopback-only
database. Production records, production migrations and `.env` were not modified.
The original `0005_transactions` migration remains unchanged. The implementation
adds `0006_transaction_ingestion` for operator review and later production execution.

## Actual source and reconciliation

The archived combined source hash is
`fd54fad552fb582e19b4c13f16d35877acea67193d56062064861a2d1340fbd9`.
It contains 510,313 records in 110,230,050 bytes, covering January 1, 2012 through
December 8, 2026. Download-time DataStore validation confirms 510,313 rows; the
catalog's stale 510,441 estimate is not used as the completeness denominator.

| Measured grain | Count |
|---|---:|
| Combined source observations | 510,313 |
| Canonical transaction events | 467,576 |
| Event–parcel relationships | 510,313 |
| Events with multiple parcel relationships | 24,128 |
| Distinct linked county properties | 315,318 |
| Unresolved relationships | 35 |
| Distinct unresolved original PARIDs | 34 |
| Event groups with conflicting reference evidence | 6,327 |
| Event groups with incomplete identity evidence | 3,830 |
| Exact business-duplicate observations in combined source | 0 |
| Malformed date/price findings in this archive | 0 |

Parcel matching used the frozen Phase 3.1 snapshot of 584,996 canonical county
identities, seeded only into the disposable database. The 510,278 linked source
rows and 35 unmatched source rows reproduce the earlier county matching result.
This is a replay of that snapshot, not a claim about current production changes.

| Provisional decision | Source observations | Canonical events |
|---|---:|---:|
| Eligible | 101,192 | 101,192 |
| Excluded | 250,045 | 207,308 |
| Needs review | 159,076 | 159,076 |

Observation classifications exactly reproduce `transaction-preview-v1`. The
42,737-row difference between observation and event counts comes from reconciling
shared deed observations. The earlier 25,371 multiparcel *references* and current
24,128 multiparcel *events* are different grains: a bare book/page reference may
have conflicting dates, consideration or instruments and cannot safely define one
event. Conflicting amounts remain in original observations; canonical consideration
is withheld for conflicting groups. All market decisions remain provisional.

## Overlap, updates and integrity

The 2012 annual file contributed 33,651 observations mapped to 30,929 existing
events. The 2025 file contributed 31,564 observations mapped to 28,385 existing
events. Both added **zero events and zero relationships**. The combined source
remained selected for existing events; annual imports did not replace its decisions.
After all three files there are 575,528 observations and 526,890 classification
history rows, with the same 467,576 events and 510,313 relationships.

The benchmark exposed raw price-format differences in incomplete-reference
signatures. The implementation now normalizes monetary signatures while retaining
raw fingerprints; the clean rerun eliminated all 72 avoidable annual duplicates.
An identical combined-file re-import completed in 0.225 seconds and added nothing.
A complete dry run reused all 467,576 events and predicted zero new observations
or relationships. It took 91.24 seconds and did not publish business changes.

The completed benchmark's structural checks passed. Tests also exercise the
$180,000 / three-parcel regression: one $180,000 event, three relationships, and
NULL unsupported parcel allocations. Corrected price and recording-date evidence
reuses a corroborated event and preserves old observations. A failure injected
after business inserts rolls back events, rows, links and classifications; the
previous publication survives and the source can be retried.

## Resources and duration

| Combined-load measurement | Actual result |
|---|---:|
| Total elapsed | 169.71 s |
| Throughput | 3,006.9 source rows/s |
| Parsing and batch serialization | 28.30 s |
| COPY staging | 9.04 s |
| Identity reconciliation | 5.15 s |
| Classification planning | 6.84 s |
| Events and observation persistence | 61.38 s |
| Parcel matching and persistence | 23.05 s |
| Classification persistence | 26.71 s |
| Publication reconciliation and commit | 5.32 s |
| Application peak RSS, sampled every 50 ms | 134.01 MiB |
| PostgreSQL staged relation footprint | 915.70 MiB |
| Local decompression temporary bytes (uncompressed input) | 0 |
| Transaction relations including indexes/TOAST | 1,056.94 MiB |
| Index storage, included in the preceding total | 322.54 MiB |
| Database growth during combined publication | 1,056.87 MiB |

Phases exclude some setup, hashing and comparison overhead; their sum need not
equal the end-to-end time. Annual imports took 11.54 s and 10.39 s respectively.
After annual evidence retention, transaction relations consumed 1,218,674,688 bytes,
including 361,136,128 index bytes.

Supplemental sampling of the isolated PostgreSQL cluster observed 920,371,200 bytes
of summed process RSS and 81,350,656 bytes of summed private USS. Sampling began
during the load. RSS double-counts shared pages; USS excludes shared memory. Neither
number is a container memory requirement. These server measures are separate from
application RSS. Server sort/hash spill can add to the staged relation footprint.

PostgreSQL also recorded 3,519,470,606 cumulative spill bytes across 776 temporary
files during the clean load, full previews, annual overlap, validation and UI queries.
This is cumulative I/O across operations, not simultaneous disk occupancy. A final
CLI preview with the expanded reporting counters took 94.30 seconds, peaked at
140.43 MiB application RSS, reused all observations and identities, and measured
zero transaction-relation growth. Background maintenance reduced total database
size slightly during that read-only comparison; storage deltas are not row mutations.
The final complete-source comparison after the ambiguity safeguard took 96.58 seconds,
peaked at 141.75 MiB RSS, reused all 467,576 events, and predicted zero new
observations, relationships or classification changes. Transaction relation growth
was zero.

The application remained below the proposed 256Mi request and 1Gi limit in this
local run. Remote network latency, server I/O, concurrent load and actual CPU limits
were not simulated. Keep the deployment figures provisional until measured on the
target VM and remote database. No Kubernetes deployment is included.

## Delivered behavior and limits

Final verification: **109 tests passed in 131.52 seconds** against disposable
PostgreSQL with cached official PDFs. Ruff formatting/lint and strict mypy over
`src`, `tests` and `admin` passed (92 checked Python source files). All **14**
transaction integrity checks returned zero failures. The real Streamlit agent API
rendered Historical Transactions, submitted an exact PARID filter, returned event
and source evidence, and confirmed the ingestion button stayed disabled without
write confirmation. No application errors or new server warnings appeared.
The final eight transaction/UI regression tests also passed after tightening the
archive completeness prerequisite. A `py.typed` marker now exposes the package's
type annotations to installed consumers; standalone strict checking of `admin` also
passes without import suppressions.

Tests cover first publication, repeat input, overlapping releases, normalized
incomplete references, decimal precision, malformed values, date failures, compressed
input, price/recording-date and classification corrections, reappearing contradictory
versions, inactive/unmatched parcels, multiparcel financial grain, advisory locking,
rollback/retry, dry-run READ ONLY enforcement, validation failures, parameterized
filters and administration confirmation/rerun behavior. The unchanged sheriff and
assessment tests also passed. An earlier Windows test attempt encountered a native
NumPy import access violation; subsequent full runs passed without dependency changes
or test/type suppressions.

The CLI now provides ingest/dry-run, source-ID retry, status, validate and ingestion
reports alongside all existing analysis commands. Production ingestion imports
without DuckDB, Pandas or Streamlit. The dashboard reuses existing confirmed
background jobs, exposes archived sources and reports, and provides bounded
database filters and property event history. Every displayed amount identifies its
grain; current assessments are not represented as historical attributes.

Correction matching is deliberately conservative. Ambiguous or insufficiently
corroborated corrections remain separate reviewable events. Historical disappearances
do not delete evidence. Event identity and county eligibility are not independently
verified. The official complete validation dictionary remains unavailable; expanded
validation belongs to Phase 3.4. Assessment backfill, inflation, ML, APIs and public
deployment are not implemented here.

Full numerical evidence is retained in
[the portable measurement record](transaction-phase-3-3-measurements.json) and
timestamped local JSON under `data/reports/transactions/ingestion/`.
Use [the production operations runbook](transaction-ingestion-operations.md) for
the exact migration, preview, ingestion and validation commands.
