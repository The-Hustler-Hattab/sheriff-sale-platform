"""Owner-only preparation of a reviewed release. Never included in the worker image."""

import argparse
import csv
import json
import os
from datetime import date
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Connection

from .bundle import PIN, REGISTRY, ROOT, VERSION, Scorer, sha

POINT = "bf6fcc73dfaa79be0718758ef9bd0f8b460de5d733295f6c76a5db7812c62f05"
DAY = date(2026, 12, 27)
DATA = ROOT.parent / "dataset-v3"


def inputs(directory: Path) -> tuple[bytes, bytes]:
    """Project only shadow attributes and eligible two-year market evidence."""
    manifest = json.loads((ROOT / "manifest.json").read_bytes())
    base = DATA / "base.parquet"
    if sha(base.read_bytes()) != manifest["inputs"]["base.parquet"]:
        raise ValueError("Base mismatch")
    subjects = directory / "subjects.parquet"
    sales = directory / "sales.parquet"
    with duckdb.connect() as d:
        d.execute("set threads=1")
        d.execute(
            "create view raw as select * from read_parquet('data/avm/dataset-v3/base.parquet')"
        )
        d.execute(
            """copy (select property_id,parcel_id,observed,sale_date,quality_reason,area,lot,bedrooms,full_baths,half_baths,rooms,stories,built,age,bath_eq,sqft_bed,bath_bed,building_lot,bed_density,age_band,size_band,assessment_days,fireplaces,garage,missing,subtype,style,exterior,roof,basement,grade,condition,cdu,hvac,latitude,longitude,downtown,grid,municipality,neighborhood,tract,zcta,school,district,zip,yr,mo,qtr,season_sin,season_cos
        from raw where cohort='shadow' order by property_id) to ? (format parquet)""",
            [str(subjects)],
        )
        d.execute(
            """copy (select event_id,property_id,parcel_id,sale_date,recorded,area,price,built,bedrooms,bath_eq,subtype,condition,longitude,latitude,municipality,tract,neighborhood
        from raw where event_id>0 and not sheriff and sale_date>=date '2026-12-27'-730 and sale_date<=recorded and recorded<date '2026-12-27' order by event_id) to ? (format parquet)""",
            [str(sales)],
        )
    return subjects.read_bytes(), sales.read_bytes()


def register(c: Connection, path: Path) -> None:
    """Register bytes only. This grants no permission to activate the model."""
    scorer = Scorer(path)
    scorer.smoke()
    c.execute(
        text(
            """insert into sheriff_sale_public.benchmark_models values(:version,:point,:metadata) on conflict do nothing"""
        ),
        dict(
            version=VERSION,
            point=POINT,
            metadata=json.dumps(
                dict(
                    package=PIN,
                    training_end=scorer.schema.training_end.isoformat(),
                    registry=REGISTRY,
                )
            ),
        ),
    )
    if not c.execute(
        text(
            """select 1 from sheriff_sale_public.benchmark_models where version=:v and artifact_digest=:p and metadata->>'package'=:h"""
        ),
        dict(v=VERSION, p=POINT, h=PIN),
    ).scalar_one_or_none():
        raise ValueError("Model registration conflict")


def approve(c: Connection, directory: Path) -> None:
    """Bind the reviewed evidence and independent reference cents to current identities."""
    registry = (ROOT / "registry.json").read_bytes()
    if sha(registry) != REGISTRY:
        raise ValueError("Registry mismatch")
    for name in ["manifest.json", "shadow.csv"]:
        if sha((ROOT / name).read_bytes()) != json.loads(registry)[name]:
            raise ValueError(name)
    subjects, sales = inputs(directory)
    digest = sha(sha256(subjects).digest() + sha256(sales).digest())
    source = c.exec_driver_sql(
        """select encode(sha256(convert_to(string_agg(sheriff_avm_private.identity_hash(l),'' order by listing_id),'UTF8')),'hex') from sheriff_sale_public.rolling_market_listings l"""
    ).scalar_one()
    if source != "0c1212363ae472f83c61ed7b7c4f2e7492fa6b3cbf3b924079d3f08557d10b5e":
        raise ValueError("Refresh inputs and obtain a new reviewed snapshot")
    c.exec_driver_sql(
        "insert into sheriff_avm_private.snapshots(digest,version,as_of,subjects,sales,expected) values(%s,%s,%s,%s,%s,2911) on conflict do nothing",
        (digest, VERSION, DAY, subjects, sales),
    )
    with (ROOT / "shadow.csv").open(encoding="utf8", newline="") as stream:
        rows = [
            dict(
                id=r["property_id"],
                p=r["estimate"] or None,
                l=r["lower"] or None,
                h=r["upper"] or None,
                reason=r["reason"] or None,
                q=r["evidence"],
                n=r["comp_count"] or None,
            )
            for r in csv.DictReader(stream)
        ]
    c.exec_driver_sql(
        """insert into sheriff_avm_private.approved_inputs
    select %s,i.property_id,i.source,sheriff_avm_private.prediction_hash(r.p,r.l,r.h,r.reason,r.q,r.n)
    from sheriff_avm_private.identities i join jsonb_to_recordset(%s::jsonb) r(id bigint,p numeric,l numeric,h numeric,reason text,q text,n integer) on r.id=i.property_id on conflict do nothing""",
        (digest, json.dumps(rows)),
    )
    if c.exec_driver_sql(
        "select count(*) from sheriff_avm_private.approved_inputs where digest=%s",
        (digest,),
    ).scalar_one() != len(rows):
        raise ValueError("Membership mismatch")
    c.exec_driver_sql(
        "insert into sheriff_avm_private.feed values(true,%s) on conflict(singleton) do update set digest=excluded.digest",
        (digest,),
    )
    print("Approved input digest", digest)


def main() -> None:
    """Require explicit destination and operation, with a separate production gate."""
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["register", "inputs"])
    parser.add_argument("bundle", type=Path)
    parser.add_argument("--authorize-llc", action="store_true")
    args = parser.parse_args()
    engine = create_engine(
        os.environ["AVM_OWNER_URL"],
        isolation_level="REPEATABLE READ",
        hide_parameters=True,
    )
    with engine.begin() as c, TemporaryDirectory() as tmp:
        name = c.exec_driver_sql("select current_database()").scalar_one()
        if name == "llc" and not args.authorize_llc:
            raise ValueError("Explicit production approval required")
        if name != "llc" and engine.url.host not in ("127.0.0.1", "localhost"):
            raise ValueError("Invalid target")
        c.exec_driver_sql("select pg_advisory_xact_lock(540021)")
        Scorer(args.bundle).smoke()
        if args.action == "register":
            register(c, args.bundle)
        else:
            approve(c, Path(tmp))


if __name__ == "__main__":
    main()
