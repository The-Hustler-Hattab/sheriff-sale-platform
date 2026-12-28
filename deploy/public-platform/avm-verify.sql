-- Local owner verification, no write privileges required.
BEGIN READ ONLY;
SET LOCAL search_path=sheriff_sale_public,pg_catalog;
SELECT current_user,current_database(),current_setting('transaction_read_only');
SELECT u.id,u.version,u.validated,u.basis,u.method,u.evaluation,
 count(*) members,count(distinct m.property_id) properties,count(r.point) predictions
 FROM benchmark_channel c JOIN benchmark_runs u ON c.run_id=u.id
 JOIN benchmark_members m ON m.run_id=u.id JOIN benchmark_results r USING(fingerprint,property_id)
 GROUP BY u.id;
SELECT reason,count(*) FROM benchmark_results GROUP BY reason;
SELECT count(*),count(distinct listing_id),count(distinct property_id),
 count(distinct property_id) filter(where estimate is not null),
 count(distinct property_id) filter(where estimate is not null and auction_date>=current_date),
 count(distinct property_id) filter(where estimate is not null and auction_date>=current_date and document_type='LISTINGS')
 FROM avm_listings;
SELECT count(*) FILTER (WHERE estimate IS NOT NULL AND
 (estimate_channel IS DISTINCT FROM 'experimental' OR lower_bound IS NULL OR upper_bound IS NULL
 OR estimate NOT BETWEEN lower_bound AND upper_bound OR evidence_quality IS NULL OR comp_count IS NULL)) invalid,
 count(*) FILTER (WHERE estimate IS NULL AND estimate_reason IS NULL) unexplained FROM avm_listings;
SELECT has_table_privilege('avm_reader','avm_listings','SELECT') reader,
 has_schema_privilege('avm_reader','sheriff_sale_public','CREATE') creator,
 has_table_privilege('avm_reader','benchmark_channel','UPDATE') publisher,
 (SELECT rolconfig FROM pg_roles WHERE rolname='avm_reader') AS settings;
SELECT table_name,count(*) FROM information_schema.columns WHERE table_schema='sheriff_sale_public'
 AND table_name IN ('avm_listings','avm_current','avm_evidence') GROUP BY table_name;
SELECT md5(pg_get_viewdef('avm_listings'::regclass,true)) definition_id;
ROLLBACK;
