BEGIN;
CREATE VIEW sheriff_sale_public.rolling_market_history AS
SELECT s.level geography,s.code area_id,s.cutoff reporting_end,s.months window_months,
 r.created_at refreshed_at,r.method score_version,
 (s.evidence->>'inventory')::integer residential_inventory,(s.evidence->>'inventory_date')::date inventory_observed,
 (s.evidence->>'latest_inventory')::integer latest_inventory,(s.evidence->>'latest_inventory_date')::date latest_inventory_observed,
 (s.evidence->>'turnover')::numeric residential_turnover,
 (s.evidence->>'transactions')::int rolling_transactions,(s.evidence->>'properties_sold')::int distinct_sold,
 (s.evidence->>'area_sample')::int ppsf_sample,
 CASE WHEN (s.evidence->>'transactions')::int>=5 THEN (s.evidence->>'median_price')::numeric END rolling_median_price,
 CASE WHEN (s.evidence->>'area_sample')::int>=5 THEN (s.evidence->>'median_ppsf')::numeric END rolling_median_ppsf,
 (s.evidence->>'price_change')::numeric annual_price_change,(s.evidence->>'volume_change')::numeric volume_change,
 (s.evidence->>'change_3y')::numeric three_year_change,(s.evidence->>'change_5y')::numeric five_year_change,
 (s.evidence->>'consistency')::numeric sales_consistency,(s.evidence->>'activity_score')::int activity_score,
 coalesce(s.evidence->>'confidence','Insufficient Data') data_confidence,
 CASE WHEN (s.evidence->>'activity_score')::int>=9 THEN 'Very High Activity'
 WHEN (s.evidence->>'activity_score')::int>=7 THEN 'High Activity'
 WHEN (s.evidence->>'activity_score')::int>=5 THEN 'Moderate Activity'
 WHEN (s.evidence->>'activity_score')::int>=3 THEN 'Low Activity'
 WHEN (s.evidence->>'activity_score')::int>=1 THEN 'Very Low Activity' ELSE 'Insufficient Data' END activity_class,
 s.cutoff=r.cutoff is_current
FROM sheriff_sale_platform.rolling_market_metrics s JOIN sheriff_sale_platform.rolling_market_runs r ON r.id=s.run_id
WHERE r.id=(SELECT id FROM sheriff_sale_platform.rolling_market_runs ORDER BY cutoff DESC,id DESC LIMIT 1);

CREATE MATERIALIZED VIEW sheriff_sale_public.rolling_market_current AS
WITH active AS (
 SELECT level,code,count(*)::int n FROM sheriff_sale_public.occurrences l
 JOIN sheriff_sale_public.market_parcel_areas a USING(county_parid),
 LATERAL (VALUES ('municipality',a.municipality),('tract',a.tract),('zcta',a.zcta),('neighborhood',a.neighborhood),('county','42003')) g(level,code)
 WHERE l.auction_date>=(now() AT TIME ZONE 'America/New_York')::date AND l.document_type='LISTINGS' AND l.status='ACTIVE'
 GROUP BY level,code)
SELECT h.*,coalesce(a.n,0) active_listings FROM sheriff_sale_public.rolling_market_history h
LEFT JOIN active a ON a.level=h.geography AND a.code=h.area_id WHERE h.is_current AND h.window_months=12;
CREATE UNIQUE INDEX rolling_market_current_id ON sheriff_sale_public.rolling_market_current(geography,area_id);
CREATE VIEW sheriff_sale_public.rolling_market_listings AS
SELECT l.*,v.geography rolling_level,v.area_id rolling_area_id,v.reporting_end,v.window_months,v.refreshed_at,
 v.score_version,v.residential_inventory,v.inventory_observed,v.latest_inventory,v.latest_inventory_observed,
 v.residential_turnover,v.rolling_transactions,v.distinct_sold,v.ppsf_sample,v.rolling_median_price,v.rolling_median_ppsf,
 v.annual_price_change,v.volume_change,v.three_year_change,v.five_year_change,v.sales_consistency,v.activity_score,
 coalesce(v.data_confidence,'Insufficient Data') data_confidence,coalesce(v.activity_class,'Insufficient Data') activity_class,v.active_listings
FROM sheriff_sale_public.market_listings l LEFT JOIN sheriff_sale_public.market_parcel_areas a USING(county_parid)
LEFT JOIN sheriff_sale_public.rolling_market_current h ON h.geography='neighborhood' AND h.area_id=a.neighborhood AND h.rolling_transactions>=5
LEFT JOIN sheriff_sale_public.rolling_market_current m ON m.geography='municipality' AND m.area_id=a.municipality
LEFT JOIN sheriff_sale_public.rolling_market_current v ON v.geography=coalesce(h.geography,m.geography) AND v.area_id=coalesce(h.area_id,m.area_id);
COMMIT;
