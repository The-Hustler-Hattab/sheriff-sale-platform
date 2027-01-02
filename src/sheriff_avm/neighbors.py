"""Recording-date constrained market features shared with the CPU worker."""

import duckdb

ELIGIBLE = """b.recorded<a.cutoff and b.recorded>=b.sale_date and b.sale_date<a.cutoff
 and b.sale_date>=a.cutoff-730 and b.price>1 and b.area>0 and not b.sheriff and b.cohort='development'
 and b.property_id<>a.property_id and b.parcel_id<>a.parcel_id"""


def neighbors(c: duckdb.DuckDBPyConnection) -> None:
    """Use indexed two-dimensional buckets then rank within three miles."""
    radii = ",".join(
        f"count(*) filter(d<={i / 100}) radius{i}" for i in (25, 50, 100, 300)
    )
    windows = ",".join(
        f"median(unit) filter(days<={i}) window{i}" for i in (90, 180, 365, 730)
    )
    nearest = ",".join(f"median(unit) filter(rn<={i}) nearest{i}" for i in (5, 10, 20))
    c.execute(f"""create or replace temp table local_sales as with pairs as (
     select a.rid,b.event_id, sqrt((a.x-b.x)^2+(a.y-b.y)^2) d,a.cutoff-b.sale_date as days,
      b.price::double amount,b.price/b.area unit,
      abs(ln(a.area/b.area))+coalesce(abs(a.built-b.built)/50,.5)+coalesce(abs(a.bedrooms-b.bedrooms)*.25,.25)
      +coalesce(abs(a.bath_eq-b.bath_eq)*.25,.25)+if(a.subtype=b.subtype,0,1)+if(a.condition=b.condition,0,.4) diff
     from batch a cross join range(-1,2) i(dx) cross join range(-1,2) j(dy)
     join pool b on a.gx+dx=b.gx and a.gy+dy=b.gy
     where {ELIGIBLE} and (a.x-b.x)^2+(a.y-b.y)^2<=9),
     ranked as (select *,1/(1+d+diff+days/365) sim,
       row_number() over(partition by rid order by d,event_id) rn,
       row_number() over(partition by rid order by d+diff+days/365,event_id) best from pairs)
     select rid,count(*) comp_n,median(amount) filter(best<=20) comp_median,median(unit) filter(best<=20) comp_ppsf,
      sum(amount*sim) filter(best<=20)/sum(sim) filter(best<=20) comp_mean,
      stddev_pop(amount) filter(best<=20) comp_sd,median(d) filter(best<=20) comp_distance,
      median(days) filter(best<=20) comp_days,avg(sim) filter(best<=20) similarity,
      {radii},{windows},{nearest} from ranked group by rid""")
    c.execute(f"""create or replace temp table market as
     select a.rid,count(*) volume,median(b.price/b.area) market_ppsf,
      median(b.price/b.area) filter(a.cutoff-b.sale_date<=365)/median(b.price/b.area) filter(a.cutoff-b.sale_date>365) trend,
      median(b.price/b.area) filter(a.tract=b.tract) tract_ppsf,
      median(b.price/b.area) filter(a.neighborhood=b.neighborhood) hood_ppsf
     from batch a join pool b on a.municipality=b.municipality where {ELIGIBLE} group by a.rid""")
