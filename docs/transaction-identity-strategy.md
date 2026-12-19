# Transaction identity and corrections

The Phase 3.1 dataset had shared deed references and conflicting reference groups. Full jurisdiction/book/page lookup therefore returns a bounded candidate list for review. The service never merges automatically. Missing references yield no candidate. Compare sale date, recording date, instrument, consideration and parcel set before explicitly linking an observation.

Preserve each source observation. A repeated transfer in overlapping annual and combined releases produces separate source rows pointing to the same verified event. A corrected date or price can point to an existing event after review, while the prior source observation retains its original values. An unresolved correction may instead get a conflicting or provisional event. Reused references and legitimate repeat sales can coexist because the event reference is not unique.

Current event fields are a selected projection with a source foreign key. Phase 3.3 must update this projection and its provenance in one transaction after resolving contradictory evidence. Source rows preserve original identifiers, dates and prices. Raw IDs retain suffixes even when no canonical county property exists. Financial allocation is always explicit.

The business fingerprint hashes sorted original fields with CKAN _id omitted. Whitespace and numeric spelling remain significant in this fingerprint. Future semantic reconciliation should be separately versioned. Never use fingerprint equality alone to assign event identity.

The identity_conflicts service compares sale day, recording day, instrument and consideration, reporting both disagreement and missing corroboration. The candidate lookup caps results at 101. Reaching that cap requires a dedicated investigation before resolution.
