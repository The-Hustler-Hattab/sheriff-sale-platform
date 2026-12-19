# Transaction reconciliation and financial grain

## Deterministic identity evidence

The normalized signature includes county jurisdiction, book, page, sale date,
recording date, exact decimal consideration and instrument. Complete signatures
group matching parcel observations into a deed event. An incomplete or placeholder
reference adds the full original PARID and any unparsed date/price values, so
unrelated parcels with missing references do not merge. Such events remain
UNRESOLVED even when an exact normalized observation recurs in another release.
Price text such as `180000` and `180000.0` normalizes to the same decimal signature;
raw source fingerprints still distinguish the original representations.

Existing source-row signatures supply exact canonical candidates. A changed
price or recording date can reuse an event only when the staged reference is
unambiguous and there is exactly one existing event corroborated by jurisdiction,
book/page, sale date, instrument and shared parcel membership. Corrective instrument
CO and code 99 do not use this correction shortcut. Ambiguous corrections remain
separate reviewable evidence. Book/page alone, parcel alone, and CKAN `_id` never
define a canonical transaction.

If a release contains both an old and a corrected signature that previously shared
one canonical ID, the signature supported by the currently selected source retains
that ID. Competing versions become separate CONFLICTING events with unavailable
canonical consideration. This avoids attempting to update one event twice while
preserving every contradictory observation. Existing references without uniquely
corroborated matches also remain conflicting rather than silently becoming certain.

Different dates or other corroborating fields under a reused reference remain
separate events. Their resolution is CONFLICTING. Conflicting references retain raw
reported amounts but expose NULL canonical consideration, preventing an uncertain
bundle from inflating financial totals. The model retains repeat sales and prior
observations; it does not assert independent confirmation of event identity.

## Multiparcel example

| Source PARID | Original reported price | Canonical event | Allocated parcel price |
|---|---:|---|---:|
| A | $180,000 | E1 | unavailable |
| B | $180,000 | E1 | unavailable |
| C | $180,000 | E1 | unavailable |

E1 stores $180,000 once and has three parcel relationships. It does not store
$540,000 in aggregate and does not invent three $60,000 allocations. Shared
references are detected independently of the county sale code. Missing or
conflicting evidence remains visible for review.

Exact complete county PARIDs join `properties.county_parid`, preserving leading
zeros and alphanumeric suffixes. Matching evidence records active/inactive/unmatched
state. Inactive properties remain linked. Unknown identifiers remain unlinked;
ingestion neither fabricates properties nor changes sheriff parcel decisions.

## Classification and revision history

Observation decisions reproduce `transaction-preview-v1`. No eligibility expansion
is introduced. Each event receives one conservative decision per source: excluded
outranks review, which outranks eligible. Source observations retain every original
code and description. Decisions retain rule version, source row, observed timestamp,
flags and reason. `dictionary_verified` remains false.

Current decisions come from the event's selected source, rather than simply the
most recently imported annual file. The market-candidate view additionally excludes
events with multiple retained parcel relationships, including relationships learned
from an older release. An old single-parcel decision is not authority to allocate
a subsequently discovered bundle. Candidate status always remains provisional.

## View grains

| View | Grain and financial meaning |
|---|---|
| current_property_transactions | One canonical event and selected-source decision; deed consideration once |
| market_transaction_candidates | One provisional eligible, unambiguous, single-parcel event |
| property_transaction_history | One event–parcel relationship; no whole-deed price column |
| transaction_review_queue | One event needing identity or independent classification verification |
| multiparcel_transactions | One event with parcel count >1; deed consideration once |

Do not SUM whole-deed consideration after joining events to parcels or observations.
Never interpret current assessment characteristics as known at the historical sale
date. Sheriff auction price, cost/tax bid, assessment value and deed consideration
remain different measures.
