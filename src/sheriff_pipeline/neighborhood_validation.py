"""Retrospective calendar-year score validation using full assessment inventories."""

import csv
import json
import shutil
from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import duckdb

from sheriff_pipeline.assessments.csv_layout import file_hash
from sheriff_pipeline.neighborhood_score import Components, Policy, rank_peers
from sheriff_pipeline.transactions.county_projection import ProjectionManifest


def validate(
    db: duckdb.DuckDBPyConnection, year: int, sources: Path, matches: Path, output: Path
) -> None:
    """Compare full calendar years and estimate turnover with year-end residential inventory."""
    cutoff = date(year, 12, 31)
    candidates = [
        m
        for m in ProjectionManifest.model_validate_json(sources.read_bytes()).members
        if 0 <= (cutoff - date.fromisoformat(m.observed)).days <= 92
    ]
    if not candidates:
        raise ValueError(
            "No verified full residential inventory within 92 days of year end"
        )
    source = max(candidates, key=lambda m: m.observed)
    if file_hash(source.archive_path) != source.archive_sha256:
        raise ValueError("Inventory archive mismatch")
    with TemporaryDirectory() as temp:
        inventory = Path(temp) / "inventory.csv"
        with (
            ZipFile(source.archive_path) as archive,
            archive.open(source.member) as src,
            inventory.open("wb") as dst,
        ):
            shutil.copyfileobj(src, dst)
        if file_hash(inventory) != source.sha256:
            raise ValueError("Inventory member mismatch")
        db.execute(
            """CREATE TEMP TABLE inventory AS SELECT PARID FROM read_csv(?,all_varchar=true)
          GROUP BY PARID HAVING bool_and(coalesce(CLASS='R',false))""",
            [str(inventory)],
        )
    db.execute(
        """CREATE TEMP TABLE denominators AS WITH unique_points AS (
        SELECT DISTINCT * FROM read_csv(?,all_varchar=true) QUALIFY count(*) OVER(PARTITION BY parcel_id)=1
        ), assignments AS (SELECT a.* FROM inventory i JOIN unique_points p ON p.parcel_id=i.PARID,
        LATERAL (VALUES ('municipality',municipality),('neighborhood',neighborhood),('tract',tract),('zcta',zcta)) a(level,code)
        WHERE county='42003' AND regexp_full_match(code,'[0-9]+'))
        SELECT level,code,count(*) inventory FROM assignments GROUP BY 1,2""",
        [str(matches)],
    )
    db.execute("""CREATE TEMP TABLE annual AS SELECT level,code,sale_year::int yr,
        count(*) sales,count(distinct parcel_key) parcels,median(price) price,median(price/nullif(sqft,0)) ppsf,
        count(sqft) area_sample,count(*) FILTER(WHERE ends_with(sale_quarter,'Q4')) fourth
        FROM sales,LATERAL (VALUES ('municipality',muni_id),('neighborhood',neighborhood),('tract',tract),('zcta',zcta)) a(level,code)
        WHERE code IS NOT NULL GROUP BY 1,2,3""")
    results = db.execute(
        """SELECT d.level,d.code,d.inventory,c.sales,p.sales,c.parcels,c.area_sample,p.area_sample,
        c.parcels::decimal/d.inventory,c.sales::decimal/nullif(p.sales,0)-1,c.price/nullif(p.price,0)-1,
        c.ppsf/nullif(p.ppsf,0)-1,c.fourth::decimal/nullif(p.fourth,0)-1
        FROM denominators d LEFT JOIN annual c ON c.level=d.level AND c.code=d.code AND c.yr=?
        LEFT JOIN annual p ON p.level=d.level AND p.code=d.code AND p.yr=?
        ORDER BY d.level,d.code""",
        [year, year - 1],
    ).fetchall()
    groups: dict[str, dict[str, tuple[int, int, Components | None]]] = defaultdict(dict)
    for level, code, total, recent, prior, parcels, n_area, p_area, *values in results:
        comp = None
        if (
            total >= 100
            and parcels
            and parcels <= total
            and min(n_area or 0, p_area or 0) >= 20
            and all(v is not None for v in values)
        ):
            comp = Components(*(Decimal(str(v)) for v in values))
        groups[level][code] = (recent or 0, prior or 0, comp)
    report: dict[str, object] = {}
    with output.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(
            [
                "level",
                "code",
                "year",
                "current_sales",
                "prior_sales",
                "score",
                "classification",
                "turnover",
                "volume_growth",
                "price_change",
                "ppsf_change",
                "momentum",
                "turnover_rank",
                "volume_rank",
                "price_rank",
                "ppsf_rank",
                "momentum_rank",
            ]
        )
        for level, peers in groups.items():
            scores = rank_peers(peers)
            report[level] = {
                "evaluated": len(peers),
                "distribution": dict(
                    Counter(
                        str(s.value) if s else "insufficient" for s in scores.values()
                    )
                ),
                "threshold_sensitivity": {
                    str(t): sum(
                        s is not None
                        for s in rank_peers(peers, Policy(minimum_sales=t)).values()
                    )
                    for t in (10, 20, 30, 50)
                },
                "equal_weight_changes": sum(
                    s is not None and alt is not None and s.value != alt.value
                    for s, alt in zip(
                        scores.values(),
                        rank_peers(
                            peers, Policy(weights=(20, 20, 20, 20, 20))
                        ).values(),
                        strict=True,
                    )
                ),
            }
            for code, (recent, prior, comp) in peers.items():
                score = scores[code]
                writer.writerow(
                    [
                        level,
                        code,
                        year,
                        recent,
                        prior,
                        score.value if score else None,
                        score.classification if score else "Insufficient Data",
                        *(comp.values() if comp else (None,) * 5),
                        *(score.percentiles if score else (None,) * 5),
                    ]
                )
    output.with_suffix(".json").write_text(
        json.dumps(
            {
                "year": year,
                "inventory_source": source.sha256,
                "inventory_observed": source.observed,
                "retrospective": True,
                "results": report,
            },
            indent=2,
        )
    )
