"""Sequential context replay with the frozen feature schema."""

import duckdb

from .challenge import OUT
from .comparables import DATA, neighbors
from .study import log


def replay() -> None:
    """Recompute neighborhoods after each reporting embargo."""
    for cadence, delay in [("month", 0), *[("day", i) for i in (0, 7, 14, 30, 60)]]:
        dest = OUT / f"{cadence}{delay}.parquet"
        if dest.exists():
            continue
        with duckdb.connect() as c:
            c.execute("set threads=5;set memory_limit='4GB'")
            c.execute(
                """create table raw as select *,longitude*52.6 x,latitude*69.1 y,floor(x/3)::int gx,floor(y/3)::int gy from read_parquet(?)""",
                [str(DATA / "base.parquet")],
            )
            c.execute(
                """create table pool as select * replace('development' as cohort,recorded+?::int as recorded) from raw where event_id>0 and not sheriff and recorded>=sale_date""",
                [delay],
            )
            c.execute(
                f"""create table subjects as select *,row_number() over(order by event_id) rid,false as validation,date_trunc('{cadence}',sale_date)::date cutoff from raw where cohort in ('test','external') and quality_reason='ready'"""
            )
            n = int(c.fetchall()[0][0])
            for start in range(1, n + 1, 1600):
                c.execute(
                    "create or replace temp table batch as select * from subjects where rid>=? and rid<?",
                    [start, start + 1600],
                )
                neighbors(c)
                action = (
                    "create table result as" if start == 1 else "insert into result"
                )
                c.execute(f"""{action} select a.* exclude(gx,gy,x,y),l.* exclude(rid,comp_n),coalesce(l.comp_n,0) comp_n,m.* exclude(rid),
          if(l.comp_n>=5,l.comp_ppsf,m.market_ppsf)*area comp_estimate,if(l.comp_n>=5,1,0) available
          from batch a left join local_sales l using(rid) left join market m using(rid)""")
            temp = dest.with_suffix(".partial")
            c.execute("copy result to ? (format parquet)", [str(temp)])
            temp.replace(dest)
            log("replay", rows=n, delay=delay, cadence=cadence)
