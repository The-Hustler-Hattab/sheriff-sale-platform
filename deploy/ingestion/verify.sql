-- Read-only pgAdmin Query Tool or psql, connected to llc as app.
SELECT current_database(),current_user,current_setting('cluster_name') AS cluster,
 version_num AS installed_revision,version_num='0010_sheriff_sync' AS at_worker_head
 FROM sheriff_sale_platform.sheriff_alembic_version;
SELECT column_name,data_type FROM information_schema.columns
 WHERE table_schema='sheriff_sale_platform' AND table_name='sheriff_sync_publications' ORDER BY ordinal_position;
SELECT indexdef FROM pg_indexes WHERE schemaname='sheriff_sale_platform' AND tablename='sheriff_sync_publications';
SELECT c.relname,c.relkind,c.relispopulated,pg_get_userbyid(c.relowner) AS owner,
 has_table_privilege('sheriff_sync',c.oid,'SELECT') AS worker_select,
 CASE WHEN c.relkind='m' THEN has_table_privilege('sheriff_sync',c.oid,'MAINTAIN') END AS worker_refresh
 FROM pg_class c WHERE c.relnamespace='sheriff_sale_public'::regnamespace AND c.relname IN
 ('occurrences','deeds','sale_notices','supplemental_postponements','rolling_market_current',
 'dashboard_market_current','listings','resolved_listings','legal_listings','rolling_market_listings','calendar');
SELECT pg_get_viewdef('sheriff_sale_public.legal_listings'::regclass) AS effective_notice_definition;
SELECT has_table_privilege('sheriff_public_reader','sheriff_sale_platform.source_documents','INSERT,UPDATE,DELETE') AS reader_write,
 has_table_privilege('sheriff_sync','sheriff_sale_platform.sheriff_sync_publications','INSERT') AS checkpoint_insert;
SELECT execution_id,completed_at,cardinality(source_ids) AS accepted_documents,
 report->>'publication_status' AS publication, report->'refreshed_views' AS refreshed,
 report->>'listings_inserted' AS listings_inserted,report->>'listings_updated' AS listings_updated
 FROM sheriff_sale_platform.sheriff_sync_publications ORDER BY completed_at DESC LIMIT 5;
SELECT count(*) AS public_listings,count(DISTINCT listing_id) AS unique_ids FROM sheriff_sale_public.rolling_market_listings;
