BEGIN;
CREATE VIEW sheriff_sale_public.market_quarterly_statistics AS
SELECT s.geography,s.area_id,s.area_name,s.sale_quarter,s.transactions,s.properties_sold,
       s.median_price,s.average_price,s.lower_quartile,s.upper_quartile,s.area_sample,
       s.median_area,s.median_ppsf,r.method,r.created_at
FROM sheriff_sale_platform.market_quarterly_statistics s
JOIN sheriff_sale_platform.market_statistic_runs r ON r.id=s.run_id
WHERE r.id=(SELECT max(id) FROM sheriff_sale_platform.market_statistic_runs)
AND s.transactions >= 5
AND s.sale_quarter < (SELECT max(sale_quarter) FROM sheriff_sale_platform.market_quarterly_statistics last_period WHERE last_period.run_id=r.id);
COMMIT;
