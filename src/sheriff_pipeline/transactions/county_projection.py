"""Countywide exact-parcel assessment projection from immutable county archives."""

import shutil
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import duckdb
from pydantic import BaseModel

from sheriff_pipeline.assessments.csv_layout import file_hash
from sheriff_pipeline.transactions.market_snapshot import write_json
from sheriff_pipeline.transactions.price_evidence import verify_market


class Member(BaseModel):
    """One previously inventoried archive member and verified source identity."""

    archive_path: Path
    archive_sha256: str
    member: str
    sha256: str
    observed: str
    url: str
    publication: str | None
    retrieved_at: str


class ProjectionManifest(BaseModel):
    """Archive member list from the earlier county assessment inventory."""

    members: list[Member]


def project(
    market: Path, prices: Path, inventory: Path, source_manifest: Path, output: Path
) -> Path:
    """Project all eligible and sheriff-linked parcel rows; keep exact parcel identity."""
    import json

    manifest = verify_market(market)
    price_report = json.loads((prices / "summary.json").read_bytes())
    if file_hash(market / "summary.json") != price_report["market_manifest_sha256"]:
        raise ValueError("Price/market manifest mismatch")
    sale_file = prices / "private/adjusted-sales.csv"
    if file_hash(sale_file) != price_report["output_sha256"]["adjusted-sales.csv"]:
        raise ValueError("Price output hash mismatch")
    inventory_manifest = json.loads((inventory / "manifest.json").read_bytes())
    for name, digest in inventory_manifest["sha256"].items():
        if file_hash(inventory / name) != digest:
            raise ValueError("Inventory hash mismatch")
    if inventory_manifest["snapshot"]["read_only"] != "on":
        raise ValueError("Sheriff inventory must be read-only")
    sources = ProjectionManifest.model_validate_json(source_manifest.read_bytes())
    output.mkdir(parents=True, exist_ok=False)
    unique: set[str] = set()
    verified: list[dict[str, object]] = []
    with (
        TemporaryDirectory(dir=output) as tmp,
        duckdb.connect(str(Path(tmp) / "projection.duckdb")) as c,
    ):
        work = Path(tmp)
        c.execute("SET threads=1")
        c.execute("SET memory_limit='512MB'")
        c.execute(
            "CREATE TABLE prices AS SELECT * FROM read_csv(?,header=true,all_varchar=true)",
            [str(sale_file)],
        )
        totals = c.execute(
            "SELECT count(*),count(distinct event_id),count(distinct parcel_id),count(hpi_price) FROM prices"
        ).fetchone()
        if totals != (
            manifest.totals.eligible,
            manifest.totals.eligible,
            price_report["totals"]["distinct_parcels"],
            price_report["coverage"][0]["adjusted"],
        ):
            raise ValueError(
                "Frozen prices fail event, parcel or coverage reconciliation"
            )
        c.execute(
            "CREATE TABLE targets AS SELECT DISTINCT parcel_id FROM prices UNION SELECT DISTINCT parcel_id FROM read_csv(?,header=true,all_varchar=true) WHERE parcel_id IS NOT NULL",
            [str(inventory / "approved.csv")],
        )
        c.execute("""CREATE TABLE features(parcel_id VARCHAR,observed DATE,class_code VARCHAR,area BIGINT,municipality VARCHAR,
          bedrooms INTEGER,full_baths INTEGER,half_baths INTEGER,year_built INTEGER,assessment_year INTEGER,source_hash VARCHAR)""")
        archive_hashes: dict[Path, str] = {}
        for member in sources.members:
            if member.sha256 in unique:
                continue
            if member.archive_path not in archive_hashes:
                archive_hashes[member.archive_path] = file_hash(member.archive_path)
            if archive_hashes[member.archive_path] != member.archive_sha256:
                raise ValueError("Assessment archive hash mismatch")
            extracted = work / "member.csv"
            if member.archive_path.suffix.lower() == ".zip":
                with (
                    ZipFile(member.archive_path) as archive,
                    archive.open(member.member) as source,
                    extracted.open("wb") as dest,
                ):
                    shutil.copyfileobj(source, dest, 1024 * 1024)
            else:
                shutil.copyfile(member.archive_path, extracted)
            if file_hash(extracted) != member.sha256:
                raise ValueError("Assessment member hash mismatch")
            c.execute(
                """INSERT INTO features SELECT t.parcel_id,
              try_strptime(a.ASOFDATE,['%d-%b-%y','%m/%d/%Y','%Y-%m-%d','%Y-%m-%d %H:%M:%S'])::date,
              a.CLASS,try_cast(a.FINISHEDLIVINGAREA AS BIGINT),a.MUNIDESC,
              try_cast(a.BEDROOMS AS INTEGER),try_cast(a.FULLBATHS AS INTEGER),try_cast(a.HALFBATHS AS INTEGER),
              try_cast(a.YEARBLT AS INTEGER),try_cast(a.TAXYEAR AS INTEGER),?
              FROM read_csv(?,header=true,all_varchar=true) a JOIN targets t ON a.PARID=t.parcel_id""",
                [member.sha256, str(extracted)],
            )
            stats = c.execute(
                "SELECT count(*),count(*) FILTER(WHERE observed IS NULL OR observed<>?::date) FROM features WHERE source_hash=?",
                [member.observed, member.sha256],
            ).fetchone()
            if stats is None or stats[1] != 0:
                raise ValueError("Assessment observation date mismatch")
            unique.add(member.sha256)
            verified.append(
                {**member.model_dump(mode="json"), "projected_rows": stats[0]}
            )
            print(
                f"Projected {member.observed}: {stats[0]} target memberships",
                flush=True,
            )
        if len(unique) != 19:
            raise ValueError("Expected nineteen unique historical assessment snapshots")
        c.execute(
            "COPY (SELECT * FROM features ORDER BY parcel_id,observed,source_hash) TO ? (FORMAT PARQUET,COMPRESSION ZSTD)",
            [str(output / "features.parquet")],
        )
    write_json(
        output / "manifest.json",
        {
            "version": "countywide-assessment-projection-v1",
            "market_manifest_sha256": file_hash(market / "summary.json"),
            "price_manifest_sha256": file_hash(prices / "summary.json"),
            "inventory_manifest_sha256": file_hash(inventory / "manifest.json"),
            "archive_manifest_sha256": file_hash(source_manifest),
            "features_sha256": file_hash(output / "features.parquet"),
            "unique_snapshots": len(unique),
            "members": verified,
        },
    )
    return output
