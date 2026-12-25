-- Publisher/owner only. Apply once after 010, in one transaction. Existing
-- dashboard caches stay available for rollback. No historical metrics are recomputed.
BEGIN;
SET LOCAL search_path = pg_catalog;
SET LOCAL lock_timeout = '15s';
CREATE MATERIALIZED VIEW sheriff_sale_public.supplemental_postponements AS
WITH reports AS (
 SELECT r.sale_date,r.case_number,r.sale_number,r.postponed_to_date,r.sale_status_original,
        d.source_url,(r.legal->>'printed_on')::date printed_on,d.updated_at
 FROM sheriff_sale_platform.current_sale_records current_row
 JOIN sheriff_sale_platform.sale_records r ON r.id=current_row.id
 JOIN sheriff_sale_platform.source_documents d ON d.id=r.source_document_id
 WHERE d.document_type='POSTPONEMENTS' AND r.sale_status='POSTPONED'
 AND d.source_url ~* '^https://(www[.])?sheriffalleghenycounty[.]com/'
), ranked AS (
 SELECT *,dense_rank() OVER(PARTITION BY sale_date,case_number,sale_number
                            ORDER BY printed_on DESC NULLS LAST) rank FROM reports
)
SELECT sale_date,case_number,sale_number,min(postponed_to_date) continued_to,
       min(sale_status_original) outcome,min(source_url) source_url,
       min(printed_on) printed_on,max(updated_at) updated_at
FROM ranked WHERE rank=1 GROUP BY sale_date,case_number,sale_number
HAVING count(DISTINCT postponed_to_date)<=1 AND count(DISTINCT source_url)=1;
CREATE UNIQUE INDEX supplemental_postponements_case ON sheriff_sale_public.supplemental_postponements(sale_date,case_number,sale_number);

-- Preserve the installed allowlist, column order and types of the legal view.
DO $legal$
DECLARE cols text;
BEGIN
 SELECT string_agg(format('(%s)::%s AS %I',
 CASE a.attname
 WHEN 'status' THEN 'CASE WHEN p.source_url IS NULL THEN l.status ELSE ''POSTPONED'' END'
 WHEN 'continued_to' THEN 'CASE WHEN p.source_url IS NULL THEN l.continued_to ELSE p.continued_to END'
 WHEN 'outcome_url' THEN 'coalesce(p.source_url,l.outcome_url)'
 WHEN 'updated_at' THEN 'greatest(p.updated_at,l.updated_at)'
 WHEN 'auction_outcome' THEN 'coalesce(p.outcome,n.auction_outcome)'
 ELSE CASE WHEN a.attname<>'listing_id' AND EXISTS(SELECT FROM pg_attribute b
   WHERE b.attrelid='sheriff_sale_public.sale_notices'::regclass AND b.attname=a.attname)
   THEN format('n.%I',a.attname) ELSE format('l.%I',a.attname) END END,
 format_type(a.atttypid,a.atttypmod),a.attname),',' ORDER BY a.attnum)
 INTO cols FROM pg_attribute a WHERE a.attrelid='sheriff_sale_public.legal_listings'::regclass
 AND a.attnum>0 AND NOT a.attisdropped;
 EXECUTE 'CREATE OR REPLACE VIEW sheriff_sale_public.legal_listings AS SELECT ' || cols ||
 ' FROM sheriff_sale_public.research_listings l JOIN sheriff_sale_public.sale_notices n USING(listing_id)
 LEFT JOIN sheriff_sale_public.supplemental_postponements p
 ON (p.sale_date,p.sale_number,p.case_number)=(l.auction_date,l.sale_number,l.case_number)
 AND l.document_type=''LISTINGS'' AND l.status IN (''ACTIVE'',''POSTPONED'')
 AND l.outcome_url IS NULL AND CASE WHEN p.printed_on IS NOT NULL AND n.printed_on IS NOT NULL
   THEN p.printed_on>=n.printed_on ELSE p.updated_at>=l.updated_at END';
END $legal$;

-- Rebind the two small current-area caches. Their former definitions and data
-- remain in place. Reinstate existing SELECT grants on the replacement objects.
DO $market$
DECLARE dashboard text := pg_get_viewdef('sheriff_sale_public.dashboard_market_current'::regclass);
        listings text := pg_get_viewdef('sheriff_sale_public.rolling_market_listings'::regclass);
        g record;
BEGIN
 IF EXISTS (
   SELECT FROM pg_depend d JOIN pg_rewrite r ON r.oid=d.objid AND d.classid='pg_rewrite'::regclass
   WHERE d.refclassid='pg_class'::regclass AND r.ev_class<>d.refobjid AND
   ((d.refobjid='sheriff_sale_public.rolling_market_current'::regclass
     AND r.ev_class<>'sheriff_sale_public.dashboard_market_current'::regclass)
    OR (d.refobjid='sheriff_sale_public.dashboard_market_current'::regclass
     AND r.ev_class<>'sheriff_sale_public.rolling_market_listings'::regclass))
 ) THEN RAISE EXCEPTION 'Unrecognized downstream cache dependency; review before rebinding'; END IF;
 IF EXISTS (SELECT FROM pg_class c CROSS JOIN LATERAL aclexplode(c.relacl) acl
    WHERE c.oid IN ('sheriff_sale_public.rolling_market_current'::regclass,
                    'sheriff_sale_public.dashboard_market_current'::regclass)
    AND acl.grantee<>c.relowner AND acl.privilege_type<>'SELECT') THEN
   RAISE EXCEPTION 'Review custom cache privileges before rebinding';
 END IF;
 ALTER MATERIALIZED VIEW sheriff_sale_public.dashboard_market_current RENAME TO dashboard_market_before_sync;
 ALTER MATERIALIZED VIEW sheriff_sale_public.rolling_market_current RENAME TO rolling_market_before_sync;
 CREATE MATERIALIZED VIEW sheriff_sale_public.rolling_market_current AS
 WITH active AS (
   SELECT level,code,count(*)::int n FROM sheriff_sale_public.legal_listings l
   JOIN sheriff_sale_public.market_parcel_areas a USING(county_parid),
   LATERAL (VALUES ('municipality',a.municipality),('tract',a.tract),('zcta',a.zcta),
                   ('neighborhood',a.neighborhood),('county','42003')) g(level,code)
   WHERE l.auction_date>=(now() AT TIME ZONE 'America/New_York')::date
   AND l.document_type='LISTINGS' AND l.status='ACTIVE' GROUP BY level,code
 )
 SELECT h.*,coalesce(a.n,0) active_listings FROM sheriff_sale_public.rolling_market_history h
 LEFT JOIN active a ON a.level=h.geography AND a.code=h.area_id WHERE h.is_current AND h.window_months=12;
 CREATE UNIQUE INDEX sync_rolling_area_id ON sheriff_sale_public.rolling_market_current(geography,area_id);
 EXECUTE 'CREATE MATERIALIZED VIEW sheriff_sale_public.dashboard_market_current AS ' || dashboard;
 CREATE UNIQUE INDEX sync_dashboard_area_id ON sheriff_sale_public.dashboard_market_current(geography,area_id);
 EXECUTE 'CREATE OR REPLACE VIEW sheriff_sale_public.rolling_market_listings AS ' || listings;
 FOR g IN SELECT c.relname,acl.grantee,acl.is_grantable FROM pg_class c
   CROSS JOIN LATERAL aclexplode(c.relacl) acl
   WHERE c.relnamespace='sheriff_sale_public'::regnamespace
   AND c.relname IN ('dashboard_market_before_sync','rolling_market_before_sync')
   AND acl.privilege_type='SELECT' AND acl.grantee<>c.relowner LOOP
   EXECUTE format('GRANT SELECT ON sheriff_sale_public.%I TO %s %s',
     replace(g.relname,'before_sync','current'),
     CASE WHEN g.grantee=0 THEN 'PUBLIC' ELSE quote_ident(pg_get_userbyid(g.grantee)) END,
     CASE WHEN g.is_grantable THEN 'WITH GRANT OPTION' ELSE '' END);
 END LOOP;
END $market$;
COMMIT;
