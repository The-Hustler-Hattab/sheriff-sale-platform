# Assessment deployment and operations

Revision `0004_enrichment` follows `0003_assessment_architecture`. It adds a historical explorer view and updates the published view to require current, unflagged evidence. It permits a manually verified occurrence to retain its approved identity internally while marked for review. Applied migrations remain unchanged. Downgrade to 0003 will fail transactionally if flagged manual approvals violate the old constraint.

For the Phase 2.5 rule rollout, use the [comparison and manual review runbook](parcel-rule-comparison.md). The existing database revision supports the new rules.

For initial deployment, take a restorable backup and check the database name and configured schema. Run these commands from the repository root.

```powershell
uv run sheriff-pipeline db check
uv run sheriff-pipeline db status
uv run sheriff-pipeline db upgrade
uv run sheriff-pipeline db validate
uv run sheriff-pipeline assessments ingest --dry-run
uv run sheriff-pipeline assessments ingest
uv run sheriff-pipeline assessments status
uv run sheriff-pipeline assessments validate
uv run sheriff-pipeline assessments match --dry-run
uv run sheriff-pipeline assessments match
uv run sheriff-pipeline assessments match-status
uv run sheriff-pipeline assessments enrichment-report
```

The two ingestion commands select the current archived release by default. To deliberately refresh from the publisher, add `--latest` to the preview and import. Inspect the selected hash, count and date in the report before a write. A new publication immediately hides county characteristics supported only by the prior snapshot. Complete matching after a successful publication. Re-run matching after new sheriff listings or corrected PDFs. Use `assessments match --unmatched-only` for unresolved entries and `assessments match --reevaluate` after a rule change.

For scheduled operations, check for an updated county resource around its monthly publication and run matching after successful county or sheriff ingestion. Serialize jobs per target schema. The shared lock rejects a competing run so the scheduler can retry it later. Allow staging and WAL headroom on PostgreSQL independently of the app container memory limit. No new Kubernetes workload is installed by these phases.

The local dashboard's **Assessment operations** page uses the existing job manager. Database-writing jobs require explicit confirmation of the target. Open Pipeline for worker output, stage counts and the completion result. A structural or row-count failure should be investigated against the archived original before retrying. Inspect FAILED and PROCESSING attempts and the currently published source with the status command.

[Ingestion and input selection](assessment-ingestion.md) · [Bulk loading and measurements](assessment-bulk-loading.md) · [Matching decisions](production-parcel-matching.md) · [Enriched explorer and reports](property-enrichment.md)
