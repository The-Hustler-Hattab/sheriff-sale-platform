# Administration dashboard implementation plan

1. Add a localhost-only Streamlit entry point, separate dependency group, and session-scoped Learning Mode.
2. Use the existing PostgreSQL configuration and profile service. Add parameterized projections, aggregate queries, schema diagnostics, and paginated explorer queries.
3. Build the overview and document, sale, property, and quarantine explorers with provenance and PDF previews.
4. Add data quality, database, architecture, documentation, and settings pages. Explain metric definitions, source relations, and action effects alongside the UI.
5. Run the existing allowlisted CLI commands in a local worker with persistent state and redacted logs. Verify duplicate prevention and write confirmation.
6. Verify lint, strict typing, pytest, and rendering on a disposable PostgreSQL clone. Verify the production dependency set separately.
