"""Build rolling market evidence from archived canonical sales and full parcel inventories."""

import calendar
import csv
import hmac
import json
import math
import shutil
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import duckdb
from pydantic import BaseModel, Field, model_validator

from sheriff_pipeline.assessments.csv_layout import file_hash
from sheriff_pipeline.neighborhood import Evidence, MatchManifest
from sheriff_pipeline.transactions.county_projection import ProjectionManifest


class CompositeWeights(BaseModel):
    """Percentage weights for the retrospective composite comparison."""

    turnover: int = Field(default=40, ge=0, le=100)
    volume: int = Field(default=15, ge=0, le=100)
    price: int = Field(default=15, ge=0, le=100)
    ppsf: int = Field(default=20, ge=0, le=100)
    consistency: int = Field(default=10, ge=0, le=100)

    @model_validator(mode="after")
    def check_total(self) -> "CompositeWeights":
        """Require an interpretable percentage allocation."""
        if (
            sum((self.turnover, self.volume, self.price, self.ppsf, self.consistency))
            != 100
        ):
            raise ValueError("Composite weights must total 100")
        return self


class Inputs(BaseModel):
    """Reviewed paths relative to the data root; alternate snapshots use a new manifest."""

    weights: CompositeWeights = Field(default_factory=CompositeWeights)
    events: str = (
        "reports/transactions/countywide-residential/v11/countywide-events.csv"
    )
    market: str = "reports/transactions/market-validation/20261215T003527Z-132f144e"
    key: str = "derived/transactions/capstone-listings/pseudonym.key"
    projection: str = "derived/transactions/county-assessments/v1/manifest.json"
    matches: str = "reports/neighborhood/parcel-matches.csv"
    centroids: str = "parcel_centroids_2025_march.csv"


class MarketEvidence(BaseModel):
    """Hashes and policy version from the upstream market review."""

    evidence_sha256: dict[str, str]
    rule_version: str


def complete_end(watermark: date, lag: float) -> date:
    """Keep only whole sale months ending at least max(60, p99) days before source coverage."""
    day = watermark - timedelta(days=max(60, math.ceil(lag)))
    return (
        day
        if day.day == calendar.monthrange(day.year, day.month)[1]
        else day.replace(day=1) - timedelta(days=1)
    )


def _inventory(
    db: duckdb.DuckDBPyConnection, path: Path, observed: date, digest: str
) -> None:
    if file_hash(path) != digest:
        raise ValueError("Inventory file digest differs from its approved archive")
    db.execute(
        """INSERT INTO inventory WITH residential AS (
        SELECT PARID FROM read_csv(?,all_varchar=true) GROUP BY PARID
        HAVING bool_and(coalesce(CLASS='R',false)))
        SELECT ?::date,?,level,code,count(*) FROM residential r JOIN geography g ON g.pin=r.PARID
        WHERE level<>'county' GROUP BY level,code UNION ALL SELECT ?::date,?,'county','42003',count(*) FROM residential""",
        [str(path), observed, digest, observed, digest],
    )


def build(root: Path, config: Inputs, output: Path) -> Path:
    """Compute current and historical snapshots; leave previous successful outputs intact on failure."""
    events = root / config.events
    market = root / config.market
    release = Evidence.model_validate_json(
        (events.parent / "summary.json").read_bytes()
    )
    meta = MarketEvidence.model_validate_json((market / "summary.json").read_bytes())
    matches = root / config.matches
    spatial = MatchManifest.model_validate_json(
        matches.with_suffix(".json").read_bytes()
    )
    private = market / "private"
    for path, expected in (
        (events, release.outputs["countywide-events.csv"]),
        (root / config.key, release.inputs["pseudonym_key"]),
        (market / "summary.json", release.inputs["market"]),
        (root / config.projection, release.inputs["projection"]),
        (matches, spatial.output),
        (root / config.centroids, spatial.centroids),
        (private / "events.jsonl", meta.evidence_sha256["events.jsonl"]),
        (private / "sources.csv", meta.evidence_sha256["sources.csv"]),
    ):
        if file_hash(path) != expected:
            raise ValueError(f"Input hash mismatch for {path.name}")
    if meta.rule_version != "transaction-market-preview-v2":
        raise ValueError("Unsupported market eligibility policy")
    with (private / "sources.csv").open(newline="") as stream:
        sources = list(csv.DictReader(stream))
    if len(sources) != 1:
        raise ValueError(
            "Review recording completeness across multiple releases before refreshing"
        )
    key = (root / config.key).read_bytes()

    def pseudonym(value: str) -> str:
        return hmac.digest(key, value.encode(), "sha256").hex()[:24]

    output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output) as temp, duckdb.connect() as db:
        work = Path(temp)
        db.execute("SET threads=1")
        db.execute("SET memory_limit='700MB'")
        db.create_function("pseudonym", pseudonym, ["VARCHAR"], "VARCHAR")
        db.execute(
            """CREATE TABLE dates AS SELECT pseudonym('event:'||id::varchar) transaction_key,
            sold::date sold,recorded::date recorded FROM read_json(?,columns={id:'bigint',sold:'varchar',recorded:'varchar',after:'varchar'}) WHERE after='ELIGIBLE'""",
            [str(private / "events.jsonl")],
        )
        lag = db.sql("SELECT quantile_cont(recorded-sold,.99) FROM dates").fetchall()[
            0
        ][0]
        end = complete_end(date.fromisoformat(sources[0]["coverage_end"]), lag)
        db.execute(
            """CREATE TABLE geography AS WITH points AS (SELECT DISTINCT * FROM read_csv(?,all_varchar=true)
            WHERE county='42003'), valid AS (SELECT * FROM points QUALIFY count(*) OVER(PARTITION BY parcel_id)=1)
            SELECT parcel_id pin,pseudonym('parcel:'||parcel_id) parcel_key,level,code FROM valid,
            lateral (values ('county',county),('municipality',municipality),('neighborhood',neighborhood),('tract',tract),('zcta',zcta)) a(level,code)
            WHERE regexp_full_match(code,'[0-9]+')""",
            [str(matches)],
        )
        db.execute(
            """CREATE TABLE events AS SELECT e.*,d.sold,d.recorded FROM read_csv(?,all_varchar=true) e LEFT JOIN dates d USING(transaction_key)""",
            [str(events)],
        )
        if db.sql(
            "select count(*)<>count(distinct transaction_key) or count(*)<>count(sold) or count(*)<>(select count(*) from dates) from events"
        ).fetchall()[0][0]:
            raise ValueError("Monthly chronology failed canonical event reconciliation")
        db.execute("""CREATE TABLE sales AS SELECT level,code,parcel_key,sold,recorded,nominal::decimal(20,2) price,
            CASE WHEN quality_reason='ready' THEN nominal::decimal(20,2)/finished_living_area::decimal END ppsf
            FROM events JOIN (SELECT parcel_key,level,code FROM geography WHERE level<>'county' UNION ALL SELECT DISTINCT parcel_key,'county','42003' FROM events) g USING(parcel_key)
            WHERE quality_reason IN ('ready','missing_area','nonpositive_area')""")
        db.execute(
            "CREATE TABLE inventory(observed date,digest varchar,level varchar,code varchar,n integer)"
        )
        cache = output / "inventory-cache-v2"
        cache.mkdir(exist_ok=True)
        archive_hashes: dict[Path, str] = {}
        for member in ProjectionManifest.model_validate_json(
            (root / config.projection).read_bytes()
        ).members:
            archive = member.archive_path
            if not archive.is_file():
                archive = (
                    root
                    / "raw/assessments/historical"
                    / str(archive).replace("\\", "/").split("/historical/")[-1]
                )
            if archive not in archive_hashes:
                archive_hashes[archive] = file_hash(archive)
            if archive_hashes[archive] != member.archive_sha256:
                raise ValueError("Historical inventory archive changed")
            cached = cache / (
                member.sha256[:16] + "-" + spatial.output[:16] + ".parquet"
            )
            if (
                cached.is_file()
                and cached.with_suffix(".sha256").is_file()
                and file_hash(cached) == cached.with_suffix(".sha256").read_text()
            ):
                db.execute(
                    "INSERT INTO inventory SELECT * FROM read_parquet(?)", [str(cached)]
                )
                continue
            extracted = work / "inventory.csv"
            if archive.suffix.lower() == ".zip":
                with (
                    ZipFile(archive) as z,
                    z.open(member.member) as src,
                    extracted.open("wb") as dst,
                ):
                    shutil.copyfileobj(src, dst, 1024 * 1024)
            else:
                extracted = archive
            _inventory(
                db, extracted, date.fromisoformat(member.observed), member.sha256
            )
            stage = work / "counts.parquet"
            db.sql(
                "SELECT * FROM inventory WHERE digest=?", params=[member.sha256]
            ).write_parquet(str(stage))
            stage.replace(cached)
            cached.with_suffix(".sha256").write_text(file_hash(cached))
        current_dir = root / "raw/assessments/current"
        releases = sorted(
            current_dir.glob("*/metadata.json"),
            key=lambda p: json.loads(p.read_bytes())["retrieved_at"],
        )
        if not releases:
            raise ValueError("No archived county assessment release")
        seen_dates = dict(
            db.sql("SELECT DISTINCT observed,digest FROM inventory").fetchall()
        )
        for metadata_path in releases:
            current = json.loads(metadata_path.read_bytes())
            current_file = metadata_path.parent / current["stored_filename"]
            observations = db.execute(
                """SELECT DISTINCT try_strptime(ASOFDATE,['%d-%b-%y','%m/%d/%Y','%Y-%m-%d','%Y-%m-%d %H:%M:%S'])::date FROM read_csv(?,all_varchar=true)""",
                [str(current_file)],
            ).fetchall()
            if len(observations) != 1 or not isinstance(observations[0][0], date):
                raise ValueError("Expected a single dated inventory release")
            observed = observations[0][0]
            if observed in seen_dates:
                if seen_dates[observed] != current["sha256"]:
                    raise ValueError(
                        "Conflicting full assessment releases for the same observation date"
                    )
            else:
                _inventory(db, current_file, observed, current["sha256"])
                seen_dates[observed] = current["sha256"]
            if observed != max(seen_dates):
                raise ValueError(
                    "Archived current releases have regressed in observation date"
                )
        db.execute(
            """CREATE TABLE periods AS SELECT DISTINCT last_day(observed) cutoff FROM inventory WHERE observed<=? UNION SELECT ?::date""",
            [end, end],
        )
        for name, weight in config.weights.model_dump().items():
            db.execute(f"SET VARIABLE weight_{name} = ?", [weight])
        db.execute(Path(__file__).with_name("rolling_market.sql").read_text())
        destination = work / "annual.csv"
        db.execute(
            "COPY (SELECT * FROM published ORDER BY cutoff,months,level,code) TO ? (HEADER,FORMAT CSV)",
            [str(destination)],
        )
        digest = file_hash(destination)
        run = output / digest
        run.mkdir(exist_ok=True)
        destination.replace(run / "annual.csv")
        manifest = {
            "version": "rolling-market-v2.1",
            "digest": digest,
            "end": end.isoformat(),
            "lag_p99": lag,
            "composite_weights_percent": config.weights.model_dump(),
            "public_weights_percent": {"turnover": 100},
            "source": sources[0],
            "inventory": current["sha256"],
            "inventory_date": observations[0][0].isoformat(),
            "matches": spatial.output,
            "events": release.outputs["countywide-events.csv"],
            "months": db.sql(
                "select strftime(sold,'%Y-%m'),count(*) from dates group by 1 order by 1"
            ).fetchall(),
        }
        (run / "manifest.json").write_text(json.dumps(manifest, indent=2))
        return run
