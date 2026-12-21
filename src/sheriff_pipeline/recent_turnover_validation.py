"""Evaluate subsequent inventory substitutions with the same sales at each historical cutoff."""

from pathlib import Path

import duckdb


def validate_substitutions(release: Path, cache: Path, output: Path) -> None:
    """Export denominator and decile sensitivity for each candidate maximum date offset."""
    with duckdb.connect() as db:
        db.execute(
            "CREATE TABLE inventory AS SELECT * FROM read_parquet(?)",
            [str(cache / "*.parquet")],
        )
        db.execute(
            "CREATE TABLE sales AS SELECT * FROM read_csv_auto(?) WHERE months=12 AND activity_score IS NOT NULL",
            [str(release / "annual.csv")],
        )
        db.execute("""CREATE TABLE compared AS WITH pairs AS (
            SELECT s.cutoff,s.level,s.code,d.days,s.turnover strict_rate,
            100.0*s.annual_sold/i.n estimated_rate,100.0*(i.n/s.inventory-1) inventory_change
            FROM sales s CROSS JOIN (VALUES (30),(60),(90),(180)) d(days)
            JOIN inventory i ON i.level=s.level AND i.code=s.code AND i.observed>s.cutoff
            AND i.observed-s.cutoff<=d.days AND i.n>=100
            QUALIFY row_number() OVER(PARTITION BY days,s.cutoff,s.level,s.code ORDER BY i.observed)=1
        ), ranks AS (
            SELECT *,count(*) OVER cohort peers,
            rank() OVER(cohort ORDER BY strict_rate)-1+(count(*) OVER(PARTITION BY days,cutoff,level,strict_rate)-1)/2.0 strict_mid,
            rank() OVER(cohort ORDER BY estimated_rate)-1+(count(*) OVER(PARTITION BY days,cutoff,level,estimated_rate)-1)/2.0 estimated_mid
            FROM pairs WINDOW cohort AS(PARTITION BY days,cutoff,level)
        ) SELECT *,least(10,1+floor(10*strict_mid/(peers-1))) strict_score,
        least(10,1+floor(10*estimated_mid/(peers-1))) estimated_score FROM ranks WHERE peers>=5""")
        db.execute(
            """COPY (SELECT days,count(*) area_periods,count(distinct cutoff) cutoffs,
          quantile_cont(abs(inventory_change),.95) p95_inventory_change_pct,
          max(abs(inventory_change)) max_inventory_change_pct,
          count(*) filter(where estimated_score<>strict_score) changed_deciles,
          max(abs(estimated_score-strict_score)) max_decile_change
          FROM compared GROUP BY days ORDER BY days) TO ? (HEADER,FORMAT CSV)""",
            [str(output)],
        )
