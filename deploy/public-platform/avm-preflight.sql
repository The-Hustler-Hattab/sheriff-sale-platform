-- Read-only for either publication. No candidate activation.
BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL search_path=sheriff_sale_public,pg_catalog;
SELECT current_database(),current_user,current_setting('transaction_read_only'),
       to_regclass('public.alembic_version'),to_regclass('avm_listings');
SELECT n.nspname,c.relname,c.relkind,pg_get_userbyid(c.relowner) AS owner,
 has_table_privilege(current_user,c.oid,'SELECT') AS can_read,
 has_table_privilege(current_user,c.oid,'INSERT') AS can_insert,
 has_table_privilege(current_user,c.oid,'UPDATE') AS can_update
 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
 WHERE n.nspname='sheriff_sale_public' AND c.relkind IN ('r','v','m')
 AND (c.relname LIKE 'benchmark_%' OR c.relname LIKE 'avm_%' OR c.relname='rolling_market_listings')
 ORDER BY c.relname;
SELECT count(*),count(DISTINCT listing_id),count(DISTINCT property_id),max(assessed_on)
 FROM rolling_market_listings;
SELECT model_version,count(*),count(DISTINCT property_id) FROM rolling_market_listings
 GROUP BY model_version;
ROLLBACK;
