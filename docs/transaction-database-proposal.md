# Phase 3.2 database proposal

Keep original immutable releases, resource IDs, publisher timestamps, observed schemas, byte lengths and SHA-256 manifests. Introduce a source-row observation keyed by release and local row ordinal, with a separate deterministic business-field fingerprint. CKAN reloads can assign different row IDs. Retain each raw value alongside its validated representation.

Represent a candidate deed event separately from the event-to-parcel relationship. Use the county jurisdiction and full book/page as a candidate identity, corroborated by sale date, recording date, instrument and consideration. Keep references with conflicting facts, missing components or placeholders in a review queue. Give each confirmed event a surrogate stable ID. Store consideration at the deed level, with an optional evidence-backed allocation per parcel. Preserve original repeated prices on source-row observations.

Model revisions as new observations and retain classification histories, source membership and the evidence used to resolve conflicts. A combined release supersedes an annual extract for the baseline report, while both retain independent lineage. A disappeared record requires a documented disposition. Full parcel identity and approved sheriff linkage remain independent of market-validity decisions. Track splits, mergers and unit changes explicitly when supporting evidence exists.

On refresh, check the WPRDC catalog and compare immutable hashes, row counts, fields, code transitions, temporal gaps and one recent closed year. Publish derived versions only after reconciliation. Reuse exact archived bytes on unchanged downloads. Preserve the last completed full report when an input or comparison fails. Export aggregate academic data separately from private analysis warehouses and frozen linkage extracts.

The measured combined CSV is 110.23 MB in decimal units. The local analytical database is about 102 MB, including raw rows, deduplicated facts, annual comparison inputs, decisions, evidence and materialized joins. Use these as local sizing observations. PostgreSQL indexes, row overhead, WAL, backups and history retention need a representative disposable benchmark before production sizing. This phase creates local files only.

