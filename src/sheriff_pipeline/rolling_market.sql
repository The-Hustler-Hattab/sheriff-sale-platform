CREATE TABLE windows AS
SELECT cutoff,months,cutoff+INTERVAL 1 DAY AS until,
       (cutoff+INTERVAL 1 DAY)-months*INTERVAL 1 MONTH AS start_date
FROM periods CROSS JOIN (VALUES (12),(24),(36)) sizes(months);
CREATE TABLE grouped AS
WITH cohorts AS (
 SELECT w.cutoff,w.months,g.level,g.code,b.shift,s.sold,s.parcel_key,s.price,s.ppsf
 FROM windows w CROSS JOIN (SELECT DISTINCT level,code FROM geography) g
 CROSS JOIN (VALUES (0),(1),(3),(5)) b(shift)
 LEFT JOIN sales s ON s.level=g.level AND s.code=g.code
 AND s.sold>=w.start_date-(CASE WHEN shift=1 THEN w.months ELSE shift*12 END)*INTERVAL 1 MONTH
 AND s.sold<w.until-(CASE WHEN shift=1 THEN w.months ELSE shift*12 END)*INTERVAL 1 MONTH
 AND s.recorded<=w.cutoff+INTERVAL 60 DAY
)
SELECT cutoff,months,level,code,shift,count(sold) transactions,count(distinct parcel_key) properties_sold,
 count(ppsf) area_sample,median(price) median_price,median(ppsf) median_ppsf,
 count(distinct date_trunc('month',sold)) active_months,
 count(distinct case when sold>cutoff-interval 12 month then parcel_key end) annual_sold
FROM cohorts GROUP BY ALL;

CREATE TABLE regularity AS WITH monthly AS (
 SELECT w.cutoff,w.months,s.level,s.code,date_trunc('month',s.sold) sale_month,count(*) n
 FROM windows w JOIN sales s ON s.sold>=w.start_date AND s.sold<w.until AND s.recorded<=w.cutoff+INTERVAL 60 DAY
 GROUP BY ALL)
 SELECT cutoff,months,level,code,
 greatest(0,least(1,(1-sum(n*(n-1))/(sum(n)*(sum(n)-1)))/(1-1.0/months))) consistency
 FROM monthly GROUP BY cutoff,months,level,code HAVING sum(n)>=2;

CREATE TABLE measured AS
SELECT c.* EXCLUDE(shift),p.transactions prior_sales,p.area_sample prior_area_sample,
 i.n inventory,i.observed inventory_date,i.digest inventory_hash,
 latest.n latest_inventory,latest.observed latest_inventory_date,
 CASE WHEN c.annual_sold<=i.n THEN 100.0*c.annual_sold/nullif(i.n,0) END turnover,
 100.0*(c.transactions/nullif(p.transactions,0)-1) volume_change,
 CASE WHEN least(c.transactions,p.transactions)>=20 THEN 100*(c.median_price/nullif(p.median_price,0)-1) END price_change,
 CASE WHEN least(c.area_sample,p.area_sample)>=20 THEN 100*(c.median_ppsf/nullif(p.median_ppsf,0)-1) END ppsf_change,
 CASE WHEN least(c.transactions,t.transactions)>=20 THEN 100*(c.median_price/nullif(t.median_price,0)-1) END change_3y,
 CASE WHEN least(c.transactions,f.transactions)>=20 THEN 100*(c.median_price/nullif(f.median_price,0)-1) END change_5y,
 reg.consistency
FROM grouped c LEFT JOIN regularity reg USING(cutoff,months,level,code)
JOIN grouped p ON (c.cutoff,c.months,c.level,c.code)=(p.cutoff,p.months,p.level,p.code) AND p.shift=1
JOIN grouped t ON (c.cutoff,c.months,c.level,c.code)=(t.cutoff,t.months,t.level,t.code) AND t.shift=3
JOIN grouped f ON (c.cutoff,c.months,c.level,c.code)=(f.cutoff,f.months,f.level,f.code) AND f.shift=5
LEFT JOIN inventory i ON i.level=c.level AND i.code=c.code AND i.observed=(
 SELECT max(observed) FROM inventory WHERE observed BETWEEN c.cutoff-INTERVAL 92 DAY AND c.cutoff)
LEFT JOIN inventory latest ON latest.level=c.level AND latest.code=c.code AND latest.observed=(SELECT max(observed) FROM inventory)
WHERE c.shift=0;

CREATE TABLE ranked AS WITH ranks AS (
 SELECT cutoff,months,level,code,count(*) OVER peer peer_count,
 (rank() OVER (peer ORDER BY turnover)-1+(count(*) OVER (PARTITION BY cutoff,months,level,turnover)-1)/2.0) rt,
 (rank() OVER (peer ORDER BY volume_change)-1+(count(*) OVER (PARTITION BY cutoff,months,level,volume_change)-1)/2.0) rv,
 (rank() OVER (peer ORDER BY price_change)-1+(count(*) OVER (PARTITION BY cutoff,months,level,price_change)-1)/2.0) rp,
 (rank() OVER (peer ORDER BY ppsf_change)-1+(count(*) OVER (PARTITION BY cutoff,months,level,ppsf_change)-1)/2.0) rf,
 (rank() OVER (peer ORDER BY consistency)-1+(count(*) OVER (PARTITION BY cutoff,months,level,consistency)-1)/2.0) rc
 FROM measured m WHERE EXISTS(SELECT 1 FROM measured county WHERE county.level='county' AND county.cutoff=m.cutoff AND county.months=m.months AND county.active_months=m.months) AND level<>'county' AND turnover IS NOT NULL AND inventory>=100
 AND least(transactions,prior_sales,area_sample,prior_area_sample)>=20
 AND price_change IS NOT NULL AND ppsf_change IS NOT NULL
 WINDOW peer AS (PARTITION BY cutoff,months,level))
SELECT cutoff,months,level,code,rt/(peer_count-1) turnover_rank,rv/(peer_count-1) volume_rank,
rp/(peer_count-1) price_rank,rf/(peer_count-1) ppsf_rank,rc/(peer_count-1) consistency_rank,
least(10,1+floor(10*(getvariable('weight_turnover')::decimal/100*rt+getvariable('weight_volume')::decimal/100*rv+getvariable('weight_price')::decimal/100*rp+getvariable('weight_ppsf')::decimal/100*rf+getvariable('weight_consistency')::decimal/100*rc)/(peer_count-1)))::int composite_score
FROM ranks WHERE peer_count>=5;

CREATE TABLE published AS WITH benchmark AS (
 SELECT cutoff,months,level,code,count(*) OVER peer peers,
 (rank() OVER (peer ORDER BY turnover)-1+(count(*) OVER (PARTITION BY cutoff,months,level,turnover)-1)/2.0) midpoint
 FROM measured m WHERE EXISTS(SELECT 1 FROM measured county WHERE county.level='county' AND county.cutoff=m.cutoff AND county.months=12 AND county.active_months=12) AND level<>'county' AND inventory>=100 AND turnover IS NOT NULL AND annual_sold>=20
 WINDOW peer AS (PARTITION BY cutoff,months,level))
SELECT m.*,r.* EXCLUDE(cutoff,months,level,code),
 CASE WHEN b.peers>=5 THEN least(10,1+floor(10*midpoint/(peers-1)))::int END activity_score,
 CASE WHEN transactions<5 THEN 'Insufficient Data' WHEN inventory IS NULL OR transactions<20 OR active_months<months*.75
 THEN 'Limited' WHEN least(transactions,prior_sales,area_sample)>=60 AND active_months>=months*.9 THEN 'High' ELSE 'Moderate' END confidence
FROM measured m LEFT JOIN ranked r USING(cutoff,months,level,code)
LEFT JOIN benchmark b USING(cutoff,months,level,code);
