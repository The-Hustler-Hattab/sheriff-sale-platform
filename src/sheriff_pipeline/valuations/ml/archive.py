"""Hash-verified, dated county characteristics. All extracts remain private."""

import csv
import hashlib
import hmac
import json
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import duckdb

from sheriff_pipeline.transactions.county_projection import ProjectionManifest
from sheriff_pipeline.transactions.market_snapshot import write_json
from sheriff_pipeline.transactions.price_evidence import eligible_events, verify_market
from sheriff_pipeline.valuations.commands import KEY
from sheriff_pipeline.valuations.estimator import digest

ROOT = Path("data/avm")
REPORTS = Path("data/reports/transactions")
DERIVED = Path("data/derived/transactions")
V11 = REPORTS / "countywide-residential/v11"
INVENTORY = DERIVED / "capstone-discovery/inventory-v2"
MARKET = REPORTS / "market-validation/20261215T003527Z-132f144e"
PRICES = REPORTS / "price-adjustments/20261215T010622Z-31469eb3"
PROJECTION = DERIVED / "county-assessments/v1/manifest.json"
CURRENT = Path(
    "data/raw/assessments/current/fbfca59d40e612f626fcec52f7f292a7d271efccf3a2bf562b1b67b04d18b457/assessment.csv"
)
FIELDS = """PARID PROPERTYZIP SCHOOLCODE NEIGHCODE USECODE LOTAREA STYLE STORIES EXTERIORFINISH ROOF BASEMENT GRADE CONDITION CDU TOTALROOMS HEATINGCOOLING FIREPLACES BSMTGARAGE COUNTYLAND COUNTYBUILDING COUNTYTOTAL CLASS FINISHEDLIVINGAREA MUNIDESC YEARBLT BEDROOMS FULLBATHS HALFBATHS ASOFDATE""".split()


def verify(path: Path, expected: str) -> None:
    """Fail closed on input replacement."""
    if digest(path) != expected:
        raise ValueError(f"Unexpected digest for {path.name}")


def project(folder: Path) -> None:
    """Select only exact matching historical parcel/date pairs and approved field list."""
    folder.mkdir(exist_ok=False, parents=True)
    meta = json.loads((V11 / "summary.json").read_bytes())
    for path, key in [
        (PROJECTION, "projection"),
        (PRICES / "summary.json", "prices"),
        (MARKET / "summary.json", "market"),
        (KEY, "pseudonym_key"),
        (INVENTORY / "manifest.json", "inventory"),
    ]:
        verify(path, meta["inputs"][key])
    for name, sha in meta["outputs"].items():
        verify(V11 / name, sha)
    for name, sha in json.loads((INVENTORY / "manifest.json").read_bytes())[
        "sha256"
    ].items():
        verify(INVENTORY / name, sha)
    prices = PRICES / "private/adjusted-sales.csv"
    verify(
        prices,
        json.loads((PRICES / "summary.json").read_bytes())["output_sha256"][
            prices.name
        ],
    )
    manifest = verify_market(MARKET)
    secret = KEY.read_bytes()

    def token(value: str) -> str:
        return hmac.new(secret, value.encode(), hashlib.sha256).hexdigest()[:24]

    with (folder / "recordings.csv").open("w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["event_id", "recorded", "transaction_key", "parcel_key"])
        for e in eligible_events(MARKET, manifest):
            writer.writerow(
                [
                    e.id,
                    e.recorded,
                    token(f"event:{e.id}"),
                    token("parcel:" + e.parcel_ids[0]),
                ]
            )
    with duckdb.connect() as c, TemporaryDirectory(dir=folder) as tmp:
        c.execute("set threads=6")
        c.execute(
            """CREATE TABLE wanted AS SELECT r.*,p.sale_date,p.parcel_id,p.property_id,p.source_hash,v.assessment_sources
            FROM read_csv(?) r JOIN read_csv(?) p USING(event_id)
            JOIN read_csv(?) v USING(transaction_key,parcel_key)
            WHERE p.nominal=v.nominal and p.sale_date-r.recorded<=0""",
            [
                str(folder / "recordings.csv"),
                str(prices),
                str(V11 / "countywide-residential-ready.csv"),
            ],
        )
        c.execute(
            "COPY (SELECT * FROM wanted ORDER BY event_id) TO ? (FORMAT PARQUET)",
            [str(folder / "keys.parquet")],
        )
        verify(CURRENT, CURRENT.parent.name)
        with CURRENT.open(encoding="utf-8-sig") as current:
            header = current.readline().strip()
        columns = ",".join("a." + name for name in FIELDS)
        checked: set[Path] = set()
        for i, m in enumerate(
            ProjectionManifest.model_validate_json(PROJECTION.read_bytes()).members
        ):
            path = m.archive_path
            if path not in checked:
                verify(path, m.archive_sha256)
                checked.add(path)
            if path.suffix == ".zip":
                path = Path(tmp) / "member.csv"
                with (
                    ZipFile(m.archive_path) as z,
                    z.open(m.member) as src,
                    path.open("wb") as out,
                ):
                    shutil.copyfileobj(src, out, 1024 * 1024)
            verify(path, m.sha256)
            with path.open(encoding="utf-8-sig") as historical:
                if historical.readline().strip() != header:
                    raise ValueError("Unexpected county schema")
            c.execute(
                f"""COPY (SELECT w.event_id,{columns} FROM read_csv(?,header=true,all_varchar=true) a
            JOIN wanted w ON a.PARID=w.parcel_id WHERE w.assessment_sources=? ORDER BY 1) TO ? (FORMAT PARQUET)""",
                [str(folder / f"history{i}.parquet"), str(path), m.sha256],
            )
            print(m.observed, flush=True)
        c.execute(
            f"""COPY (SELECT {columns} FROM read_csv(?,header=true,all_varchar=true) a ORDER BY PARID) TO ? (FORMAT PARQUET)""",
            [str(folder / "current.parquet"), str(CURRENT)],
        )
    write_json(
        folder / "archive.json",
        {
            "inputs": meta["inputs"],
            "current": CURRENT.parent.name,
            "header": header.split(","),
            "outputs": {p.name: digest(p) for p in folder.iterdir() if p.is_file()},
        },
    )
