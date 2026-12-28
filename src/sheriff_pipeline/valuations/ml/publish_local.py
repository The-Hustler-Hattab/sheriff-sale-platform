"""Transactional experimental publisher confined to the loopback AVM cluster."""

import argparse
import json
from uuid import UUID

import duckdb
import numpy as np
from sqlalchemy.engine import Connection

from sheriff_pipeline.valuations.estimator import digest

from .archive import verify
from .challenge import OLD
from .comparables import DATA
from .engine import Table
from .local_copy import SQL, Target, local, setup
from .provider import infer, load_bundle

REGISTRY = "a53213c5d0ecf091d12d97cc63829069c00894a75a7609bc363ecdbdfdf76177"
REPLACED = set(
    "estimate lower_bound upper_bound valued_at model_version estimate_channel price_basis range_method artifact_digest range_digest historical_coverage range_reason estimate_reason".split()
)


def verify_run() -> None:
    """Pin all file bytes and independently replay every eligible prediction."""
    verify(OLD / "registry.json", REGISTRY)
    for name, sha in json.loads((OLD / "registry.json").read_bytes()).items():
        verify(OLD / name, sha)
    for name, sha in json.loads((OLD / "manifest.json").read_bytes())["inputs"].items():
        verify(DATA / name, sha)
    verify(
        DATA.parent / "evidence-v3/occurrences.csv",
        "6505d8c419ca0ee9605eca576fede4d506ff0502cb6458daa534674b6a565196",
    )
    t = Table.read(OLD / "rolling.parquet")
    mask = t.is_group("shadow")
    b = infer(OLD, t, mask, all_intervals=False)
    with duckdb.connect() as d:
        raw = d.execute(
            "select property_id,estimate,lower,upper,comp_count from read_csv(?) where status='estimated' order by property_id",
            [str(OLD / "shadow.csv")],
        ).fetchnumpy()
    order = np.argsort(t["property_id"][mask])
    for key, a in zip(
        raw,
        [
            t["property_id"][mask],
            b.point,
            *b.intervals["quantile80"],
            t["comp_n"][mask],
        ],
        strict=True,
    ):
        np.testing.assert_array_equal(raw[key], a[order])


def migrate(c: Connection) -> None:
    """Generate the projection from the existing public column allowlist."""
    cols = c.exec_driver_sql("select * from rolling_market_listings limit 0").keys()
    projection = ",".join("l." + k for k in cols if k not in REPLACED)
    c.exec_driver_sql(
        (SQL / "avm-local.sql").read_text().replace("/*public_columns*/", projection)
    )


def stage(c: Connection) -> None:
    """Stream verified files through COPY, rejecting duplicates and changed identities."""
    c.exec_driver_sql("lock table rolling_market_listings in share mode")
    source = c.exec_driver_sql("""select encode(sha256(convert_to(
      string_agg(avm_source(l),'' order by listing_id),'UTF8')),'hex')
      from rolling_market_listings l""").scalar_one()
    if source != "0c1212363ae472f83c61ed7b7c4f2e7492fa6b3cbf3b924079d3f08557d10b5e":
        raise ValueError("Changed property inputs require fresh scoring")
    c.exec_driver_sql("""create temp table preds(property_id bigint primary key,observed date,day date,version text,basis text,evidence text,status text,reason text,point numeric,lo numeric,hi numeric,n int,med numeric,ppsf numeric,complete numeric,coords text,city text,err text,contrib text,ols text,gap text,comparison text);
    create temp table occ(listing_id bigint primary key,auction_date date,document_type text,property_id bigint,outcome text);
    create temp table inputs(listing_id bigint primary key,property_id bigint,pin text,n int,auction_date date,document_type text,observed date,area numeric)""")
    driver = c.connection.driver_connection
    if driver is None:
        raise ConnectionError()
    with driver.cursor() as cur:
        for name, filename in [
            ("preds", OLD / "shadow.csv"),
            ("occ", OLD / "occurrences.csv"),
            ("inputs", DATA.parent / "evidence-v3/occurrences.csv"),
        ]:
            with filename.open("rb") as stream:
                cur.copy_expert(
                    f"copy {name} from stdin csv header", stream, size=65536
                )
    mismatch = c.exec_driver_sql("""select count(*) from rolling_market_listings l full join occ o using(listing_id) full join inputs i using(listing_id)
    left join preds p on p.property_id=i.property_id
    where (l.listing_id,l.auction_date,l.document_type,l.property_id) is distinct from (o.listing_id,o.auction_date,o.document_type,o.property_id)
    or (l.listing_id,l.auction_date,l.document_type,l.property_id,l.county_parid,l.assessed_on,l.living_area) is distinct from
    (i.listing_id,i.auction_date,i.document_type,i.property_id,i.pin,i.observed,i.area)
    or (i.n>1) is distinct from (jsonb_array_length(l.parcel_ids)>1)
    or o.outcome is distinct from case when i.n>1 then 'bundle' when i.property_id is null then 'unverified_identity' else coalesce(p.reason,p.status) end""").scalar_one()
    if mismatch:
        raise ValueError(
            f"{mismatch} changed occurrences. Refresh the feature snapshot before publishing."
        )
    c.exec_driver_sql("""create temp table batch as
    select distinct p.*,l.county_parid,l.living_area,l.property_type,avm_source(l) source_hash,
    encode(sha256(convert_to(concat_ws('|',p.version,avm_source(l),p::text),'UTF8')),'hex') fp
    from preds p join rolling_market_listings l using(property_id)
    where l.assessed_on=p.observed and jsonb_array_length(l.parcel_ids)<=1;
    alter table batch add primary key(property_id)""")
    if c.exec_driver_sql(
        "select (select count(*) from preds)<>(select count(*) from batch)"
    ).scalar():
        raise ValueError("Incomplete membership")


def switch(c: Connection, run: UUID | None) -> None:
    """Only local experimental runs can enter this channel."""
    if run is None:
        c.exec_driver_sql("delete from benchmark_channel where channel='experimental'")
        return
    if not c.exec_driver_sql(
        """select 1 from benchmark_runs u where id=%s and scope='local-avm' and not validated
    and (select count(*) from benchmark_members m where m.run_id=u.id)=(evaluation->>'properties')::int""",
        (run,),
    ).scalar():
        raise ValueError("Invalid release")
    changed = c.exec_driver_sql(
        """insert into benchmark_channel values ('experimental',%s) on conflict(channel)
    do update set run_id=excluded.run_id where benchmark_channel.run_id<>excluded.run_id returning run_id""",
        (run,),
    ).scalar()
    if changed:
        c.exec_driver_sql("insert into benchmark_switches(run_id) values (%s)", (run,))


def publish(c: Connection) -> UUID:
    """Append immutable results and memberships in one transaction."""
    stage(c)
    bundle = load_bundle(OLD)
    model = digest(OLD / "point.ubj")
    stamp = c.exec_driver_sql(
        "select encode(sha256(convert_to(string_agg(fp,'' order by property_id),'UTF8')),'hex') from batch"
    ).scalar_one()
    run = UUID(stamp[:32])
    metadata = json.dumps(dict(registry=REGISTRY, training_end="2025-06-30", level=80))
    c.exec_driver_sql(
        "insert into benchmark_models values (%s,%s,%s) on conflict do nothing",
        (bundle.version, model, metadata),
    )
    c.exec_driver_sql(
        """insert into benchmark_runs(id,version,scope,input_digest,range_digest,basis,method,max_age,evaluation)
    select %s,%s,'local-avm',%s,%s,'nominal USD','experimental quantile80',5,jsonb_build_object('properties',count(*),'version',%s::text,'artifact',%s::text) from batch on conflict do nothing""",
        (
            run,
            bundle.version,
            stamp,
            digest(OLD / "frozen.json"),
            bundle.version,
            model,
        ),
    )
    c.exec_driver_sql("""insert into benchmark_results(fingerprint,property_id,county_parid,area,kind,observed,point,lo,hi,reason,generated_at)
    select fp,property_id,county_parid,living_area,property_type,observed,point,lo,hi,reason,day+time '12:00' from batch on conflict do nothing;
    insert into avm_evidence select fp,source_hash,evidence,n,med,ppsf,complete from batch on conflict do nothing""")
    c.exec_driver_sql(
        "insert into benchmark_members select %s,property_id,fp from batch on conflict do nothing",
        (run,),
    )
    switch(c, run)
    if c.exec_driver_sql("""select count(*) from batch a full join avm_current b using(property_id)
    where (a.fp is null or b.version is null or (a.version,a.point,a.lo,a.hi,a.reason,a.source_hash,a.evidence,a.n)
    is distinct from (b.version,b.point,b.lo,b.hi,b.reason,b.source_hash,b.evidence_quality,b.comp_count))""").scalar():
        raise ValueError("Release verification failed")
    return run


def execute(name: Target, action: str, restore: UUID | None = None) -> None:
    """Commit once or roll back all staged work and reconnect to inspect the result."""
    if name == "postgres":
        raise ValueError(name)
    if action == "setup":
        setup(name)
    if action in ("publish", "dry"):
        verify_run()
    db = local(name)
    with db.begin() as c:
        c.exec_driver_sql(
            "set local search_path=sheriff_sale_public,pg_catalog;set local timezone='UTC';select pg_advisory_xact_lock(51053)"
        )
        if action == "setup":
            migrate(c)
        elif action in ("publish", "dry"):
            print(action, publish(c))
            if action == "dry":
                c.rollback()
        elif action == "restore":
            if restore is None:
                raise ValueError("Specify a prior run")
            switch(c, restore)
        elif action == "off":
            switch(c, None)
        elif action != "verify":
            raise ValueError(action)
    with db.connect() as c:
        c.exec_driver_sql("set search_path=sheriff_sale_public,pg_catalog")
        print(
            c.exec_driver_sql(
                """select current_database(),current_user,(select run_id from benchmark_channel),count(*),count(distinct listing_id),count(distinct property_id),count(distinct property_id) filter(where estimate is not null),count(distinct property_id) filter(where estimate is not null and auction_date>=current_date and document_type='LISTINGS'),count(distinct property_id) filter(where estimate is not null and auction_date>=current_date),max(model_version) from avm_listings"""
            ).one()
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("target", choices=["avm_test", "avm_local"])
    parser.add_argument(
        "action", choices=["setup", "publish", "dry", "restore", "off", "verify"]
    )
    parser.add_argument("--run", type=UUID)
    args = parser.parse_args()
    execute(args.target, args.action, args.run)
