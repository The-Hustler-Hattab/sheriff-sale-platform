"""Independent sensitivity analysis of an archived county assessment file."""

from pathlib import Path

from duckdb import DuckDBPyConnection

from sheriff_pipeline.assessments.analysis import rows
from sheriff_pipeline.assessments.csv_layout import file_hash, inspect_layout


def historical_trial(c: DuckDBPyConnection, path: Path) -> dict[str, object]:
    """Measure previously witnessed residential area without extending its validity interval."""
    layout = inspect_layout(path, "none")
    c.execute(
        """CREATE TEMP TABLE trial AS SELECT PARID,try_strptime(ASOFDATE,'%d-%b-%y')::date observed,
       CLASS,try_cast(FINISHEDLIVINGAREA as int) sqft FROM read_csv(?,columns=?,header=true,auto_detect=false,strict_mode=false,parallel=false)""",
        [str(path), dict.fromkeys(layout.columns, "VARCHAR")],
    )
    stats = rows(
        c,
        """SELECT count(*) records,count(distinct parid) parcels,min(observed) earliest,max(observed) latest,
       count(*) filter(where class='R' AND sqft>0) residential_area_rows FROM trial""",
    )[0]
    stats.update(
        rows(
            c,
            """WITH usable AS (SELECT parid,min(observed) observed FROM trial GROUP BY parid HAVING count(*)=1 AND bool_and(class='R' AND sqft>0))
        SELECT count(*) county_sales_after_observation,count(*) filter(where sold<cutoff) pre_listing_sales,
        count(distinct l.parid) filter(where sold<cutoff) listed_parcels,
        median(sold-u.observed) filter(where sold<cutoff) median_age_days FROM linked l JOIN usable u USING(parid)
        WHERE decision='eligible' AND active AND sold>u.observed AND area_evidence='later area proxy'""",
        )[0]
    )
    return {**stats, "sha256": file_hash(path), "bytes": path.stat().st_size}
