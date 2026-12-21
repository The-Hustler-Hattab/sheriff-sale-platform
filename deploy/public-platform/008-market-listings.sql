BEGIN;
CREATE VIEW sheriff_sale_public.market_listings AS
WITH snapshot AS MATERIALIZED (
 SELECT s.* FROM sheriff_sale_public.market_quarterly_statistics s
 WHERE s.sale_quarter=(SELECT max(sale_quarter) FROM sheriff_sale_public.market_quarterly_statistics WHERE geography='county')
)
SELECT l.*,a.neighborhood AS neighborhood_code,a.tract AS census_tract,
 h.area_name AS neighborhood_name,coalesce(h.geography,m.geography) AS market_level,
 coalesce(h.area_id,m.area_id) AS market_area_id,coalesce(h.area_name,m.area_name) AS market_area_name,
 coalesce(h.sale_quarter,m.sale_quarter) AS market_period,
 coalesce(h.transactions,m.transactions) AS market_transactions,
 coalesce(h.median_price,m.median_price) AS market_median_price,
 CASE WHEN h.area_id IS NULL THEN m.median_ppsf ELSE h.median_ppsf END AS market_median_ppsf,
 coalesce(h.method,m.method) AS market_method
FROM sheriff_sale_public.legal_listings l LEFT JOIN sheriff_sale_public.market_parcel_areas a USING(county_parid)
LEFT JOIN snapshot h ON h.geography='neighborhood' AND h.area_id=a.neighborhood
LEFT JOIN snapshot m ON m.geography='municipality' AND m.area_id=a.municipality;
COMMIT;
