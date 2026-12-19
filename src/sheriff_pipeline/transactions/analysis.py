"""Disk-backed transaction profiling and conservative deed attribution."""

import csv
from pathlib import Path

from duckdb import DuckDBPyConnection

from sheriff_pipeline.assessments.analysis import identifier, rows
from sheriff_pipeline.assessments.csv_layout import inspect_layout
from sheriff_pipeline.transactions.fields import REQUIRED


def import_csv(c: DuckDBPyConnection, path: Path, table: str) -> list[str]:
    """Preserve text values and validate every logical row width independently."""
    layout = inspect_layout(path, "none")
    if missing := REQUIRED - set(layout.columns):
        raise ValueError(f"Missing sales fields: {sorted(missing)}")
    with path.open(encoding=layout.encoding, newline="") as source:
        reader = csv.reader(source, delimiter=layout.delimiter)
        next(reader)
        count = 0
        for count, row in enumerate(reader, 1):
            if len(row) != len(layout.columns):
                raise ValueError(f"Wrong field count at sales record {count}.")
    c.execute(
        f"""CREATE TABLE {identifier(table)} AS SELECT * FROM read_csv(?,columns=?,header=true,auto_detect=false,delim=?,parallel=false,strict_mode=false)""",
        [str(path), dict.fromkeys(layout.columns, "VARCHAR"), layout.delimiter],
    )
    if not count or c.execute(
        f"select count(*) from {identifier(table)}"
    ).fetchone() != (count,):
        raise ValueError("CSV count reconciliation failed.")
    return layout.columns


def prepare(c: DuckDBPyConnection, columns: list[str]) -> None:
    """Group evidence across the entire release before filtering or attributing prices."""
    business = ", ".join(identifier(x) for x in columns if x != "_id")
    muni = "trim(MUNIDESC)" if "MUNIDESC" in columns else "NULL::VARCHAR"
    instr = "trim(INSTRTYP)" if "INSTRTYP" in columns else "NULL::VARCHAR"
    c.execute(f"""CREATE TABLE facts AS SELECT trim(PARID) parid,try_strptime(trim(SALEDATE),'%Y-%m-%d')::date sold,
        try_strptime(trim(RECORDDATE),'%Y-%m-%d')::date recorded,try_cast(PRICE as decimal(18,2)) amount,
        nullif(trim(DEEDBOOK),'') book,nullif(trim(DEEDPAGE),'') page,trim(SALECODE) code,trim(SALEDESC) description,
        {instr} instrument,{muni} municipality FROM (SELECT DISTINCT {business} FROM raw)""")
    c.execute("""CREATE TABLE deeds AS SELECT book,page,count(*) n,count(distinct parid) parcels,
        count(distinct sold) dates,count(distinct amount) prices,
        CASE WHEN count(amount)=count(*) AND count(distinct amount)=1 AND count(distinct sold)=1 THEN min(amount) END consideration
        FROM facts WHERE book IS NOT NULL AND page IS NOT NULL GROUP BY ALL""")
    c.execute("""CREATE TABLE events AS WITH flags AS (SELECT f.*, d.n,d.parcels,
        list_filter([
        CASE WHEN parcels>1 OR code='H' OR description='MULTI-PARCEL SALE' THEN 'bundle' END,
        CASE WHEN instrument='CO' OR code='99' THEN 'corrective instrument' END,
        CASE WHEN description='SHERIFF SALE' OR instrument IN ('SD','SH') THEN 'sheriff' END,
        CASE WHEN description='LOVE AND AFFECTION SALE' THEN 'related party' END,
        CASE WHEN instrument IN ('TS','CR') OR description IN ('CITY TREASURER SALE','COURT ORDERED SALE','SALE OF PREVIOUS FORECLOSURE - INVALID','SHORT SALE - INVALID') THEN 'distressed' END,
        CASE WHEN amount IS NULL OR amount<=0 THEN 'invalid or zero price' END,
        CASE WHEN amount>0 AND amount<=1 THEN 'nominal consideration' END,
        CASE WHEN sold IS NULL OR recorded IS NULL OR recorded<sold THEN 'date issue' END,
        CASE WHEN nullif(parid,'') IS NULL THEN 'missing parcel' END,
        CASE WHEN book IS NULL OR page IS NULL OR try_cast(book AS bigint)=0 OR try_cast(page AS bigint)=0 THEN 'missing or placeholder deed' END,
        CASE WHEN n>1 AND parcels<=1 THEN 'conflicting or repeated reference' END,
        CASE WHEN code IS DISTINCT FROM '0' OR description IS DISTINCT FROM 'VALID SALE' THEN 'unverified market classification' END
        ],x->x IS NOT NULL) reasons
        FROM facts f LEFT JOIN deeds d USING(book,page))
        SELECT *,coalesce(reasons[1],'county valid single-parcel deed') reason,
        CASE WHEN len(reasons)=0 THEN 'eligible'
             WHEN list_has_any(reasons,['bundle','corrective instrument','sheriff','related party','distressed','invalid or zero price'])
               OR description LIKE '%INVALID%' THEN 'excluded' ELSE 'needs-review' END decision FROM flags""")


REPORTS = {
    "duplication": """SELECT (SELECT count(*) FROM raw)-(SELECT count(*) FROM facts) exact_business_duplicates,
       count(*) filter(where book is null or page is null) missing_references,
       (select count(*) from deeds where dates>1 or prices>1) conflicting_references,
       (select count(*) from deeds where parcels>1) shared_references,
       count(*) filter(where parcels>1 and code is distinct from 'H') shared_rows_without_h FROM events""",
    "ranges": """SELECT min(amount) minimum_amount,max(amount) maximum_amount,count(*) filter(where amount=0) zero_prices,
       count(*) filter(where amount<0) negative_prices,count(*) filter(where amount is null) missing_invalid_prices,
       count(*) filter(where sold is null) missing_invalid_sale_dates,count(*) filter(where recorded is null) missing_invalid_record_dates,
       count(*) filter(where recorded<sold) negative_recording_lags,median(recorded-sold) median_recording_lag_days FROM events""",
    "codes": "SELECT code,description,decision,count(*) records FROM events GROUP BY ALL ORDER BY records DESC",
    "decisions": "SELECT year(sold) sale_year,municipality,decision,reason,count(*) records,count(distinct parid) parcels FROM events GROUP BY ALL ORDER BY ALL",
    "trends": "SELECT year(sold) sale_year,municipality, count(*) sales,median(amount) nominal_median FROM events WHERE decision='eligible' GROUP BY GROUPING SETS ((sale_year,municipality),(sale_year)) ORDER BY ALL",
    "deeds": "SELECT parcels,dates,prices,count(*) deed_references,sum(consideration) consideration_once FROM deeds GROUP BY ALL ORDER BY ALL",
    "years": "SELECT year(sold) sale_year,min(sold) earliest,max(sold) latest,count(*) records,count(distinct parid) parcels,count(*) filter(where decision='eligible') eligible FROM events GROUP BY ALL ORDER BY 1",
    "quality": "SELECT flag,count(*) records FROM (SELECT unnest(reasons) flag FROM events) GROUP BY ALL ORDER BY records DESC",
    "months": "SELECT date_trunc('month',sold)::date AS sale_month,count(*) records FROM events GROUP BY ALL ORDER BY 1",
    "repeat-sales": "SELECT n eligible_sales,count(*) parcels FROM (SELECT parid,count(*) n FROM events WHERE decision='eligible' GROUP BY parid) GROUP BY n ORDER BY n",
}


def profile(
    c: DuckDBPyConnection, columns: list[str], folder: Path
) -> dict[str, object]:
    """Write aggregate profiles and report denominators at their native grains."""
    for name, sql in REPORTS.items():
        export(c, folder, name, sql)
    field_rows = []
    for col in columns:
        q = identifier(col)
        field_rows.extend(
            rows(
                c,
                f"""SELECT ? AS field,count(*) filter(where nullif(trim({q}),'') is null) missing,count(distinct {q}) distinct_values,min(length({q})) shortest_text,max(length({q})) longest_text FROM raw""",
                [col],
            )
        )
    with (folder / "fields.csv").open("w", newline="", encoding="utf-8") as out:
        writer = csv.DictWriter(out, fieldnames=field_rows[0].keys())
        writer.writeheader()
        writer.writerows(field_rows)
    for col in (
        "MUNICODE",
        "SCHOOLCODE",
        "INSTRTYP",
        "PROPERTYCITY",
        "PROPERTYZIP",
        "MUNIDESC",
        "SCHOOLDESC",
        "INSTRTYPDESC",
        "PROPERTYSTATE",
        "PROPERTYADDRESSDIR",
        "PROPERTYADDRESSSUF",
        "PROPERTYUNITDESC",
    ):
        if col in columns:
            q = identifier(col)
            export(
                c,
                folder,
                col,
                f"SELECT {q} category,count(*) records FROM raw GROUP BY ALL ORDER BY records DESC",
            )
    return rows(
        c,
        """SELECT (select count(*) from raw) raw_rows,count(*) distinct_business_rows,
       (select count(*) from deeds) referenced_deeds,count(distinct parid) parcels,
       min(sold) earliest,max(sold) latest,
       count(*) filter(where decision='eligible') eligible,count(*) filter(where decision='excluded') excluded,
       count(*) filter(where decision='needs-review') needs_review,
       (select count(*) from deeds where parcels>1) multi_parcel_references FROM events""",
    )[0]


def export(c: DuckDBPyConnection, folder: Path, name: str, query: str) -> None:
    """Stream an aggregate query to a local CSV with column headers."""
    c.execute(f"COPY ({query}) TO ? (HEADER,FORMAT CSV)", [str(folder / f"{name}.csv")])
