-- Before or after each stage. Open a fresh connection as app to llc.
BEGIN TRANSACTION READ ONLY;
SET LOCAL statement_timeout='30s';
SELECT current_database(), current_user, current_setting('cluster_name'), pg_is_in_recovery(),
       current_setting('server_version'), version_num
FROM sheriff_sale_platform.sheriff_alembic_version;
SELECT d.datname, pg_get_userbyid(d.datdba) AS owner, pg_size_pretty(pg_database_size(d.oid))
FROM pg_database d WHERE d.datname=current_database();
SELECT nspname, pg_get_userbyid(nspowner) AS owner FROM pg_namespace
WHERE nspname IN ('sheriff_sale_public','sheriff_sale_platform');
SELECT oid, rolname, rolcanlogin, rolinherit, rolsuper, rolcreatedb, rolcreaterole, rolreplication, rolbypassrls
FROM pg_roles WHERE rolname IN ('app','sheriff_sync','sheriff_web','sheriff_public_reader');
SELECT roleid::regrole, member::regrole FROM pg_auth_members
WHERE 'sheriff_sync'::regrole IN (roleid,member);
SELECT has_database_privilege('sheriff_sync','llc','CONNECT') AS can_connect,
       has_database_privilege('sheriff_sync','llc','TEMP') AS can_use_temp;
SELECT nspname, has_schema_privilege('sheriff_sync',oid,'USAGE') AS worker_usage,
       has_schema_privilege('sheriff_sync',oid,'CREATE') AS worker_create
FROM pg_namespace WHERE nspname IN ('sheriff_sale_platform','sheriff_sale_public');
SELECT c.oid::regclass AS relation, c.relkind, pg_get_userbyid(c.relowner) AS owner,
       has_table_privilege('sheriff_public_reader',c.oid,'SELECT') AS group_read,
       has_table_privilege('sheriff_web',c.oid,'SELECT') AS api_read,
       has_table_privilege('sheriff_web',c.oid,'INSERT,UPDATE,DELETE,TRUNCATE,TRIGGER,MAINTAIN') AS api_write_or_maintain,
       has_table_privilege('sheriff_public_reader',c.oid,'INSERT,UPDATE,DELETE,TRUNCATE,TRIGGER,MAINTAIN') AS group_write_or_maintain,
       ARRAY(SELECT p FROM unnest(ARRAY['SELECT','INSERT','UPDATE','DELETE','TRUNCATE','REFERENCES','TRIGGER','MAINTAIN']) p
             WHERE has_table_privilege('sheriff_sync',c.oid,p)) AS worker_effective
FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
WHERE n.nspname IN ('sheriff_sale_platform','sheriff_sale_public') AND c.relkind IN ('r','p','v','m')
ORDER BY n.nspname,c.relname;
SELECT c.oid::regclass,has_sequence_privilege('sheriff_sync',c.oid,'USAGE') AS worker_usage
FROM pg_class c WHERE c.relkind='S' AND c.relnamespace='sheriff_sale_platform'::regnamespace ORDER BY c.relname;
SELECT schemaname,tablename,indexname,indexdef FROM pg_indexes
WHERE schemaname IN ('sheriff_sale_platform','sheriff_sale_public')
AND tablename IN ('sheriff_sync_publications','supplemental_postponements','rolling_market_current',
'dashboard_market_current','rolling_market_before_sync','dashboard_market_before_sync') ORDER BY tablename,indexname;
SELECT c.relname,c.relispopulated,pg_get_viewdef(c.oid) AS definition
FROM pg_class c WHERE c.relnamespace='sheriff_sale_public'::regnamespace
AND c.relname IN ('legal_listings','supplemental_postponements','rolling_market_current','dashboard_market_current','rolling_market_listings');
SELECT DISTINCT d.refobjid::regclass AS upstream,r.ev_class::regclass AS downstream
FROM pg_depend d JOIN pg_rewrite r ON d.classid='pg_rewrite'::regclass AND r.oid=d.objid
WHERE d.refclassid='pg_class'::regclass AND r.ev_class<>d.refobjid
AND d.refobjid IN ('sheriff_sale_public.rolling_market_current'::regclass,'sheriff_sale_public.dashboard_market_current'::regclass);
SELECT (SELECT count(*) FROM sheriff_sale_platform.source_documents) AS documents,
       (SELECT count(*) FROM sheriff_sale_platform.sale_records) AS raw_sales,
       count(*) AS listings,count(DISTINCT listing_id) AS distinct_listings
FROM sheriff_sale_public.rolling_market_listings;
SELECT status,count(*) FROM sheriff_sale_public.rolling_market_listings GROUP BY status ORDER BY status;
SELECT pid,usename,state,now()-xact_start AS xact_age,wait_event_type,pg_blocking_pids(pid) AS blockers
FROM pg_stat_activity WHERE datname=current_database() AND pid<>pg_backend_pid();
COMMIT;
