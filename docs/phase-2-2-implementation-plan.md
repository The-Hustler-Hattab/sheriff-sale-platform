# Phase 2.2 implementation plan

1. Extend the existing schema-translated SQLAlchemy registry and freeze revision 0003 after the quality-findings migration.
2. Store stable county identities, typed change intervals and narrow source membership. Guard intervals with native PostgreSQL range exclusion.
3. Preserve sheriff evidence on reprocessing, constrain approvals, and record before/after decisions transactionally.
4. Add schema-qualified administrative views, inventory and read-only dashboard explanations.
5. Verify both migration directions against isolated PostgreSQL fixtures, exercise existing ingestion and profile tests, and document operator deployment and rollback.
