# Phase 2.1 implementation plan

1. Check the WPRDC catalog, bulk resource, DataStore API, county guide, history, and reusable data terms.
2. Implement CKAN discovery and streaming, content-addressed local downloads with validity checks.
3. Inspect original fields and build a disk-backed DuckDB analytical copy. Measure the full snapshot and publish reproducible, versioned reports.
4. Use the configured PostgreSQL connection in a read-only transaction to collect sheriff sale identifiers in one set-based query. Compare exact, canonical, alternate, and address candidates independently.
5. Document quality, feature availability, temporal leakage, parcel evidence, and a proposed next-phase schema.
6. Add assessment navigation, bounded explorer queries, report downloads, and monitored local operations to Streamlit.
7. Run network-free fixtures and isolated database tests. Exercise the public snapshot and configured database separately.
