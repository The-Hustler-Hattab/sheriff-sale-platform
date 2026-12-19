"""Exact parcel, dated area evidence and first-listing cohort comparisons."""

from pathlib import Path

from duckdb import DuckDBPyConnection

from sheriff_pipeline.assessments.analysis import rows
from sheriff_pipeline.transactions.analysis import export


def link(c: DuckDBPyConnection, evidence: Path, folder: Path) -> dict[str, object]:
    """Reduce each comparison table to its intended grain before joining events."""
    for name in ("observations", "identities", "listings"):
        c.execute(
            f"CREATE TABLE {name} AS SELECT * FROM read_csv(?,header=true,all_varchar=true)",
            [str(evidence / f"{name}.csv")],
        )
    c.execute("""CREATE TABLE cutoffs AS SELECT parid,
      min(least(coalesce(publication::date,sale_date::date),sale_date::date)) cutoff,
      min(sale_date::date) auction,
      arg_min(CASE WHEN publication::date<=sale_date::date THEN 'publication' ELSE 'auction proxy' END,
         least(coalesce(publication::date,sale_date::date),sale_date::date)) basis
      FROM listings WHERE document_type='LISTINGS' GROUP BY parid""")
    c.execute("""CREATE TABLE obs AS SELECT parid,observed::date obsdate, until_date::date valid_until,
      area::int sqft,class_code,left(source_modified_at,10)::date available,left(downloaded_at,10)::date retrieved,
      is_current::boolean current_source FROM observations""")
    if c.execute(
        "select 1 from obs group by parid,obsdate having count(*)>1 limit 1"
    ).fetchone():
        raise ValueError("Conflicting same-day assessment memberships require review.")
    c.execute("""CREATE TABLE linked AS WITH dated AS (
        SELECT e.*,d.obsdate FROM events e ASOF LEFT JOIN (SELECT DISTINCT obsdate FROM obs) d ON e.sold>=d.obsdate)
        SELECT e.*,i.active::boolean active,k.cutoff,k.auction,k.basis,
        a.sqft prior_sqft,a.obsdate observed,e.sold-a.obsdate age_days,
        a.available<e.sold public_before_sale,
        a.retrieved<e.sold retrieved_before_sale,
        CASE WHEN (a.valid_until IS NULL OR e.sold<a.valid_until) AND a.class_code='R' AND a.sqft>0 THEN 'prior residential area'
             WHEN cur.class_code='R' AND cur.sqft>0 AND cur.obsdate>e.sold THEN 'later area proxy'
             ELSE 'unusable or missing' END area_evidence
        FROM dated e LEFT JOIN identities i USING(parid) LEFT JOIN cutoffs k USING(parid)
        LEFT JOIN obs a ON a.parid=e.parid AND a.obsdate=e.obsdate
        LEFT JOIN obs cur ON cur.parid=e.parid AND cur.current_source""")
    if c.execute(
        "SELECT (SELECT count(*) FROM linked)<>(SELECT count(*) FROM events)"
    ).fetchone() == (True,):
        raise ValueError("Ambiguous source memberships multiply transaction rows.")
    c.execute("""CREATE TABLE latest_sales AS SELECT * FROM linked WHERE decision='eligible' AND active AND sold<cutoff
        QUALIFY dense_rank() OVER(PARTITION BY parid ORDER BY sold DESC)=1""")
    export(
        c,
        folder,
        "coverage",
        "SELECT CASE WHEN active THEN 'active' WHEN active=false THEN 'retired' ELSE 'unresolved' END identity_status,count(*) records,count(distinct parid) parcels FROM linked GROUP BY ALL",
    )
    export(
        c,
        folder,
        "timing",
        "SELECT basis,CASE WHEN sold<cutoff THEN 'before' WHEN sold=cutoff THEN 'same-day' ELSE 'after' END timing,count(*) sales,count(distinct parid) parcels,count(*) filter(where sold<auction) pre_auction FROM linked WHERE decision='eligible' AND cutoff IS NOT NULL GROUP BY ALL",
    )
    export(
        c,
        folder,
        "area",
        "SELECT area_evidence,count(*) sales,count(distinct parid) parcels,median(age_days) median_age_days,median(amount/nullif(prior_sqft,0)) filter(where area_evidence='prior residential area') nominal_median_price_per_sqft,count(*) filter(where public_before_sale AND area_evidence='prior residential area') public_before_sale FROM linked WHERE decision='eligible' AND active GROUP BY ALL",
    )
    export(
        c,
        folder,
        "sources",
        "SELECT source_id,observed,source_modified_at,published_at,downloaded_at,count(*) memberships FROM observations GROUP BY ALL",
    )
    export(
        c,
        folder,
        "cohorts",
        """SELECT scope,count(*) approved_occurrences,count(distinct sale_property_id) sheriff_property_rows,count(distinct parid) parcels,count(distinct parid) filter(where current_class_code='R') residential_parcels,count(distinct sale_property_id) filter(where current_class_code='R') residential_property_rows FROM (
      SELECT *,unnest(list_filter(['all stored',CASE WHEN published::boolean THEN 'published' END,CASE WHEN upcoming::boolean THEN 'upcoming' END,CASE WHEN document_type='LISTINGS' THEN 'documented listings' ELSE 'result document' END],x->x IS NOT NULL)) AS scope FROM listings) GROUP BY ALL""",
    )
    export(
        c,
        folder,
        "pre-listing-trends",
        """SELECT year(sold) sale_year,municipality,area_evidence,count(*) sales,
        count(distinct parid) parcels,median(amount) nominal_median FROM linked WHERE decision='eligible' AND active AND sold<cutoff
        GROUP BY ALL ORDER BY ALL""",
    )
    export(
        c,
        folder,
        "funnel-losses",
        """SELECT 'county' AS scope,decision,reason,count(*) records,count(distinct parid) parcels
        FROM linked WHERE decision<>'eligible' GROUP BY ALL UNION ALL
        SELECT 'sheriff',decision,reason,count(*),count(distinct parid) FROM linked WHERE cutoff IS NOT NULL AND decision<>'eligible' GROUP BY ALL""",
    )
    steps: list[tuple[str, str, str]] = [
        ("county", "01 source business rows", "true"),
        ("county", "02 eligible sales", "decision='eligible'"),
        ("county", "03 active canonical parcel", "decision='eligible' AND active"),
        ("sheriff", "01 listed parcel transaction rows", "cutoff IS NOT NULL"),
        (
            "sheriff",
            "02 eligible linked sales",
            "cutoff IS NOT NULL AND decision='eligible' AND active",
        ),
        (
            "sheriff",
            "03 pre-listing sales",
            "sold<cutoff AND decision='eligible' AND active",
        ),
    ]
    for scope, base in (
        ("county", "decision='eligible' AND active"),
        ("sheriff", "sold<cutoff AND decision='eligible' AND active"),
    ):
        for area in (
            "prior residential area",
            "later area proxy",
            "unusable or missing",
        ):
            steps.append((scope, area, f"{base} AND area_evidence='{area}'"))
    selects = [
        f"SELECT '{scope}' AS scope,'{stage}' stage,count(*) records,count(distinct parid) parcels FROM linked WHERE {condition}"
        for scope, stage, condition in steps
    ]
    selects.append(
        """SELECT 'sheriff','latest pre-listing / '||area_evidence,count(*),count(distinct parid) FROM (select * from latest_sales qualify count(*) over(partition by parid)=1) group by area_evidence"""
    )
    selects.append("""SELECT 'sheriff','latest qualifying strict sale',count(*),count(distinct parid)
        FROM (SELECT parid,sold FROM linked WHERE decision='eligible' AND active AND sold<cutoff AND area_evidence='prior residential area'
        GROUP BY parid,sold QUALIFY row_number() OVER(PARTITION BY parid ORDER BY sold DESC)=1 AND count(*)=1) latest""")
    export(
        c,
        folder,
        "document-evidence",
        """SELECT listed,result_seen,count(*) parcels FROM (SELECT parid,bool_or(document_type='LISTINGS') listed,bool_or(document_type='RESULTS') result_seen FROM listings GROUP BY parid) GROUP BY ALL""",
    )
    export(c, folder, "funnels", " UNION ALL ".join(selects))
    return rows(
        c,
        """SELECT (SELECT count(*) FROM identities) county_identities,
      (SELECT count(distinct parid) FROM listings) approved_parcels,(SELECT count(*) FROM cutoffs) listed_parcels,
      count(*) filter(where decision='eligible' AND active AND area_evidence='prior residential area') county_strict,
      count(*) filter(where decision='eligible' AND active AND area_evidence='later area proxy') county_proxy,
      count(*) filter(where decision='eligible' AND active AND sold<cutoff AND area_evidence='prior residential area') sheriff_strict,
      count(*) filter(where decision='eligible' AND active AND sold<cutoff AND area_evidence='later area proxy') sheriff_proxy,
      (select count(*) from (select parid from latest_sales group by parid having count(*)>1)) latest_date_tied_parcels FROM linked""",
    )[0]
