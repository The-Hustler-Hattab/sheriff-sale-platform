-- Run after 0010_sheriff_sync, as the DBA/object owners, on PostgreSQL 17+.
-- Provision the dedicated LOGIN sheriff_sync separately using the cluster's secret manager.
BEGIN;
DO $guard$
BEGIN
 IF EXISTS(SELECT FROM pg_auth_members WHERE (member=to_regrole('sheriff_sync') OR (roleid=to_regrole('sheriff_sync') AND (inherit_option OR set_option)))) THEN
   RAISE EXCEPTION 'Use a dedicated worker identity without inherited roles or grantees';
 END IF;
END $guard$;
GRANT CONNECT, TEMP ON DATABASE llc TO sheriff_sync;
GRANT USAGE ON SCHEMA sheriff_sale_platform, sheriff_sale_public TO sheriff_sync;
GRANT SELECT ON sheriff_sale_platform.sheriff_alembic_version,
 sheriff_sale_platform.current_property_assessments,
 sheriff_sale_platform.assessment_source_documents TO sheriff_sync;
GRANT SELECT, INSERT, UPDATE ON sheriff_sale_platform.sheriff_http_validators,
 sheriff_sale_platform.sheriff_sync_reports TO sheriff_sync;
GRANT SELECT, INSERT, UPDATE ON sheriff_sale_platform.source_documents,
 sheriff_sale_platform.quarantine_records, sheriff_sale_platform.sale_property_parcels TO sheriff_sync;
GRANT SELECT, INSERT, UPDATE, DELETE ON sheriff_sale_platform.sale_records,
 sheriff_sale_platform.sale_properties TO sheriff_sync;
GRANT SELECT, INSERT ON sheriff_sale_platform.parcel_match_history,
 sheriff_sale_platform.sheriff_sync_publications TO sheriff_sync;
DO $grant$
DECLARE t text;
BEGIN
 FOREACH t IN ARRAY ARRAY['source_documents','sale_records','sale_properties','quarantine_records','sale_property_parcels','parcel_match_history'] LOOP
   EXECUTE format('GRANT USAGE ON SEQUENCE %s TO sheriff_sync',
     pg_get_serial_sequence(format('%I.%I','sheriff_sale_platform',t),'id'));
 END LOOP;
END $grant$;
GRANT SELECT ON sheriff_sale_public.listings,sheriff_sale_public.resolved_listings,
 sheriff_sale_public.legal_listings,sheriff_sale_public.rolling_market_listings,
 sheriff_sale_public.calendar,sheriff_sale_public.listing_market_areas TO sheriff_sync;
GRANT SELECT, MAINTAIN ON sheriff_sale_public.supplemental_postponements, sheriff_sale_public.occurrences,sheriff_sale_public.deeds,
 sheriff_sale_public.sale_notices,sheriff_sale_public.rolling_market_current,
 sheriff_sale_public.dashboard_market_current TO sheriff_sync;
COMMIT;
