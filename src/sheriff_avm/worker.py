"""Bounded CPU inference. No deployment, training, owner connection or promotion path."""

import argparse
import json
import os
from datetime import date
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic

import duckdb
import numpy as np
import psutil
from pydantic import BaseModel, ConfigDict
from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool

from .bundle import PIN, VERSION, Scorer, sha, transfer
from .neighbors import neighbors


def container_peak(root: Path = Path("/sys/fs/cgroup")) -> int | None:
    """Read the kernel high-water mark in bytes on cgroup v2 or v1."""
    for counter in ("memory.peak", "memory/memory.max_usage_in_bytes"):
        try:
            return int((root / counter).read_text(encoding="ascii"))
        except (OSError, ValueError):
            continue
    return None


class Result(BaseModel):
    """Cents and eligibility state for one canonical property."""

    model_config = ConfigDict(allow_inf_nan=False)
    id: int
    point: Decimal | None = None
    lo: Decimal | None = None
    hi: Decimal | None = None
    reason: str | None = None
    quality: str = "insufficient"
    n: int | None = None


def score(d: duckdb.DuckDBPyConnection, model: Scorer) -> list[Result]:
    """Compute one bounded neighborhood batch using the original neighbor engine."""
    neighbors(d)
    query = """select a.*,l.* exclude(rid,comp_n),coalesce(l.comp_n,0) comp_n,m.* exclude(rid),
          if(l.comp_n>=5,l.comp_ppsf,m.market_ppsf)*area comp_estimate,if(l.comp_n>=5,1,0) available
          from batch a left join local_sales l using(rid) left join market m using(rid) order by a.rid"""
    cur = d.execute(query)
    names = [f[0] for f in cur.description]
    rows = [dict(zip(names, r, strict=True)) for r in cur.fetchall()]
    if not rows:
        return []
    s = model.schema
    x = np.array(
        [
            [
                s.levels[k].get(str(r[k]), np.nan) if k in s.levels else r[k]
                for k in s.features
            ]
            for r in rows
        ],
        dtype=float,
    )
    estimates = model.predict(x)
    output = []
    for r, (point, lo, hi) in zip(rows, estimates, strict=True):
        n = int(r["comp_n"])
        limited = (
            r["latitude"] is None
            or n < 5
            or r["missing"] > 0
            or s.errors[int(np.digitize(n, s.support))] > s.median_error
        )
        reason = None
        if not s.area[0] <= r["area"] <= s.area[1]:
            reason = "outside_training_support"
        elif r["latitude"] is None and not n and r["market_ppsf"] is None:
            reason = "insufficient_location_and_comps"
        if reason:
            output.append(Result(id=r["property_id"], reason=reason))
        else:
            output.append(
                Result(
                    id=r["property_id"],
                    point=Decimal(str(point)),
                    lo=Decimal(str(lo)),
                    hi=Decimal(str(hi)),
                    n=n,
                    quality="limited" if limited else "moderate",
                )
            )
    return output


def generate(folder: Path, model: Scorer, day: date, reused: list[int]) -> list[Result]:
    """Process a projected two-year pool and approved property snapshot."""
    with duckdb.connect() as d:
        d.execute(
            "set threads=1; set memory_limit='320MB';set preserve_insertion_order=false"
        )
        d.execute(
            "set temp_directory=?",
            [str(Path(os.environ.get("TMPDIR", str(folder))) / "spill")],
        )
        d.execute(
            """create table pool as select *,false sheriff,'development' cohort,longitude*52.6 x,latitude*69.1 y,floor(x/3)::int gx,floor(y/3)::int gy from read_parquet(?)""",
            [str(folder / "sales")],
        )
        d.execute(
            """create table subjects as select *,row_number() over(order by property_id) rid,sale_date cutoff,longitude*52.6 x,latitude*69.1 y,floor(x/3)::int gx,floor(y/3)::int gy from read_parquet(?)""",
            [str(folder / "subjects")],
        )
        if d.execute(
            """select count(*) from subjects where sale_date<>? or observed>sale_date or exists(select 1 from pool where pool.property_id=subjects.property_id or pool.parcel_id=subjects.parcel_id)""",
            [day],
        ).fetchall()[0][0]:
            raise ValueError("Unapproved timing or identity")
        count = int(d.execute("select count(*) from subjects").fetchall()[0][0])
        if reused:
            d.execute(
                "delete from subjects where property_id in (select unnest(?))", [reused]
            )
        output = [
            Result(id=i, reason=r)
            for i, r in d.execute(
                "select property_id,quality_reason from subjects where quality_reason<>'ready'"
            ).fetchall()
        ]
        for start in range(1, count + 1, 128):
            d.execute(
                "create or replace temp table batch as select * from subjects where quality_reason='ready' and rid>=? and rid<?",
                [start, start + 128],
            )
            output.extend(score(d, model))
        return output


def run(folder: Path, model: Scorer, full: bool, refresh: bool) -> None:
    """Validate a consistent input snapshot and stage only independently reconciled batches."""
    start = monotonic()
    db = create_engine(
        os.environ["AVM_DATABASE_URL"],
        hide_parameters=True,
        poolclass=NullPool,
        connect_args={"connect_timeout": 10},
    )
    with db.connect() as c:
        if c.exec_driver_sql("select current_user").scalar_one() != "sheriff_avm":
            raise ValueError("Wrong role")
        if not c.exec_driver_sql("select pg_try_advisory_lock(540022)").scalar_one():
            raise RuntimeError("Worker busy")
        c.commit()
        c.exec_driver_sql("set transaction isolation level repeatable read, read only")
        snap = c.exec_driver_sql(
            "select digest,version,as_of,expected,subjects,sales from sheriff_avm_private.pending"
        ).one()
        if snap.version != VERSION:
            raise ValueError("Wrong version")
        hashes = []
        for name in ["subjects", "sales"]:
            data = bytes(snap._mapping[name])
            hashes.append(sha256(data).digest())
            (folder / name).write_bytes(data)
        if sha(b"".join(hashes)) != snap.digest:
            raise ValueError("Input checksum mismatch")
        rows = (
            []
            if full
            else [
                Result.model_validate(dict(r))
                for r in c.exec_driver_sql(
                    "select property_id id,point,lo,hi,reason,evidence_quality quality,comp_count n from sheriff_avm_private.cached where digest=%s",
                    (snap.digest,),
                ).mappings()
            ]
        )
        c.commit()
        reused = len(rows)
        if reused < snap.expected:
            rows.extend(generate(folder, model, snap.as_of, [r.id for r in rows]))
        if len(rows) != snap.expected or len(set(r.id for r in rows)) != len(rows):
            raise ValueError("Invalid membership")
        payload = json.dumps([r.model_dump(mode="json") for r in rows])
        run_id = c.exec_driver_sql(
            "select sheriff_avm_private.stage(%s,%s,%s::jsonb,%s)",
            (snap.digest, PIN, payload, refresh),
        ).scalar_one()
        c.commit()
        memory = psutil.Process().memory_info()
        report = dict(
            run=str(run_id),
            version=VERSION,
            as_of=str(snap.as_of),
            digest=snap.digest,
            total=len(rows),
            estimated=sum(r.point is not None for r in rows),
            reused=reused,
            seconds=round(monotonic() - start, 2),
            rss_mib=memory.rss // 2**20,
        )
        if peak := container_peak():
            report["peak_container_mib"] = round(peak / 2**20, 2)
        elif hasattr(memory, "peak_wset"):
            report["peak_windows_mib"] = getattr(memory, "peak_wset") // 2**20
        print(json.dumps(report))


def main() -> None:
    """Run one job with redacted failures."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--full", action="store_true")
    parser.add_argument("--refresh", action="store_true")
    parser.add_argument("--offline", type=Path)
    args = parser.parse_args()
    try:
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            path = args.offline or folder / "bundle.zip"
            if not args.offline:
                transfer(path, False)
            model = Scorer(path)
            model.smoke()
            run(folder, model, args.full, args.refresh)
    except Exception as exc:
        print(json.dumps(dict(status="failed", error=type(exc).__name__)))
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
