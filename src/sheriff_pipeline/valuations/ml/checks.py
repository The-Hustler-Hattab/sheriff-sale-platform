"""Read-only leakage checks and an independent native reload of all shadow rows."""

import csv
import json
from decimal import Decimal
from pathlib import Path
from time import monotonic

import duckdb
import numpy as np

from .archive import verify
from .comparables import DATA
from .engine import Table
from .provider import infer, load_bundle
from .study import log


def validate_base(c: duckdb.DuckDBPyConnection) -> None:
    """Require complete chronology, unique sale IDs and isolated canonical roles."""
    checks = {
        "duplicate event": "select event_id from base group by event_id having count(*)>1",
        "invalid historical observation": """select 1 from base where event_id>0 and (
                property_id is null or parcel_id is null or transaction_key is null or observed is null
                or observed>sale_date or recorded is null or sale_date is null or recorded<sale_date
                or price is null or price<=1 or area is null or area<=0)""",
        "future shadow observation": """select 1 from base where cohort='shadow' and quality_reason='ready'
                and (observed is null or retrieved is null or observed>sale_date or retrieved>sale_date)""",
        "unreserved sheriff parcel": """select 1 from base b where cohort in ('development','test','spatial','calibration')
                and (b.sheriff or property_id in (select property_id::bigint from protected)
                      or parcel_id in (select parcel_id from protected))""",
        "parcel overlap": """select property_id from base where cohort in ('development','test','calibration','spatial','external')
           group by property_id having count(distinct cohort)>1 or count(distinct parcel_id)>1""",
        "parcel alias": """select parcel_id from base group by parcel_id having count(distinct property_id)>1""",
    }
    for reason, query in checks.items():
        if c.execute(query + " limit 1").fetchone():
            raise ValueError(reason)


def audit_dataset(folder: Path = DATA) -> None:
    """Verify sealed membership and fold-specific cutoff dates before model access."""
    from .dataset import DATES

    with duckdb.connect() as c:
        for name in ("base", "protected", "features"):
            c.execute(
                f"create table {name} as select * from read_parquet(?)",
                [str(folder / f"{name}.parquet")],
            )
        validate_base(c)
        origins = " ".join(
            f"when era={i + 1} then date '{d}'" for i, d in enumerate(DATES[:3])
        )
        invalid = c.execute(f"""select 1 from features where cutoff is distinct from case
            when validation then case {origins} end when cohort='development' then sale_date
            else least(sale_date,date '{DATES[3]}') end or observed>sale_date or quality_reason<>'ready'
            or (validation and cohort<>'development') limit 1""").fetchone()
        if invalid:
            raise ValueError("Invalid feature cutoff")
        cols = ",".join('"' + r[0] + '"' for r in c.execute("describe base").fetchall())
        for cond, where in [
            ("cohort not like '%purge' and quality_reason='ready'", "not validation"),
            ("cohort='development' and era between 1 and 3", "validation"),
        ]:
            base = f"select * from base where {cond}"
            view = f"select {cols} from features where {where}"
            for a, b in [(base, view), (view, base)]:
                if c.execute(f"({a}) except all ({b}) limit 1").fetchone():
                    raise ValueError("Membership mismatch")


def check_reload(run: Path) -> None:
    """Compare the saved prediction ledger with a fresh load to the cent."""
    bundle = load_bundle(run)
    coverage = json.loads((run / "coverage.json").read_bytes())
    for name, key in [
        ("frozen.json", "model"),
        ("shadow.csv", "log"),
        ("rolling.parquet", "rolling"),
    ]:
        verify(run / name, coverage[key])
    start = monotonic()
    t = Table.read(run / "rolling.parquet")
    mask = t.is_group("shadow")
    batch = infer(run, t, mask, all_intervals=False)
    lo, hi = batch.intervals[bundle.method + "80"]
    if not np.all((lo > 0) & (lo <= batch.point) & (batch.point <= hi)):
        raise ValueError("Invalid interval")
    with (run / "shadow.csv").open(encoding="utf8") as stream:
        rows = {int(row["property_id"]): row for row in csv.DictReader(stream)}
    n = 0
    for i, pid in enumerate(t["property_id"][mask]):
        row = rows[int(pid)]
        if row["version"] != bundle.version:
            raise ValueError("Mismatched version")
        if row["status"] != "estimated":
            continue
        for name, val in [
            ("estimate", batch.point[i]),
            ("lower", lo[i]),
            ("upper", hi[i]),
        ]:
            if Decimal(row[name]) != Decimal(str(val)):
                raise ValueError("Reload drift")
        n += 1
    if n != coverage["properties"]["estimated"]:
        raise ValueError("Incomplete predictions")
    log("independent_reload", verified=n, inference_seconds=monotonic() - start)
    audit_dataset()
    log("membership_verified")
