# County assessment ingestion and sheriff enrichment

1. Reuse the archive, source dictionary, typed attributes and v1 fingerprint. Validate complete files while streaming normalized batches to transaction-local PostgreSQL staging.
2. Register attempts separately, reconcile temporal merges and membership, then publish under the existing locks. Exercise initial, incremental and historical loads on disposable PostgreSQL before persisting any matches.
3. Share the exploratory identifier parser with production decisions. Preserve source ordinals, candidate evidence, manual decisions and audit history. Block stale enrichment at the view boundary.
4. Add coverage reports, background operations, a paginated explorer and read-only review. Verify the production image, official archive performance, regression suite and browser on isolated data.
