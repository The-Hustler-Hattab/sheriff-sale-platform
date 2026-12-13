"""Stream county records into temporary PostgreSQL staging and merge dated observations."""

import csv
import io
import logging
import re
import shutil
import tempfile
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from itertools import batched
from pathlib import Path
from time import perf_counter
from typing import Protocol, runtime_checkable

import psutil
from sqlalchemy import Date, Integer, Numeric, select, text
from sqlalchemy.engine import Connection
from sqlalchemy.orm import Session

from sheriff_pipeline.assessments.csv_layout import (
    csv_payload,
    file_hash,
    inspect_layout,
)
from sheriff_pipeline.assessments.history import (
    AssessmentValues,
    publish_assessment_source,
)
from sheriff_pipeline.assessments.models import (
    AssessmentSource,
    AssessmentStatus,
    PropertyAssessment,
)
from sheriff_pipeline.assessments.source import Archive, AssessmentError, newest
from sheriff_pipeline.postgres import (
    application_relation,
    exclusive_run,
    require_schema,
)

LOG = logging.getLogger(__name__)
FIELDS = tuple(AssessmentValues.model_fields)
BUSINESS = ", ".join(FIELDS)
ARCHIVE_ONLY = set(
    "ABATEMENTFLAG CARDNUMBER CHANGENOTICEADDRESS1 CHANGENOTICEADDRESS2 CHANGENOTICEADDRESS3 CHANGENOTICEADDRESS4 CLEANGREEN DEEDBOOK DEEDPAGE FARMSTEADFLAG LEGAL1 LEGAL2 LEGAL3 OWNERCODE OWNERDESC PREVSALEDATE PREVSALEDATE2 PREVSALEPRICE PREVSALEPRICE2 TAXSUBCODE TAXSUBCODE_DESC".split()
)
COLUMNS = PropertyAssessment.__table__.columns
REQUIRED_HEADER = (
    {str(COLUMNS[name].info["source"]) for name in FIELDS}
    | ARCHIVE_ONLY
    | {"PARID", "ASOFDATE"}
)


@dataclass(frozen=True)
class InputFile:
    """Immutable archived source and independently supplied completeness evidence."""

    path: Path
    digest: str
    archive: Archive | None
    expected: int | None
    resource_id: str
    source_url: str


def prepare_file(
    root: Path,
    path: Path,
    archive: Archive | None,
    expected: int | None,
    *,
    dry_run: bool,
) -> InputFile:
    """Verify official metadata or preserve an explicit local original by content hash."""
    path = path.resolve(strict=True)
    digest = file_hash(path)
    if archive is None and (path.parent / "metadata.json").is_file():
        archive = Archive.model_validate_json(
            (path.parent / "metadata.json").read_bytes()
        )
    if archive is None:
        previous = newest(root)
        if previous and previous[1].sha256 == digest:
            path, archive = previous
    if archive:
        if not dry_run and not (
            expected or archive.resource.record_count or archive.resource.size
        ):
            raise AssessmentError(
                "Completeness needs a publisher byte size or an independent --expected-records count."
            )
        if digest != archive.sha256 or path.stat().st_size != archive.bytes:
            raise AssessmentError(
                "Archived bytes differ from recorded source metadata."
            )
        if archive.resource.size is not None and archive.resource.size != archive.bytes:
            raise AssessmentError("Archive size differs from the publisher's size.")
        if (
            expected
            and archive.resource.record_count
            and expected != archive.resource.record_count
        ):
            raise AssessmentError("Expected count disagrees with publisher metadata.")
        return InputFile(
            path,
            digest,
            archive,
            expected or archive.resource.record_count,
            archive.resource.id,
            archive.resource.url,
        )
    if expected is None and not dry_run:
        raise AssessmentError(
            "Local files require --expected-records from an independent full-source count."
        )
    origin = path.as_uri()
    if not dry_run:
        dest = root / "raw" / "assessments" / "local" / digest / path.name
        dest.parent.mkdir(parents=True, exist_ok=True)
        if not dest.exists():
            with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as tmp:
                temp = Path(tmp.name)
            try:
                shutil.copyfile(path, temp)
                if file_hash(temp) != digest:
                    raise AssessmentError("Local source changed during archival.")
                temp.replace(dest)
            finally:
                temp.unlink(missing_ok=True)
        if file_hash(dest) != digest:
            raise AssessmentError("Local archive failed integrity verification.")
        path = dest
    return InputFile(path, digest, None, expected, "local-county-assessment", origin)


@lru_cache(maxsize=65536)
def _date(value: str) -> date:
    for pattern in ("%m-%d-%Y", "%d-%b-%y", "%Y-%m-%d", "%m/%d/%Y"):
        try:
            return datetime.strptime(value, pattern).date()
        except ValueError:
            continue
    raise ValueError("Invalid county date")


def _rows(path: Path, compression: str) -> Iterator[tuple[date, tuple[object, ...]]]:
    layout = inspect_layout(path, compression)
    header = set(layout.columns)
    if header != REQUIRED_HEADER:
        raise AssessmentError(
            f"Unexpected county layout. Missing {sorted(REQUIRED_HEADER - header)}, extra {sorted(header - REQUIRED_HEADER)}."
        )
    positions = {key: i for i, key in enumerate(layout.columns)}
    mapping = [
        (name, positions[COLUMNS[name].info["source"]], COLUMNS[name].type)
        for name in FIELDS
    ]
    with path.open(encoding=layout.encoding, newline="") as handle:
        reader = csv.reader(handle, delimiter=layout.delimiter, strict=True)
        next(reader)
        for line, row in enumerate(reader, 2):
            try:
                if len(row) != len(header):
                    raise ValueError("Unexpected column count")
                parcel = row[positions["PARID"]]
                if not re.fullmatch(r"[0-9A-Z]{16}", parcel):
                    raise ValueError("Invalid PARID")
                day = _date(row[positions["ASOFDATE"]].strip())
                values: dict[str, object] = {}
                for name, index, typ in mapping:
                    raw = row[index].strip()
                    if not raw:
                        continue
                    if isinstance(typ, Integer):
                        values[name] = int(raw)
                    elif isinstance(typ, Numeric):
                        values[name] = Decimal(raw)
                    elif isinstance(typ, Date):
                        values[name] = _date(raw)
                    else:
                        values[name] = raw
                record = AssessmentValues.model_validate(values)
                yield (
                    day,
                    (
                        parcel,
                        record.fingerprint(),
                        *(getattr(record, k) for k in FIELDS),
                    ),
                )
            except (ValueError, InvalidOperation) as exc:
                raise AssessmentError(
                    f"Invalid assessment at CSV row {line}: {exc}"
                ) from None


@runtime_checkable
class CopyCursor(Protocol):
    """Typed boundary around psycopg2's PostgreSQL COPY API."""

    def copy_expert(self, sql: str, file: io.StringIO) -> None: ...
    def close(self) -> None: ...


def _stage(
    c: Connection, src: InputFile, batch_size: int, report: dict[str, object]
) -> tuple[int, date]:
    if batch_size < 1:
        raise ValueError("Batch size must be positive")
    versions = application_relation(c, "property_assessments")
    c.execute(
        text(
            f"CREATE TEMP TABLE assessment_stage ON COMMIT DROP AS SELECT ''::text AS parid, record_hash,{BUSINESS} FROM {versions} WITH NO DATA"
        )
    )
    cursor: object = c.connection.cursor()
    if not isinstance(cursor, CopyCursor):
        raise AssessmentError("The configured PostgreSQL driver must support COPY.")
    count = 0
    day: date | None = None
    rss = psutil.Process()
    peak = rss.memory_info().rss
    try:
        with (
            tempfile.TemporaryDirectory() as directory,
            csv_payload(src.path, Path(directory)) as (path, kind),
        ):
            report["local_temporary_bytes"] = (
                path.stat().st_size if kind != "none" else 0
            )
            for batch in batched(_rows(path, kind), batch_size):
                buf = io.StringIO(newline="")
                writer = csv.writer(buf, quoting=csv.QUOTE_NOTNULL, lineterminator="\n")
                for observed, row in batch:
                    if day is None:
                        day = observed
                    if day != observed:
                        raise AssessmentError(
                            "Mixed ASOFDATE values in a county export."
                        )
                    writer.writerow(row)
                buf.seek(0)
                try:
                    cursor.copy_expert(
                        "COPY pg_temp.assessment_stage FROM STDIN WITH (FORMAT CSV)",
                        buf,
                    )
                except Exception as exc:
                    # COPY bypasses SQLAlchemy's DBAPI exception wrapper. Avoid logging row values.
                    state = getattr(exc, "pgcode", None)
                    if isinstance(state, str):
                        raise AssessmentError(
                            f"PostgreSQL rejected staging batch beginning at data row {count + 1} (SQLSTATE {state})."
                        ) from None
                    raise
                count += len(batch)
                peak = max(peak, rss.memory_info().rss)
                LOG.info("County staging: %d records", count)
    finally:
        cursor.close()
    if day is None or (src.expected is not None and count != src.expected):
        raise AssessmentError(
            f"County count reconciliation failed: staged {count}, expected {src.expected}."
        )
    if c.scalar(
        text(
            "SELECT EXISTS(SELECT parid FROM pg_temp.assessment_stage GROUP BY parid HAVING count(*)>1)"
        )
    ):
        raise AssessmentError("Duplicate county PARID in source.")
    if file_hash(src.path) != src.digest:
        raise AssessmentError("Source content changed while staging.")
    c.execute(text("ANALYZE pg_temp.assessment_stage"))
    report.update(
        peak_process_rss_bytes=peak,
        staging_relation_bytes=c.scalar(
            text("SELECT pg_total_relation_size('pg_temp.assessment_stage')")
        ),
    )
    return count, day


def storage(c: Connection) -> int:
    """Measure heap and indexes of the four ingestion-owned relations."""
    names = (
        "properties",
        "property_assessments",
        "assessment_observations",
        "assessment_source_documents",
    )
    return sum(
        int(
            c.execute(
                text("SELECT pg_total_relation_size(to_regclass(:name))"),
                {"name": application_relation(c, name)},
            ).scalar_one()
        )
        for name in names
    )


def _merge(
    c: Connection, day: date, source_id: int | None, count: int
) -> dict[str, int]:
    props, versions, members, sources = (
        application_relation(c, k)
        for k in (
            "properties",
            "property_assessments",
            "assessment_observations",
            "assessment_source_documents",
        )
    )
    params = {"day": day, "sid": source_id}

    def run(sql: str) -> None:
        c.execute(text(sql), params)

    run(f"""CREATE TEMP TABLE assessment_delta ON COMMIT DROP AS
        SELECT s.parid,p.id pid,a.id old_id,a.observed_until old_end,s.record_hash,
          (a.record_hash=s.record_hash) IS TRUE AS unchanged
        FROM pg_temp.assessment_stage s LEFT JOIN {props} p ON p.county_parid=s.parid
        LEFT JOIN {versions} a ON a.property_id=p.id AND a.observed_from<=:day
        AND (a.observed_until IS NULL OR a.observed_until>:day)""")
    run("ANALYZE pg_temp.assessment_delta")
    inserted, unchanged, total = c.execute(
        text(
            "SELECT count(*) FILTER(WHERE pid IS NULL),count(*) FILTER(WHERE unchanged),count(*) FROM pg_temp.assessment_delta"
        )
    ).one()
    if total != count:
        raise AssessmentError("Stage and interval counts differ.")
    if c.scalar(
        text(f"""SELECT EXISTS(SELECT 1 FROM pg_temp.assessment_delta x JOIN {members} m ON m.property_id=x.pid
    JOIN {sources} d ON d.id=m.assessment_source_document_id WHERE NOT x.unchanged AND d.assessment_as_of_date=:day)"""),
        params,
    ):
        raise AssessmentError(
            "Conflicting observations for the same county date require review."
        )
    result = {
        "total": count,
        "inserted": inserted,
        "updated": count - inserted - unchanged,
        "unchanged": unchanged,
    }
    if source_id is None:
        return result
    run(
        f"""INSERT INTO {props}(county_parid) SELECT parid FROM pg_temp.assessment_delta WHERE pid IS NULL"""
    )
    run(
        f"""UPDATE {props} p SET last_seen_at=now(),updated_at=now() FROM pg_temp.assessment_delta x WHERE x.pid=p.id"""
    )
    # Only changed parcels with a later membership need a split or an earlier start.
    run(f"""CREATE TEMP TABLE assessment_next ON COMMIT DROP AS
      SELECT DISTINCT ON (x.pid) x.pid,d.assessment_as_of_date next_day,d.id next_source,a.id next_id,a.record_hash next_hash
      FROM pg_temp.assessment_delta x JOIN {members} m ON m.property_id=x.pid
      JOIN {sources} d ON d.id=m.assessment_source_document_id AND d.assessment_as_of_date>:day
      JOIN {versions} a ON a.property_id=x.pid AND a.observed_from<=d.assessment_as_of_date
        AND (a.observed_until IS NULL OR a.observed_until>d.assessment_as_of_date)
      WHERE NOT x.unchanged ORDER BY x.pid,d.assessment_as_of_date,d.id""")
    run(f"""UPDATE {versions} a SET observed_until=:day,updated_at=now() FROM pg_temp.assessment_delta x
      WHERE x.old_id=a.id AND NOT x.unchanged""")
    run(f"""INSERT INTO {versions}(property_id,assessment_source_document_id,record_hash,observed_from,observed_until,{BUSINESS})
      SELECT n.pid,n.next_source,a.record_hash,n.next_day,x.old_end,{",".join("a." + k for k in FIELDS)}
      FROM pg_temp.assessment_next n JOIN pg_temp.assessment_delta x ON x.pid=n.pid AND x.old_id=n.next_id
      JOIN {versions} a ON a.id=n.next_id""")
    run(f"""UPDATE {versions} a SET observed_from=:day,assessment_source_document_id=:sid,updated_at=now()
      FROM pg_temp.assessment_next n JOIN pg_temp.assessment_delta x ON x.pid=n.pid
      WHERE a.id=n.next_id AND n.next_hash=x.record_hash""")
    run(f"""INSERT INTO {versions}(property_id,assessment_source_document_id,record_hash,observed_from,observed_until,{BUSINESS})
      SELECT p.id,:sid,s.record_hash,:day,n.next_day,{",".join("s." + k for k in FIELDS)}
      FROM pg_temp.assessment_stage s JOIN pg_temp.assessment_delta x USING(parid)
      JOIN {props} p ON p.county_parid=s.parid LEFT JOIN pg_temp.assessment_next n ON n.pid=p.id
      WHERE NOT x.unchanged AND n.next_hash IS DISTINCT FROM x.record_hash""")
    run(
        f"""INSERT INTO {members}(assessment_source_document_id,property_id) SELECT :sid,p.id FROM {props} p JOIN pg_temp.assessment_stage s ON s.parid=p.county_parid"""
    )
    reconciled = c.scalar(
        text(f"""SELECT count(*) FROM {members} m JOIN {versions} a ON a.property_id=m.property_id
      AND a.observed_from<=:day AND (a.observed_until IS NULL OR a.observed_until>:day)
      JOIN {props} p ON p.id=m.property_id JOIN pg_temp.assessment_stage s ON s.parid=p.county_parid AND s.record_hash=a.record_hash
      WHERE m.assessment_source_document_id=:sid"""),
        params,
    )
    if reconciled != count:
        raise AssessmentError(
            "Published membership, versions and staged fingerprints differ."
        )
    return result


def ingest(
    c: Connection, src: InputFile, *, dry_run: bool, batch_size: int = 4000
) -> dict[str, object]:
    """Register an attempt, stage and merge atomically, retaining failures separately."""
    started = perf_counter()
    report: dict[str, object] = {
        "sha256": src.digest,
        "dry_run": dry_run,
        "source_bytes": src.path.stat().st_size,
        "expected_records": src.expected,
        "publisher_bytes": src.archive.resource.size if src.archive else None,
        "archive_path": str(src.path),
    }
    with exclusive_run(c):
        require_schema(c)
        before = storage(c)
        c.commit()
        with Session(c, expire_on_commit=False) as session, session.begin():
            doc = session.scalars(
                select(AssessmentSource)
                .where(AssessmentSource.content_hash == src.digest)
                .order_by(
                    (
                        AssessmentSource.processing_status == AssessmentStatus.PROCESSED
                    ).desc(),
                    AssessmentSource.id,
                )
                .limit(1)
            ).first()
            if (
                doc
                and doc.processing_status == AssessmentStatus.PROCESSED
                and not dry_run
            ):
                if src.expected is not None and doc.total_records != src.expected:
                    raise AssessmentError(
                        "Expected count disagrees with the previously processed source."
                    )
                return {
                    **report,
                    "source_id": doc.id,
                    "already_processed": True,
                    "total": doc.total_records,
                }
            if not dry_run:
                if doc is None:
                    archive = src.archive
                    doc = AssessmentSource(
                        resource_id=src.resource_id,
                        content_hash=src.digest,
                        dataset_id=archive.dataset_id if archive else "local",
                        resource_name=archive.resource.name
                        if archive
                        else src.path.name,
                        source_url=src.source_url,
                        original_filename=archive.original_filename
                        if archive
                        else src.path.name,
                        file_format=src.path.suffix,
                        storage_path=str(src.path.resolve()),
                        file_size_bytes=src.path.stat().st_size,
                        downloaded_at=archive.retrieved_at if archive else None,
                        source_modified_at=archive.resource.last_modified
                        if archive
                        else None,
                    )
                    session.add(doc)
                doc.total_records = src.expected or 0
                doc.processing_status = AssessmentStatus.PROCESSING
                doc.processing_started_at = datetime.now(UTC)
                doc.processing_completed_at = None
                doc.error_message = None
                session.flush()
            sid = doc.id if doc and not dry_run else None
        try:
            with c.begin():
                count, day = _stage(c, src, batch_size, report)
                LOG.info("Staged %d rows. Comparing county observations.", count)
                staged = perf_counter()
                changes = _merge(c, day, sid, count)
                report.update(changes)
                report["temporary_relation_bytes"] = c.scalar(
                    text("""SELECT sum(pg_total_relation_size(oid))::bigint FROM pg_class
                    WHERE relnamespace=pg_my_temp_schema() AND relname IN ('assessment_stage','assessment_delta','assessment_next')""")
                )
                LOG.info("Reconciled %d records. Finalizing source publication.", count)
                merged = perf_counter()
                if sid is not None:
                    with Session(c) as session:
                        saved = session.get_one(AssessmentSource, sid)
                        saved.assessment_as_of_date = day
                        saved.processing_status = AssessmentStatus.PROCESSED
                        saved.processing_completed_at = datetime.now(UTC)
                        saved.total_records = count
                        saved.inserted_records = changes["inserted"]
                        saved.updated_records = changes["updated"]
                        saved.unchanged_records = changes["unchanged"]
                        saved.failed_records = 0
                        session.flush()
                        report["published"] = publish_assessment_source(session, sid)
                        session.commit()
                report.update(
                    source_id=sid,
                    observation_date=day,
                    staging_seconds=staged - started,
                    merge_seconds=merged - staged,
                )
            elapsed = perf_counter() - started
            report.update(
                publication_seconds=perf_counter() - merged,
                duration_seconds=elapsed,
                records_per_second=count / elapsed,
                storage_growth_bytes=storage(c) - before,
            )
            return report
        except Exception as exc:
            if sid is not None:
                c.rollback()
                with Session(c) as session, session.begin():
                    saved = session.get_one(AssessmentSource, sid)
                    if saved.processing_status != AssessmentStatus.PROCESSING:
                        raise
                    saved.processing_status = AssessmentStatus.FAILED
                    saved.processing_completed_at = datetime.now(UTC)
                    saved.failed_records = int(
                        isinstance(exc, AssessmentError)
                        and str(exc).startswith("Invalid assessment at CSV row")
                    )
                    saved.error_message = (
                        str(exc)[:1500]
                        if isinstance(exc, (ValueError, csv.Error))
                        else type(exc).__name__
                    )
            raise
