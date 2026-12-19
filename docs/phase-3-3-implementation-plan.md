# Phase 3.3 implementation plan

Implement streaming typed CSV transformation using the existing archive, compression,
COPY adapter, PostgreSQL connections, advisory locks, and administration job runner.
Keep revision 0005 unchanged. Add a forward migration for processing timestamps,
source precedence and publication-aware classification selection.

1. Validate complete input bytes and counts; archive local originals. Preserve every
   source observation, including duplicates and invalid values with findings.
2. COPY bounded batches into temporary tables. Reconcile full signatures first;
   accept corrections only with unique corroborated deed/date/instrument/parcel
   evidence. Keep ambiguous references reviewable. Never allocate bundle prices.
3. Persist source rows, exact parcel links and provisional preview-v1 decisions;
   validate counts and publish in one transaction. Retain failure diagnostics
   separately. Dry runs roll back temporary planning without consuming identities.
4. Extend CLI and existing administration jobs and database exploration.
5. Exercise disposable PostgreSQL, complete archived source and all quality gates.
   Document actual timings, memory, storage, reconciliation and limitations.

Production ingestion, production migrations, .env edits, historical assessment
backfill and expanded market rules are outside execution authorization.
