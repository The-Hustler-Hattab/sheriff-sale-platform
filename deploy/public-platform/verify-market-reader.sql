-- Run on llc while logged in as sheriff_web, before switching PUBLIC_DATABASE_URL.
BEGIN READ ONLY;
DO $verify$
DECLARE rel regclass;
BEGIN
    IF current_database() <> 'llc' OR current_user <> 'sheriff_web' THEN
        RAISE EXCEPTION 'Connect to llc as sheriff_web first';
    END IF;
    IF has_database_privilege(current_user,current_database(),'CREATE')
       OR has_schema_privilege(current_user,'sheriff_sale_platform','USAGE')
       OR EXISTS (SELECT FROM pg_namespace WHERE nspname IN ('public','sheriff_sale_public','sheriff_sale_platform')
                  AND has_schema_privilege(current_user,oid,'CREATE'))
       OR EXISTS (SELECT FROM pg_roles WHERE pg_has_role(current_user,oid,'MEMBER')
                  AND (rolsuper OR rolcreaterole OR rolcreatedb OR rolbypassrls OR rolreplication))
       OR EXISTS (SELECT FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
                  WHERE n.nspname IN ('sheriff_sale_platform','sheriff_sale_public') AND c.relkind IN ('r','p','m','v')
                  AND (pg_has_role(current_user,c.relowner,'MEMBER')
                       OR has_table_privilege(current_user,c.oid,'INSERT,UPDATE,DELETE,TRUNCATE,TRIGGER')))
    THEN RAISE EXCEPTION 'Reader has elevated effective privileges'; END IF;
    FOREACH rel IN ARRAY ARRAY[
        'sheriff_sale_public.calendar'::regclass,'sheriff_sale_public.deeds'::regclass,
        'sheriff_sale_public.assessments'::regclass,'sheriff_sale_public.rolling_market_listings'::regclass,
        'sheriff_sale_public.dashboard_market_current'::regclass,'sheriff_sale_public.rolling_market_current'::regclass,
        'sheriff_sale_public.rolling_market_history'::regclass,'sheriff_sale_public.market_quarterly_statistics'::regclass,
        'sheriff_sale_public.listing_market_areas'::regclass]
    LOOP
        EXECUTE format('SELECT 1 FROM %s LIMIT 1',rel);
    END LOOP;
END $verify$;
COMMIT;
