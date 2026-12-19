# Classification history

The classify service appends a decision under an event row lock in the caller's database transaction. It copies the original county code and description from the linked source observation, records the source retrieval time as observation time and a separate timezone-aware decision time. Latest decision views use decision time and ID as a deterministic tie breaker.

Eligibility and independent verification are separate fields. An eligible decision with no reviewer or verification evidence remains a candidate and appears in the review queue. Dictionary verification defaults to false because the official dictionary was unavailable in Phase 3.1. Store rule version, primary reason and every secondary flag.

For an H-coded shared deed, append needs-review and subsequently excluded decisions. Both survive, while the current view displays excluded. A future county reclassification produces another source observation and another decision.

Services expose insertion for decisions. Database owners can still update historical rows directly. Restrict future ingestion roles to the service operations and document any administrative repair. Phase 3.3 needs publication and correction orchestration before bulk loading.
