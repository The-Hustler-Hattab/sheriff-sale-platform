# Production sheriff parcel matching

The match command evaluates nonblank array entries at their original zero-based ordinal. Duplicate spellings at different positions remain separate. Empty arrays contribute to the count of properties without identifiers. Existing sheriff arrays stay intact. Each decision cites the evidence source and rule version.

1. Use the same parcel-key parser as the Phase 2.1 preview. Full compact or dashed identifiers retain all letters, suffixes and leading zeros.
2. A three-part shorthand yields a four-character sheet, block letter and five-character lot. Inspect every published member with that ten-character stem. Only a sole zero-suffix member can receive automatic shorthand approval.
3. Compare exact alternate IDs as well. Multiple distinct candidates, including competing canonical and alternate IDs, remain ambiguous. A sole exact county ID, normalized ID or exact alternate alias can be approved when location evidence agrees.
4. Rule `county-parcel-v1.2` requires complete ZIP5, legal municipality, positive house number and matching street evidence. Explicit wards and annotations require corroboration. Shared county locations and conflicting repeated identifiers enter review. [Detailed rules, examples and measured comparison](parcel-rule-comparison.md)

The rule deliberately leaves discrepancies such as different explicit wards or unmatched unit descriptions for review. More tolerant comparisons require verified examples and a new rule version. A unique present-day parcel does not establish historical parcel boundaries.

**Incremental runs.** After a sheriff ingest or reprocess, run `assessments match` to create new occurrences. After a county publication, rerun it to evaluate the new evidence. Existing automatic decisions from the current source and rule skip candidate lookup. Use `--unmatched-only` for unresolved occurrences or `--reevaluate` for a full comparison. Identical evidence avoids a second audit event. Detached sheriff occurrences keep their audit history.

**Manual decisions.** Automated matching preserves the manual disposition and reviewer. New conflicting evidence flags the occurrence and records the recheck. A flagged approval cannot display county characteristics. When a new county source publishes, views suppress the old link immediately until rechecked. Read the evidence using Parcel matching analysis → Inspect persisted parcel decisions. The review screen supports single-occurrence verification, correction, rejection and an unresolved hold, each with reviewer, explanation and confirmation.

Reports separate historical, published and upcoming active populations. Candidate counts include competing and conflicting evidence. Approved counts include only eligible associations. The number of candidate occurrences can therefore exceed approved occurrences. Audit-event and new-occurrence counts on previews are proposed changes.

**Extended identifiers.** Rule `county-parcel-v1.3` retains the location safeguards and adds an exact full-ID investigation for explicitly printed suffixes. An extended lookup alone cannot authorize a link. Read the [Phase 2.6 findings and rollout](extended-parcel-investigation.md) for the audited baseline, shared-situs evidence, original PDF observations and manual review priorities.
