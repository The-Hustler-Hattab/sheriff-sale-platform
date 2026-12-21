"""Offline evaluation of rolling windows, rank stability and methodology choices."""

import csv
import json
from collections import defaultdict
from pathlib import Path

import duckdb


def evaluate(run: Path, v1_root: Path, destination: Path) -> None:
    """Compare exact year-separated endpoints and retain the 2020 holdout separately."""
    with duckdb.connect() as db:
        db.execute(
            "CREATE TABLE a AS SELECT * FROM read_csv_auto(?)",
            [str(run / "annual.csv")],
        )
        db.execute("""CREATE TABLE variants AS SELECT a.*,v.model,v.score FROM a,
            lateral(values ('turnover',activity_score),('composite',composite_score),
            ('equal_weights',CASE WHEN composite_score IS NOT NULL THEN least(10,1+floor(2*(turnover_rank+volume_rank+price_rank+ppsf_rank+consistency_rank))) END)) v(model,score)""")
        db.execute("""CREATE TABLE paired AS SELECT a.cutoff,a.level,a.months,a.model,a.code,a.score prior_score,
            b.score subsequent,b.turnover next_turnover,b.transactions next_sales,
            rank() over(partition by a.cutoff,a.level,a.months,a.model order by a.score)
            +(count(*) over(partition by a.cutoff,a.level,a.months,a.model,a.score)-1)/2.0 r1,
            rank() over(partition by a.cutoff,a.level,a.months,a.model order by b.score)
            +(count(*) over(partition by a.cutoff,a.level,a.months,a.model,b.score)-1)/2.0 r2,
            rank() over(partition by a.cutoff,a.level,a.months,a.model order by b.turnover)
            +(count(*) over(partition by a.cutoff,a.level,a.months,a.model,b.turnover)-1)/2.0 rt,
            rank() over(partition by a.cutoff,a.level,a.months,a.model order by b.transactions)
            +(count(*) over(partition by a.cutoff,a.level,a.months,a.model,b.transactions)-1)/2.0 rv
            FROM variants a JOIN variants b ON a.code=b.code AND a.level=b.level AND a.months=b.months
            AND a.model=b.model AND b.cutoff=last_day(a.cutoff+interval 1 year)
            WHERE a.score IS NOT NULL AND b.score IS NOT NULL""")
        queries = {
            "turnover_sensitivity": """WITH peers AS (
                SELECT *, quantile_cont(turnover,.05) OVER cohort lo,
                quantile_cont(turnover,.95) OVER cohort hi,
                sum(annual_sold) OVER cohort / sum(inventory) OVER cohort pooled_rate
                FROM a WHERE activity_score IS NOT NULL
                WINDOW cohort AS (PARTITION BY cutoff,months,level)
            ), alternatives AS (
                SELECT p.*,v.variant,v.value FROM peers p, lateral (VALUES
                ('clip_5_95',greatest(lo,least(hi,turnover))),
                ('pool_100_parcels',100*(annual_sold+100*pooled_rate)/(inventory+100))
                ) v(variant,value)
            ), ranked AS (
                SELECT *,rank() OVER(cohort ORDER BY value)-1+
                (count(*) OVER(PARTITION BY cutoff,months,level,variant,value)-1)/2.0 mid,
                count(*) OVER cohort n FROM alternatives
                WINDOW cohort AS (PARTITION BY cutoff,months,level,variant)
            ), scores AS (
                SELECT *,least(10,1+floor(10*mid/(n-1))) alternative_score FROM ranked
            ) SELECT cutoff,months,level,variant,count(*) peers,
                count(*) FILTER (WHERE activity_score<>alternative_score) scores_changed,
                max(abs(activity_score-alternative_score)) max_change
                FROM scores GROUP BY ALL ORDER BY 1,2,3,4""",
            "paired": "SELECT cutoff,level,months,model,count(*) peers,corr(r1,r2) spearman,avg(abs(prior_score-subsequent)) score_volatility,corr(r1,rt) subsequent_turnover_spearman,corr(r1,rv) subsequent_volume_spearman FROM paired GROUP BY ALL ORDER BY 1,2,3,4",
            "coverage": "SELECT cutoff,level,months,count(*) areas,count(activity_score) turnover_scores,count(composite_score) composite_scores,count(*) filter(where composite_score is not null and least(transactions,prior_sales,area_sample,prior_area_sample)>=30) composite_at_30,count(*) filter(where composite_score is not null and least(transactions,prior_sales,area_sample,prior_area_sample)>=50) composite_at_50 FROM a GROUP BY ALL ORDER BY 1,2,3",
            "components": "SELECT cutoff,level,months,min(volume_change) min_volume,max(volume_change) max_volume,max(abs(price_change)) max_price,max(abs(ppsf_change)) max_ppsf,min(consistency) min_consistency,max(consistency) max_consistency FROM a WHERE composite_score IS NOT NULL GROUP BY ALL ORDER BY 1,2,3",
            "weights": "SELECT cutoff,level,months,count(*) scored,count(*) FILTER(WHERE score<>composite_score) changed_equal FROM variants WHERE model='equal_weights' AND composite_score IS NOT NULL GROUP BY ALL ORDER BY 1,2,3",
        }
        report: dict[str, object] = {}
        for name, query in queries.items():
            result = db.execute(query)
            keys = [c[0] for c in result.description]
            report[name] = [
                dict(zip(keys, row, strict=True)) for row in result.fetchall()
            ]
        v1: dict[tuple[str, str], dict[str, float]] = defaultdict(dict)
        for year in (2019, 2020):
            with (v1_root / f"scores-{year}.csv").open(newline="") as stream:
                for row in csv.DictReader(stream):
                    if row["score"]:
                        v1[(row["level"], row["code"])][str(year)] = float(row["score"])
        db.execute("CREATE TABLE v1(level varchar,code varchar,y19 double,y20 double)")
        db.executemany(
            "INSERT INTO v1 VALUES (?,?,?,?)",
            [
                (level, code, values.get("2019"), values.get("2020"))
                for (level, code), values in v1.items()
            ],
        )
        result = db.execute("""WITH ranks AS (SELECT *,rank() OVER(PARTITION BY level ORDER BY y19)+(count(*) OVER(PARTITION BY level,y19)-1)/2.0 r1,
            rank() OVER(PARTITION BY level ORDER BY y20)+(count(*) OVER(PARTITION BY level,y20)-1)/2.0 r2
            FROM v1 WHERE y19 IS NOT NULL AND y20 IS NOT NULL)
            SELECT level,count(*),corr(r1,r2),avg(abs(y20-y19)) FROM ranks GROUP BY 1 ORDER BY 1""")
        report["v1_paired"] = [
            dict(
                zip(
                    ("level", "peers", "spearman", "score_volatility"), row, strict=True
                )
            )
            for row in result.fetchall()
        ]
        destination.write_text(
            json.dumps(report, indent=2, default=str).replace("NaN", "null")
        )
