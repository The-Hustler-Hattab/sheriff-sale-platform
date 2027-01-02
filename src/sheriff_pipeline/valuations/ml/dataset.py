"""Construct one deterministic Allegheny event and shadow population."""

import json
from pathlib import Path

import duckdb

from sheriff_pipeline.transactions.market_snapshot import write_json
from sheriff_pipeline.valuations.estimator import digest

from .archive import CURRENT, DERIVED, INVENTORY, ROOT, V11, verify

DATES = ("2022-07-01", "2023-07-01", "2024-07-01", "2025-07-01", "2026-01-01")
PHYSICAL = "area lot bedrooms full_baths half_baths rooms stories built age bath_eq sqft_bed bath_bed building_lot bed_density age_band size_band assessment_days fireplaces garage missing subtype style exterior roof basement grade condition cdu hvac".split()
GEO = "latitude longitude downtown grid municipality neighborhood tract zcta school district zip".split()
TIME = "yr mo qtr season_sin season_cos".split()
CATEGORICAL = set(
    "subtype style exterior roof basement grade condition cdu hvac grid municipality neighborhood tract zcta school district zip".split()
)
VALUES = ["land_value", "building_value", "total_value"]
PRIOR = ["prior_price", "prior_days"]
PROJECTION = ROOT / "projection-v2"
SNAPSHOT = ROOT / "evidence-v3"
GEOFILE = Path("data/reports/neighborhood/parcel-matches.csv")
POINTS = Path("data/parcel_centroids_2025_march.csv")


def files(c: duckdb.DuckDBPyConnection, archive: Path, snapshot: Path) -> None:
    """Validate frozen public membership and join only one-to-one county IDs."""
    snap = json.loads((snapshot / "snapshot.json").read_bytes())
    meta = json.loads((archive / "archive.json").read_bytes())
    geo = json.loads(GEOFILE.with_suffix(".json").read_bytes())
    verify(GEOFILE, geo["output"])
    verify(POINTS, geo["centroids"])
    verify(CURRENT, snap["assessment_source_documents"])
    for path, entries in [
        (snapshot, snap["files"]),
        (archive, meta["outputs"]),
        (V11, json.loads((V11 / "summary.json").read_bytes())["outputs"]),
        (INVENTORY, json.loads((INVENTORY / "manifest.json").read_bytes())["sha256"]),
    ]:
        for name, expected in entries.items():
            verify(path / name, expected)
    listing = DERIVED / "capstone-listings/listings.csv"
    verify(listing.with_name("manifest.json"), meta["inputs"]["listings"])
    verify(
        listing,
        json.loads(listing.with_name("manifest.json").read_bytes())["listings_sha256"],
    )
    for table, path in {
        "approved": INVENTORY / "approved.csv",
        "listed": listing,
        "reserved": snapshot / "reserved.csv",
        "occ": snapshot / "occurrences.csv",
        "ready": V11 / "countywide-residential-ready.csv",
        "prices": V11 / "countywide-events.csv",
        "targets": V11 / "sheriff-listing-targets.csv",
        "points": POINTS,
        "matches": GEOFILE,
    }.items():
        c.execute(
            f"create table {table} as select * from read_csv(?,header=true,all_varchar=true)",
            [str(path)],
        )
    for table, name in [
        ("keys", "keys.parquet"),
        ("history", "history*.parquet"),
        ("latest", "current.parquet"),
    ]:
        c.execute(
            f"create table {table} as select * from read_parquet(?)",
            [str(archive / name)],
        )
    if c.execute(
        "select count(distinct source_hash),min(source_hash) from keys"
    ).fetchone() != (1, snap["transaction_sources"]):
        raise ValueError("Transaction evidence requires revalidation")
    c.execute("""create table protected as select property_id,parcel_id from approved union select * from reserved
     union select property_id,parcel_id from occ where property_id is not null""")
    c.execute("""create table listings as select property_id,min(publication::date) as first_listing from
      (select property_id,publication from approved where document_type='LISTINGS' union all select property_id,publication from listed) group by 1""")
    c.execute("""create table locations as with pt as (select PIN,min(LAT::double) latitude,min(LONG::double) longitude
     from points group by PIN having count(*)=1 and min(COUNTY)='ALLEGHENY')
     select PIN,latitude,longitude,case when regexp_full_match(neighborhood,'[0-9]+') then neighborhood end neighborhood,
      case when regexp_full_match(tract,'[0-9]+') then tract end tract,
      case when regexp_full_match(zcta,'[0-9]+') then zcta end zcta
     from pt join matches on PIN=parcel_id where county='42003' and latitude between 40 and 41 and longitude between -81 and -79""")


def build(folder: Path, archive: Path = PROJECTION, snapshot: Path = SNAPSHOT) -> None:
    """Freeze partitions by parcel before fitting any statistics or estimators."""
    folder.mkdir(exist_ok=False, parents=True)
    snap = json.loads((snapshot / "snapshot.json").read_bytes())
    today = snap["captured"][:10]
    with duckdb.connect() as c:
        c.execute("set threads=4")
        files(c, archive, snapshot)
        c.execute("""create table sales as select k.*,r.nominal::decimal(16,2) price,r.hpi_price::decimal(16,2) adjusted,
          r.assessment_date::date observed,r.available_by::date retrieved,r.quality_reason,
          p.property_id is not null sheriff,coalesce(sale_date<l.first_listing,false) prelisting,h.* exclude(event_id)
          from keys k join history h using(event_id) join ready r using(transaction_key,parcel_key)
          left join protected p on k.property_id::varchar=p.property_id and k.parcel_id=p.parcel_id
          left join listings l on k.property_id::varchar=l.property_id""")
        check = c.execute("""select count(*),count(distinct event_id),count(distinct property_id),count(distinct parcel_id),
           countif(observed<>strptime(ASOFDATE,'%d-%b-%y') or observed>sale_date or recorded<sale_date
           or price<=1 or price is null or class<>'R' or coalesce(FINISHEDLIVINGAREA::int,0)<=0 or PARID<>parcel_id
           or (not sheriff and (property_id in (select property_id::bigint from protected) or parcel_id in (select parcel_id from protected))))
           from sales""").fetchone()
        if (
            check is None
            or check[0] != check[1]
            or check[0] != c.execute("select count(*) from ready").fetchall()[0][0]
            or check[2] != check[3]
            or check[4]
        ):
            raise ValueError(
                "Identity, availability, uniqueness or eligible market label failure"
            )
        c.execute("""create table live as select distinct property_id,parcel_id,assessed_on,living_area from occ
         where property_id is not null and parcels='1'""")
        c.execute(
            """create table shadow as select -s.property_id::bigint event_id,s.property_id::bigint property_id,s.parcel_id,
          ?::date sale_date,strptime(ASOFDATE,'%d-%b-%y')::date observed,?::date retrieved,true sheriff,
          case when PARID is null or assessed_on::date is distinct from observed or living_area::double is distinct from FINISHEDLIVINGAREA::double then 'source_mismatch'
          when class is distinct from 'R' then 'unsupported_class' when coalesce(FINISHEDLIVINGAREA::double,0)<=0 then 'invalid_area'
          when observed>sale_date or retrieved>sale_date then 'future' when observed<sale_date-interval '5 years' then 'stale'
          else 'ready' end quality_reason,a.* from live s left join latest a on s.parcel_id=a.PARID""",
            [
                today,
                json.loads(CURRENT.with_name("metadata.json").read_bytes())[
                    "retrieved_at"
                ][:10],
            ],
        )
        cases = " ".join(
            f"when sale_date < date '{date}' then {i}" for i, date in enumerate(DATES)
        )
        limits = " ".join(
            f"when era={i} then date '{date}'" for i, date in enumerate(DATES)
        )
        c.execute(f"""create table base as with unioned as (select * from sales union all by name select * from shadow),
          data as (select *,case {cases} else 5 end era,year(sale_date) yr,month(sale_date) mo,quarter(sale_date) qtr,
            FINISHEDLIVINGAREA::double area,try_cast(LOTAREA as double) lot,try_cast(FULLBATHS as int) full_baths,
            try_cast(HALFBATHS as int) half_baths,try_cast(YEARBLT as int) yb,try_cast(BEDROOMS as int) beds,
            sale_date-observed assessment_days,trim(MUNIDESC) municipality
            from unioned left join locations on PIN=parcel_id),
          stages as (select *,max(era) over(partition by property_id,event_id<0) last_era,
            case {limits} end era_end,case when yb between 1600 and yr then yb end built,
            case when beds>0 then beds end valid_beds,full_baths+half_baths*.5 bath_eq from data)
          select event_id,transaction_key,property_id,parcel_id,parcel_key,sale_date,recorded,observed,retrieved,quality_reason,
          source_hash,assessment_sources,price,adjusted,prelisting,sheriff,era,era_end,
          case when event_id<0 then 'shadow' when sheriff then 'external'
           when longitude < -80.18 then 'spatial' when era<>last_era then 'repeat_purge'
           when recorded>=era_end then 'delay_purge' when era=5 then 'test' when era=4 then 'calibration' else 'development' end cohort,
          area,if(lot>0,lot,null) lot,if(beds>=0,beds,null) bedrooms,full_baths,half_baths,
          try_cast(TOTALROOMS as int) rooms,try_cast(STORIES as double) stories,built,yr-built as age,bath_eq,
          area/valid_beds sqft_bed,bath_eq/valid_beds bath_bed,area/if(lot>0,lot,null) building_lot,
          beds*1000/nullif(area,0) bed_density,floor((yr-built)/20) age_band,floor(area/500) size_band,assessment_days,
          try_cast(FIREPLACES as int) fireplaces,try_cast(BSMTGARAGE as int) garage,
          (beds is null)::int+(bath_eq is null)::int+(yb is null)::int+(GRADE is null)::int+(CONDITION is null)::int+(latitude is null)::int missing,
          USECODE subtype,STYLE style,EXTERIORFINISH exterior,ROOF roof,BASEMENT basement,GRADE grade,CONDITION as condition,CDU cdu,HEATINGCOOLING hvac,
          latitude,longitude,sqrt(((latitude-40.441)*69.1)^2+((longitude+80.0)*52.6)^2) downtown,
          floor(latitude*100)::varchar||'_'||floor(longitude*100)::varchar grid,municipality,neighborhood,tract,zcta,SCHOOLCODE school,NEIGHCODE district,PROPERTYZIP zip,
          yr,mo,qtr,sin(mo*pi()/6) season_sin,cos(mo*pi()/6) season_cos,
          COUNTYLAND::double land_value,COUNTYBUILDING::double building_value,COUNTYTOTAL::double total_value
          from stages""")
        for table, order in [
            ("base", "event_id"),
            ("protected", "property_id"),
            ("occ", "listing_id"),
        ]:
            c.execute(
                f"COPY (SELECT * FROM {table} ORDER BY {order}) TO ? (FORMAT PARQUET)",
                [str(folder / f"{table}.parquet")],
            )
        queries = {
            "counts": "select cohort,era,count(*),count(distinct property_id),min(sale_date),max(sale_date) from base group by all order by all",
            "quality": "select quality_reason,count(*),countif(later_residential_proxy='true') from prices group by all",
            "ready": "select count(*),count(distinct parcel_id),countif(observed>=sale_date-interval '5 years'),countif(retrieved<sale_date),count(adjusted),countif(sheriff),countif(prelisting) from sales",
            "frozen_targets": "select count(*),countif(valuation_ready='true') from targets",
            "links": "select (select count(*) from protected), (select count(*) from listings),(select count(*) from reserved),(select count(*) from (select * from reserved except select property_id,parcel_id from approved)),(select count(*) from (select property_id,parcel_id from approved except select * from reserved))",
            "shadow": "select quality_reason,count(*) from shadow group by all",
            "occurrences": "select document_type,count(*),count(distinct property_id),countif(parcels::int>1),max(auction_date) from occ group by all",
            "development": "select yr,count(*),quantile_cont(price,[0,.25,.5,.75,.99,1]),quantile_cont(price/area,[0,.5,.99,1]),median(assessment_days),count(distinct municipality),count(distinct subtype),count(latitude) from base where cohort='development' group by yr order by yr",
        }
        write_json(
            folder / "audit.json",
            {
                "snapshot": snap,
                "projection": digest(archive / "archive.json"),
                "geography": digest(GEOFILE.with_suffix(".json")),
                **{k: c.execute(q).fetchall() for k, q in queries.items()},
            },
        )
