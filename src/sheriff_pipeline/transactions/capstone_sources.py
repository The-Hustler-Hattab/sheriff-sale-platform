"""Read-only capstone source inventory and immutable local assessment projections."""

import shutil
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import BinaryIO
from zipfile import ZipFile

import duckdb
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError

from sheriff_pipeline.assessments.analysis import rows
from sheriff_pipeline.assessments.csv_layout import file_hash
from sheriff_pipeline.assessments.source import Archive
from sheriff_pipeline.postgres import application_relation, database_error
from sheriff_pipeline.transactions.market_snapshot import export_csv, write_json
from sheriff_pipeline.transactions.snapshot import enforce_read_only


def inventory_snapshot(engine: Engine, folder: Path) -> Path:
    """Freeze approved links and document metadata without production mutations."""
    try:
        return _inventory_snapshot(engine, folder)
    except SQLAlchemyError as exc:
        raise database_error("Read-only capstone inventory failed", exc) from None


def _inventory_snapshot(engine: Engine, folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=False)
    with engine.connect() as connection, connection.begin():
        enforce_read_only(connection)
        clock = connection.execute(
            text(
                "SELECT pg_current_snapshot()::text,current_timestamp,current_setting('transaction_read_only')"
            )
        ).one()
        links, docs, properties = (
            application_relation(connection, name)
            for name in (
                "historical_enriched_sale_properties",
                "source_documents",
                "properties",
            )
        )
        queries = {
            "documents": f"SELECT id,source_url,document_type,sale_date,published_at,content_hash,storage_path,is_current FROM {docs} ORDER BY id",
            "approved": f"""SELECT DISTINCT h.property_id,h.county_parid parcel_id,h.sale_property_id,h.source_document_id,
                h.document_type,h.sale_date auction,d.published_at::date publication,d.content_hash,
                h.municipality,h.current_municipality,h.case_number,h.sale_number,h.raw_parcel_id
                FROM {links} h JOIN {docs} d ON d.id=h.source_document_id
                JOIN {properties} p ON p.id=h.property_id AND p.is_active
                WHERE h.property_id IS NOT NULL ORDER BY h.property_id,h.source_document_id,h.sale_property_id""",
            "identities": f"SELECT id property_id,county_parid parcel_id FROM {properties} WHERE is_active ORDER BY id",
        }
        for name, query in queries.items():
            export_csv(connection, query, folder / f"{name}.csv")
        write_json(
            folder / "manifest.json",
            {
                "snapshot": {
                    "id": str(clock[0]),
                    "at": clock[1],
                    "read_only": str(clock[2]),
                },
                "retrieved_at": datetime.now(UTC),
                "sha256": {p.name: file_hash(p) for p in folder.glob("*.csv")},
            },
        )
    return folder


class AssessmentMember(BaseModel):
    """Dated CSV member provenance; filenames never establish observation dates."""

    archive_path: Path
    archive_sha256: str
    member: str
    sha256: str
    url: str
    publication: datetime | None = None
    source_modified: datetime | None = None
    retrieved_at: datetime
    observed: str
    source_rows: int
    distinct_parcels: int
    matched_rows: int


def project_assessments(root: Path, inventory: Path, destination: Path) -> Path:
    """Extract exact approved-parcel memberships from all archived historical CSVs."""
    destination.mkdir(parents=True, exist_ok=False)
    members: list[AssessmentMember] = []
    seen: set[str] = set()
    with TemporaryDirectory(dir=destination) as temporary:
        work = Path(temporary)
        with duckdb.connect(str(work / "projection.duckdb")) as c:
            c.execute("SET threads=1")
            c.execute("SET memory_limit='512MB'")
            c.execute(
                "CREATE TABLE targets AS SELECT DISTINCT parcel_id FROM read_csv(?,all_varchar=true)",
                [str(inventory / "approved.csv")],
            )
            c.execute(
                "CREATE TABLE features(parcel_id VARCHAR,observed DATE,class_code VARCHAR,area BIGINT,municipality VARCHAR,source_hash VARCHAR)"
            )
            for metadata in sorted(
                (root / "raw/assessments/historical").glob("*/*/metadata.json")
            ):
                archive = Archive.model_validate_json(metadata.read_bytes())
                path = metadata.parent / archive.stored_filename
                if file_hash(path) != archive.sha256:
                    raise ValueError("Assessment archive hash mismatch")
                with (
                    ZipFile(path)
                    if path.suffix == ".zip"
                    else _SingleCsv(path) as contents
                ):
                    for name in contents.namelist():
                        if not name.lower().endswith(".csv"):
                            continue
                        extracted = work / "member.csv"
                        with (
                            contents.open(name) as source,
                            extracted.open("wb") as target,
                        ):
                            shutil.copyfileobj(source, target, 1024 * 1024)
                        digest = file_hash(extracted)
                        c.execute(
                            "CREATE OR REPLACE TABLE member AS SELECT PARID parcel_id,try_strptime(ASOFDATE,['%d-%b-%y','%m/%d/%Y','%Y-%m-%d','%Y-%m-%d %H:%M:%S'])::date observed,CLASS class_code,try_cast(FINISHEDLIVINGAREA AS BIGINT) area,MUNIDESC municipality FROM read_csv(?,all_varchar=true,header=true)",
                            [str(extracted)],
                        )
                        stats = rows(
                            c,
                            "SELECT count(*) n,count(distinct parcel_id) parcels,count(distinct observed) dates,min(observed)::varchar observed,count(*) FILTER(WHERE observed IS NULL) missing FROM member",
                        )[0]
                        if stats["dates"] != 1 or stats["missing"] != 0:
                            raise ValueError(
                                "Assessment member has ambiguous observation dates"
                            )
                        matched = rows(
                            c,
                            "SELECT count(*) n FROM member JOIN targets USING(parcel_id)",
                        )[0]["n"]
                        members.append(
                            AssessmentMember(
                                archive_path=path.resolve(),
                                archive_sha256=archive.sha256,
                                member=name,
                                sha256=digest,
                                url=archive.resource.url,
                                source_modified=archive.resource.last_modified,
                                retrieved_at=archive.retrieved_at,
                                observed=str(stats["observed"]),
                                source_rows=int(str(stats["n"])),
                                distinct_parcels=int(str(stats["parcels"])),
                                matched_rows=int(str(matched)),
                            )
                        )
                        if digest not in seen:
                            c.execute(
                                "INSERT INTO features SELECT m.*,? FROM member m JOIN targets USING(parcel_id)",
                                [digest],
                            )
                            seen.add(digest)
                        print(
                            f"Projected {name}: observation {stats['observed']}; {matched} approved-parcel rows",
                            flush=True,
                        )
            c.execute(
                "COPY (SELECT * FROM features ORDER BY parcel_id,observed,source_hash) TO ? (HEADER,FORMAT CSV)",
                [str(destination / "features.csv")],
            )
    write_json(
        destination / "manifest.json",
        {
            "version": "capstone-assessment-archive-v1",
            "inventory_sha256": file_hash(inventory / "manifest.json"),
            "features_sha256": file_hash(destination / "features.csv"),
            "members": [m.model_dump(mode="json") for m in members],
            "unique_csv_hashes": len(seen),
            "publication_note": "CKAN resource creation and modification do not establish member publication; publication left null when not documented. ASOFDATE defines observation.",
        },
    )
    return destination


class _SingleCsv:
    """Adapt a standalone CSV to the ZIP member stream interface."""

    def __init__(self, path: Path) -> None:
        self.path: Path = path

    def __enter__(self) -> "_SingleCsv":
        return self

    def __exit__(self, exc_type: object, exc: object, traceback: object) -> None:
        return None

    def namelist(self) -> list[str]:
        return [self.path.name]

    def open(self, name: str) -> BinaryIO:
        return self.path.open("rb")
