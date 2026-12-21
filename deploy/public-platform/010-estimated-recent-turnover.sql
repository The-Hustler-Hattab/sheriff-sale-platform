BEGIN;
CREATE MATERIALIZED VIEW sheriff_sale_public.dashboard_market_current AS
WITH observed AS MATERIALIZED (
 SELECT DISTINCT geography,area_id,inventory_observed AS observed_on,residential_inventory n
 FROM sheriff_sale_public.rolling_market_history WHERE window_months=12 AND residential_inventory>0
), stable AS (
 SELECT a.geography,a.area_id FROM observed a JOIN observed b USING(geography,area_id)
 WHERE b.observed_on-a.observed_on BETWEEN 1 AND 90 GROUP BY a.geography,a.area_id
 HAVING count(*)>=3 AND max(abs(b.n::numeric/a.n-1))<=0.02
), candidates AS (
 SELECT s.*, (s.inventory_observed IS NULL AND s.latest_inventory_observed-s.reporting_end BETWEEN 1 AND 90
 AND EXISTS(SELECT FROM stable WHERE (stable.geography,stable.area_id)=(s.geography,s.area_id))
 AND s.latest_inventory>=100 AND s.distinct_sold BETWEEN 20 AND s.latest_inventory) AS use_later
 FROM sheriff_sale_public.rolling_market_current s
), rates AS (
 SELECT c.*,CASE WHEN use_later THEN 100.0*distinct_sold/latest_inventory ELSE residential_turnover END rate
 FROM candidates c
), peers AS (
 SELECT r.*,count(*) OVER w n,rank() OVER(w ORDER BY rate) pos,
 count(*) OVER(PARTITION BY geography,rate) ties FROM rates r
 WHERE geography<>'county' AND (use_later OR activity_score IS NOT NULL)
 AND EXISTS(SELECT FROM sheriff_sale_platform.rolling_market_metrics m WHERE m.run_id=(SELECT id FROM sheriff_sale_platform.rolling_market_runs ORDER BY cutoff DESC,id DESC LIMIT 1)
 AND m.level='county' AND m.months=12 AND m.cutoff=r.reporting_end AND (m.evidence->>'active_months')::int=12)
 WINDOW w AS (PARTITION BY geography)
), scored AS (
 SELECT r.*,CASE WHEN r.use_later AND p.n>=5 THEN least(10,1+floor(10*(p.pos-1+(p.ties-1)/2.0)/(p.n-1)))::int ELSE r.activity_score END score
 FROM rates r LEFT JOIN peers p USING(geography,area_id)
) SELECT c.geography,c.area_id,c.reporting_end,c.window_months,c.refreshed_at,
 CASE WHEN c.use_later THEN 'estimated_recent_turnover_v1' ELSE c.score_version END score_version,
 CASE WHEN c.use_later THEN c.latest_inventory ELSE c.residential_inventory END residential_inventory,
 CASE WHEN c.use_later THEN c.latest_inventory_observed ELSE c.inventory_observed END inventory_observed,
 c.latest_inventory,c.latest_inventory_observed,c.rate AS residential_turnover,
 c.rolling_transactions,c.distinct_sold,c.ppsf_sample,c.rolling_median_price,c.rolling_median_ppsf,c.annual_price_change,c.volume_change,c.three_year_change,c.five_year_change,c.sales_consistency,c.score activity_score,c.data_confidence,
 CASE WHEN score>=9 THEN 'Very High Activity' WHEN score>=7 THEN 'High Activity' WHEN score>=5 THEN 'Moderate Activity' WHEN score>=3 THEN 'Low Activity' WHEN score>=1 THEN 'Very Low Activity' ELSE 'Insufficient Data' END activity_class,c.is_current,c.active_listings,
 CASE WHEN c.use_later THEN 'Estimated' WHEN c.inventory_observed IS NOT NULL THEN 'Strict' ELSE 'Unavailable' END inventory_status,
 (CASE WHEN c.use_later THEN c.latest_inventory_observed ELSE c.inventory_observed END)-c.reporting_end inventory_offset_days,
 CASE WHEN c.use_later OR c.inventory_observed IS NOT NULL THEN 'Allegheny County Property Assessments (WPRDC)' END inventory_source FROM scored c;
CREATE UNIQUE INDEX dashboard_market_current_id ON sheriff_sale_public.dashboard_market_current(geography,area_id);
CREATE OR REPLACE VIEW sheriff_sale_public.rolling_market_listings AS
SELECT l.*,v.geography rolling_level,v.area_id rolling_area_id,v.reporting_end,v.window_months,v.refreshed_at,
 v.score_version,v.residential_inventory,v.inventory_observed,v.latest_inventory,v.latest_inventory_observed,
 v.residential_turnover,v.rolling_transactions,v.distinct_sold,v.ppsf_sample,v.rolling_median_price,v.rolling_median_ppsf,
 v.annual_price_change,v.volume_change,v.three_year_change,v.five_year_change,v.sales_consistency,v.activity_score,
 coalesce(v.data_confidence,'Insufficient Data') data_confidence,coalesce(v.activity_class,'Insufficient Data') activity_class,v.active_listings,v.inventory_status,v.inventory_offset_days,v.inventory_source
FROM sheriff_sale_public.market_listings l LEFT JOIN sheriff_sale_public.market_parcel_areas a USING(county_parid)
LEFT JOIN sheriff_sale_public.dashboard_market_current h ON h.geography='neighborhood' AND h.area_id=a.neighborhood AND h.rolling_transactions>=5
LEFT JOIN sheriff_sale_public.dashboard_market_current m ON m.geography='municipality' AND m.area_id=a.municipality
LEFT JOIN sheriff_sale_public.dashboard_market_current v ON v.geography=coalesce(h.geography,m.geography) AND v.area_id=coalesce(h.area_id,m.area_id);
COMMIT;
