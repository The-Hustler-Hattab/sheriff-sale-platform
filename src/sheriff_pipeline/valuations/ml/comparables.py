"""Spatial grid and recording-date constrained comparable sales."""

from pathlib import Path

import duckdb

from sheriff_pipeline.transactions.market_snapshot import write_json
from sheriff_pipeline.valuations.estimator import digest

from .archive import ROOT
from .dataset import DATES

DATA = ROOT / "dataset-v3"
MARKET = ["volume", "market_ppsf", "trend", "tract_ppsf", "hood_ppsf"]
COMPS = (
    "comp_n comp_median comp_ppsf comp_mean comp_sd comp_distance comp_days similarity comp_estimate available".split()
    + [f"nearest{i}" for i in (5, 10, 20)]
    + [f"radius{i}" for i in (25, 50, 100, 300)]
    + [f"window{i}" for i in (90, 180, 365, 730)]
)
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


def engineer(folder: Path = DATA) -> None:
    """Compute independent fold views and one fixed final view. Never use held labels."""
    out = folder / "features.parquet"
    if out.exists():
        raise FileExistsError(out)
    origins = " ".join(
        f"when era={i + 1} then date '{d}'" for i, d in enumerate(DATES[:3])
    )
    with duckdb.connect() as c:
        c.execute("set threads=6")
        c.execute("set memory_limit='5GB'")
        c.execute(
            """create table pool as select *,longitude*52.6 x,latitude*69.1 y,floor(x/3)::int gx,floor(y/3)::int gy
         from read_parquet(?)""",
            [str(folder / "base.parquet")],
        )
        c.execute(f"""create table subjects as select row_number() over(order by validation,event_id) rid,* from (
         select *,false as validation,if(cohort='development',sale_date,least(sale_date,date '{DATES[3]}')) cutoff
          from pool where cohort not like '%purge' and quality_reason='ready'
         union all select *,true as validation,case {origins} end cutoff from pool where cohort='development' and era between 1 and 3)""")
        total = int(c.fetchall()[0][0])
        for start in range(1, total + 1, 3000):
            c.execute(
                "create or replace temp table batch as select * from subjects where rid>=? and rid<?",
                [start, start + 3000],
            )
            neighbors(c)
            action = (
                "create table assembled as" if start == 1 else "insert into assembled"
            )
            c.execute(f"""{action} with priors as (
            select a.rid,arg_max(b.price,b.sale_date) prior_price,a.sale_date-max(b.sale_date) prior_days
             from batch a join pool b on a.property_id=b.property_id where b.cohort='development' and b.recorded<a.cutoff and b.sale_date<a.cutoff group by a.rid,a.sale_date)
            select a.* exclude(gx,gy,x,y),l.* exclude(rid,comp_n),coalesce(l.comp_n,0) comp_n,m.* exclude(rid),
            p.* exclude(rid),if(comp_n>=5,comp_ppsf,market_ppsf)*area comp_estimate,if(comp_n>=5,1,0) available
            from batch a left join local_sales l using(rid) left join market m using(rid) left join priors p using(rid)""")
            print(min(total, start + 2999), total, flush=True)
        c.execute(
            "copy (select * from assembled order by rid) to ? (format parquet)",
            [str(out)],
        )
    write_json(
        folder / "hashes.json",
        {p.name: digest(p) for p in sorted(folder.iterdir()) if p.is_file()},
    )
