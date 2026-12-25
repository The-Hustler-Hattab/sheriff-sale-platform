-- Optional operator rollback after suspending all Phase 1 jobs. Keep the
-- supplement and both newer caches for diagnosis. Run once as the publisher.
BEGIN;
SET LOCAL search_path=pg_catalog;
SET LOCAL lock_timeout='15s';
DO $rollback$
DECLARE listing_sql text := pg_get_viewdef('sheriff_sale_public.rolling_market_listings'::regclass);
BEGIN
 CREATE OR REPLACE VIEW sheriff_sale_public.legal_listings AS
 SELECT * FROM sheriff_sale_public.research_listings JOIN sheriff_sale_public.sale_notices USING(listing_id);
 ALTER MATERIALIZED VIEW sheriff_sale_public.dashboard_market_current RENAME TO dashboard_market_sync_retired;
 ALTER MATERIALIZED VIEW sheriff_sale_public.rolling_market_current RENAME TO rolling_market_sync_retired;
 ALTER MATERIALIZED VIEW sheriff_sale_public.dashboard_market_before_sync RENAME TO dashboard_market_current;
 ALTER MATERIALIZED VIEW sheriff_sale_public.rolling_market_before_sync RENAME TO rolling_market_current;
 REFRESH MATERIALIZED VIEW sheriff_sale_public.rolling_market_current;
 REFRESH MATERIALIZED VIEW sheriff_sale_public.dashboard_market_current;
 EXECUTE 'CREATE OR REPLACE VIEW sheriff_sale_public.rolling_market_listings AS ' || listing_sql;
END $rollback$;
COMMIT;
