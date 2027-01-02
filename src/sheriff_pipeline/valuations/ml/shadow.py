"""Post-evaluation rolling comparable refresh and private prospective scoring ledger."""

import csv
import json
from collections import Counter
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import duckdb
import numpy as np

from sheriff_pipeline.valuations.estimator import CountyEstimator, digest, manifest

from .archive import verify
from .comparables import DATA, neighbors
from .engine import Table, Vector
from .provider import infer, load_bundle, provider
from .study import commit, log


def rolling(path: Path) -> None:
    """Refresh only shadow context after testing. Exclude all approved identities."""
    with duckdb.connect() as c:
        c.execute("set threads=4")
        c.execute(
            """create table pool as select * replace('development' as cohort),longitude*52.6 x,latitude*69.1 y,floor(x/3)::int gx,floor(y/3)::int gy
         from read_parquet(?) where event_id>0 and not sheriff""",
            [str(DATA / "base.parquet")],
        )
        c.execute(
            """create table batch as select *,row_number() over(order by event_id) rid,false as validation,sale_date cutoff,longitude*52.6 x,latitude*69.1 y,
          floor(x/3)::int gx,floor(y/3)::int gy from read_parquet(?) where cohort='shadow' and quality_reason='ready'""",
            [str(DATA / "base.parquet")],
        )
        neighbors(c)
        c.execute(
            """copy (select a.* exclude(gx,gy,x,y),l.* exclude(rid,comp_n),coalesce(l.comp_n,0) comp_n,m.* exclude(rid),
          if(l.comp_n>=5,l.comp_ppsf,m.market_ppsf)*area comp_estimate,if(l.comp_n>=5,1,0) available
          from batch a left join local_sales l using(rid) left join market m using(rid) order by rid) to ? (format parquet)""",
            [str(path)],
        )


def contributions(names: list[str], values: Vector) -> str:
    """Return signed log-price contributions, excluding the base margin."""
    ranked = np.argsort(values[:-1])
    positive = ranked[values[ranked] > 0]
    negative = ranked[values[ranked] < 0]
    return json.dumps(
        {
            names[i]: round(float(values[i]), 5)
            for i in [*positive[-3:][::-1], *negative[:3]]
        }
    )


def score(run: Path) -> None:
    """Log one dated record per property plus every occurrence and suppression reason."""
    if not (run / "evaluation.json").exists():
        raise ValueError("Complete the locked evaluation first")
    if (run / "coverage.json").exists():
        return
    bundle = load_bundle(run)
    for name, sha in json.loads((run / "manifest.json").read_bytes())["inputs"].items():
        verify(DATA / name, sha)
    inputs = run / "rolling.parquet"
    if not inputs.exists():
        rolling(inputs)
    t = Table.read(inputs)
    mask = t.is_group("shadow")
    batch = infer(run, t, mask, explain=True, all_intervals=False)
    avm = provider(run, t, mask, batch)
    ols = CountyEstimator(manifest(), (Decimal(320), Decimal(10201)), [], None)
    decision = json.loads((run / "validation.json").read_bytes())
    records: dict[int, dict[str, object]] = {}
    with duckdb.connect() as c:
        for pid, reason, observed, day in c.execute(
            "select property_id,quality_reason,observed,sale_date from read_parquet(?) where cohort='shadow' order by property_id",
            [str(DATA / "base.parquet")],
        ).fetchall():
            records[pid] = dict(
                property_id=pid,
                assessment_date=observed,
                valuation_date=day,
                version=bundle.version,
                basis=bundle.basis,
                evidence="insufficient",
                status="suppressed",
                reason=reason,
            )
    for i, pid in enumerate(t["property_id"].astype(int)):
        item = avm.records[int(pid)]
        f = item.features
        result = avm.score(f, item.as_of, 5, 0)
        old = ols.score(f, item.as_of, 5, 0)
        complete = float(np.isfinite(batch.matrix[i]).mean())
        support = int(t["comp_n"][i])
        group = int(np.digitize(support, decision["support"]))
        error = decision["errors"][group]["mdape"]
        located = bool(np.isfinite(t["latitude"][i]))
        reason = result.reason or (
            "insufficient_location_and_comps"
            if not located and not support and not np.isfinite(t["market_ppsf"][i])
            else ""
        )
        evidence = (
            "limited"
            if not located
            or support < 5
            or t["missing"][i] > 0
            or error > decision["median_error"]
            else "moderate"
        )
        records[int(pid)].update(
            status="suppressed" if reason else "estimated",
            reason=reason,
            estimate=None if reason else result.point,
            lower=None if reason else result.lower,
            upper=None if reason else result.upper,
            evidence="insufficient" if reason else evidence,
            comp_count=support,
            comp_median=t["comp_median"][i] if support else None,
            comp_ppsf=t["comp_ppsf"][i] if support else None,
            completeness=complete,
            coordinates=located,
            municipality=t.strings["municipality"][i],
            validation_bin_mdape=error,
            log_contributions=contributions(bundle.features, batch.shap[i])
            if not reason
            else "",
            ols_q3=old.point,
            ols_difference=None,
            comparison="incompatible FHFA 2026Q3 and December nominal basis",
        )
    fields = list(dict.fromkeys(k for row in records.values() for k in row))
    with (run / "shadow.partial").open("w", newline="", encoding="utf8") as stream:
        w = csv.DictWriter(stream, fields)
        w.writeheader()
        w.writerows(records.values())
    (run / "shadow.partial").replace(run / "shadow.csv")
    with duckdb.connect() as c:
        c.execute(
            """create table membership as select o.listing_id,o.auction_date,o.document_type,o.property_id,
        case when o.parcels::int>1 then 'bundle' when o.property_id is null then 'unverified_identity'
        else coalesce(p.reason,p.status,'missing_features') end outcome from read_parquet(?) o left join read_csv(?) p on o.property_id=p.property_id::varchar""",
            [str(DATA / "occ.parquet"), str(run / "shadow.csv")],
        )
        c.execute(
            "copy (select * from membership order by listing_id) to ? (header)",
            [str(run / "occurrences.csv")],
        )
        counts = c.execute(
            "select document_type,outcome,count(*),count(distinct property_id) from membership group by all order by all"
        ).fetchall()
        current = c.execute(
            "select auction_date,outcome,count(*),count(distinct property_id) from membership where auction_date::date>=?::date group by all order by all",
            [str(t.strings["valuation_date"][0])],
        ).fetchall()
    commit(
        run / "coverage.json",
        dict(
            created=datetime.now(UTC),
            model=digest(run / "frozen.json"),
            rolling=digest(inputs),
            log=digest(run / "shadow.csv"),
            properties=Counter(
                str(row["reason"] or row["status"]) for row in records.values()
            ),
            evidence=Counter(str(row["evidence"]) for row in records.values()),
            occurrences=counts,
            upcoming=current,
        ),
    )
    log("shadow", properties=len(records))
