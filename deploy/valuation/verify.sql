-- Execute as the publication owner in a new session.
BEGIN READ ONLY;
SET LOCAL search_path=pg_catalog,sheriff_avm_private,sheriff_sale_public;
SET LOCAL sheriff.experimental='on';
SELECT current_database(),current_user,current_setting('server_version'),current_setting('transaction_read_only');
SELECT relname,relkind,pg_get_userbyid(relowner),has_table_privilege('sheriff_web',oid,'SELECT') reader,
 has_table_privilege('sheriff_avm',oid,'INSERT,UPDATE,DELETE') worker_direct_write
 FROM pg_class WHERE relkind IN ('v','r') AND (relnamespace='sheriff_avm_private'::regnamespace
 OR relname IN ('avm_release_listings','benchmark_channel','benchmark_models','benchmark_results'));
SELECT table_name,count(*) FROM information_schema.columns WHERE table_schema='sheriff_avm_private'
 OR (table_schema='sheriff_sale_public' AND table_name='avm_release_listings') GROUP BY table_name;
SELECT md5(pg_get_viewdef('avm_release_listings'::regclass,true)) resolver_definition;
SELECT rolname,rolsuper,rolcreatedb,rolcreaterole,
 has_function_privilege(rolname,'sheriff_avm_private.choose(uuid)','EXECUTE') promotion,
 has_function_privilege(rolname,'sheriff_avm_private.stage(text,text,jsonb,boolean)','EXECUTE') staging
 FROM pg_roles WHERE rolname IN ('sheriff_web','sheriff_avm');
SELECT * FROM benchmark_channel;
SELECT * FROM active;
SELECT * FROM history ORDER BY changed_at DESC LIMIT 10;
SELECT r.run_id,u.version,u.validated,u.input_digest,u.range_digest,count(*) members,count(distinct m.property_id) unique_properties,
 count(b.point) estimated,count(*) filter(where b.reason='unsupported_class') unsupported,
 count(*) filter(where b.reason='invalid_area') invalid_area
 FROM releases r JOIN benchmark_runs u ON u.id=r.run_id JOIN benchmark_members m USING(run_id)
 JOIN benchmark_results b USING(fingerprint,property_id) GROUP BY r.run_id,u.id;
SELECT count(*),count(DISTINCT listing_id),count(DISTINCT property_id) FILTER(WHERE estimate IS NOT NULL),
 count(*) FILTER(WHERE estimate IS NULL AND estimate_reason IS NULL) unexplained
 FROM avm_release_listings;
SELECT check_release(r.run_id) FROM releases r JOIN feed f USING(digest);
ROLLBACK;
