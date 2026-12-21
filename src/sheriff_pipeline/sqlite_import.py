"""Read-only SQLite import with batched comparison and atomic PostgreSQL publication."""

import re
import sqlite3
from collections.abc import Iterator, Sequence
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from enum import Enum as PythonEnum
from pathlib import Path
from time import perf_counter

from pydantic import BaseModel, Field, TypeAdapter
from sqlalchemy import (
    Boolean,
    Column,
    Date,
    DateTime,
    Enum,
    Integer,
    Numeric,
    Table,
    func,
    select,
    text,
    tuple_,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.engine import Connection, RowMapping
from sqlalchemy.exc import SQLAlchemyError

from sheriff_pipeline.database import Base
from sheriff_pipeline.postgres import (
    CURRENT_VIEW,
    SHERIFF_TABLES,
    DatabaseError,
    application_relation,
    database_error,
    exclusive_run,
    require_schema,
)

BATCH_SIZE = 500
MAX_DIAGNOSTICS = 30
PARCEL_IDS = TypeAdapter(list[str])
type Cell = str | int | bool | date | datetime | Decimal | list[str] | None
type SourceRow = dict[str, Cell]


class TableMigration(BaseModel):
    """Counts and verification outcome for one imported table."""

    source_table: str
    source_count: int = 0
    destination_count: int = 0
    inserted: int = 0
    would_insert: int = 0
    skipped: int = 0
    conflicts: int = 0
    failed: int = 0
    validation: str = "pending"


class MigrationReport(BaseModel):
    """Outcome and diagnostics for one SQLite migration invocation."""

    source: str
    dry_run: bool
    validation: str = "pending"
    tables: list[TableMigration] = Field(default_factory=list)
    source_current_sales: int | None = None
    matched_current_sales: int | None = None
    diagnostics: list[str] = Field(default_factory=list)
    execution_duration_seconds: float = 0

    @property
    def ok(self) -> bool:
        """Whether the requested migration or validation completed successfully."""
        return self.validation in {"passed", "no_source"}


@dataclass(frozen=True)
class UniqueKey:
    """A logical record key enforced by a destination index."""

    names: tuple[str, ...]
    current: bool = False
    full_report: bool = False

    def includes(self, row: SourceRow) -> bool:
        """Return whether this key applies to the source row."""
        return (not self.current or row["is_current"] is True) and (
            not self.full_report or row["document_type"] in ("LISTINGS", "RESULTS")
        )


UNIQUE_KEYS: dict[str, tuple[UniqueKey, ...]] = {
    "source_documents": (
        UniqueKey(("source_url", "content_hash")),
        UniqueKey(("source_url", "sale_date", "document_type"), current=True),
        UniqueKey(("sale_date", "document_type"), current=True, full_report=True),
    ),
    "sale_records": (UniqueKey(("source_document_id", "sale_number", "case_number")),),
}


def _cell(column: Column[object], raw: object) -> Cell:
    if raw is None and column.nullable:
        return None
    kind = column.type
    if isinstance(kind, Boolean) and type(raw) is int and raw in (0, 1):
        return bool(raw)
    if isinstance(kind, Integer) and type(raw) is int:
        return raw
    if isinstance(kind, DateTime) and isinstance(raw, str):
        value = datetime.fromisoformat(raw)
        return value.astimezone(UTC) if value.tzinfo else value.replace(tzinfo=UTC)
    if isinstance(kind, Date) and isinstance(raw, str):
        return date.fromisoformat(raw)
    if isinstance(kind, Numeric) and isinstance(raw, str | int | float):
        money = Decimal(str(raw))
        if (
            money.is_finite()
            and 0 <= money < 10**12
            and money == money.quantize(Decimal("0.01"))
        ):
            return money
    if isinstance(kind, JSONB) and isinstance(raw, str):
        parcels = PARCEL_IDS.validate_json(raw, strict=True)
        if not any("\0" in parcel for parcel in parcels):
            return parcels
    if isinstance(raw, str) and isinstance(kind, Enum) and raw in kind.enums:
        return raw
    if isinstance(raw, str) and not isinstance(
        kind, Numeric | JSONB | Enum | Boolean | DateTime | Date | Integer
    ):
        if "\0" not in raw:
            return raw
    raise ValueError(f"Invalid value in column {column.name}")


def _legacy_columns(table: Table) -> list[Column[object]]:
    return [
        column
        for column in table.columns
        if column.name != "legal"
        and (
            table.name != "quarantine_records"
            or column.name not in {"category", "fingerprint"}
        )
    ]


def _normalize(table: Table, values: Sequence[object]) -> SourceRow:
    row = {
        column.name: _cell(column, raw)
        for column, raw in zip(_legacy_columns(table), values, strict=True)
    }
    if table.name == "source_documents":
        digest = row["content_hash"]
        if not isinstance(digest, str) or re.fullmatch(r"[0-9a-f]{64}", digest) is None:
            raise ValueError("Invalid SHA-256")
        _minimum(row, "file_size_bytes", 0)
        _minimum(row, "records_extracted", 0)
        _minimum(row, "page_count", 1)
        if row["is_current"] and row["sale_date"] is None:
            raise ValueError("Current source document lacks the auction date")
    if table.name in {"sale_records", "quarantine_records"}:
        _minimum(row, "source_page_number", 1)
    if table.name == "sale_records":
        _minimum(row, "number_of_tracts", 0)
        first, last = row["source_page_number"], row["source_end_page_number"]
        if isinstance(first, int) and isinstance(last, int) and last < first:
            raise ValueError("Sale end page precedes its start page")
    return row


def _minimum(row: SourceRow, name: str, minimum: int) -> None:
    value = row[name]
    if isinstance(value, int) and value < minimum:
        raise ValueError(f"Value below {minimum} in {name}")


def _batches(
    source: sqlite3.Connection, table: Table
) -> Iterator[list[tuple[object, ...]]]:
    names = ", ".join(column.name for column in _legacy_columns(table))
    query = source.execute(f"SELECT {names} FROM {table.name} ORDER BY id")
    while rows := query.fetchmany(BATCH_SIZE):
        yield rows


def _note(report: MigrationReport, message: str) -> None:
    if len(report.diagnostics) < MAX_DIAGNOSTICS:
        report.diagnostics.append(message)


def _rows(
    batch: list[tuple[object, ...]],
    table: Table,
    summary: TableMigration,
    report: MigrationReport,
) -> list[SourceRow]:
    result: list[SourceRow] = []
    for raw in batch:
        try:
            result.append(_normalize(table, raw))
        except (ValueError, ArithmeticError) as exc:
            summary.failed += 1
            # Values are intentionally omitted. Validation exceptions may include data.
            field = (
                str(exc)
                if type(exc) is ValueError
                and str(exc).startswith(
                    (
                        "Invalid value in column ",
                        "Invalid SHA-256",
                        "Current source",
                        "Value below",
                        "Sale end",
                    )
                )
                else "invalid typed value"
            )
            _note(report, f"{table.name} ID {raw[0]}: {field}")
    return result


def _database_value(value: object) -> object:
    return value.name if isinstance(value, PythonEnum) else value


def _matches(source: SourceRow, actual: RowMapping) -> bool:
    return all(value == _database_value(actual[name]) for name, value in source.items())


def _by_id(
    connection: Connection, table: Table, rows: list[SourceRow]
) -> dict[object, RowMapping]:
    return {
        row["id"]: row
        for row in connection.execute(
            select(table).where(table.c.id.in_([row["id"] for row in rows]))
        ).mappings()
    }


def _key_collisions(
    connection: Connection, table: Table, rows: list[SourceRow]
) -> set[object]:
    collided: set[object] = set()
    for spec in UNIQUE_KEYS.get(table.name, ()):
        candidate_ids: dict[tuple[object, ...], object] = {
            tuple(row[name] for name in spec.names): row["id"]
            for row in rows
            if spec.includes(row)
        }
        if not candidate_ids:
            continue
        columns = [table.c[name] for name in spec.names]
        statement = select(*columns, table.c.id).where(
            tuple_(*columns).in_(list(candidate_ids))
        )
        if spec.current:
            statement = statement.where(table.c.is_current)
        if spec.full_report:
            statement = statement.where(
                table.c.document_type.in_(("LISTINGS", "RESULTS"))
            )
        for existing in connection.execute(statement):
            key = tuple(_database_value(value) for value in existing[:-1])
            if candidate_ids[key] != existing[-1]:
                collided.add(candidate_ids[key])
    return collided


def _source_count(source: sqlite3.Connection, name: str) -> int:
    row = source.execute(f"SELECT count(*) FROM {name}").fetchone()
    if row is None or not isinstance(row[0], int):
        raise DatabaseError(f"Cannot count rows in SQLite relation {name}.")
    return row[0]


def _target_count(connection: Connection, table: Table) -> int:
    return connection.execute(select(func.count()).select_from(table)).scalar_one()


def _validate_source(source: sqlite3.Connection, report: MigrationReport) -> None:
    integrity = source.execute("PRAGMA integrity_check").fetchall()
    if integrity != [("ok",)]:
        raise DatabaseError("SQLite failed its integrity check.")
    if source.execute("PRAGMA foreign_key_check").fetchone() is not None:
        raise DatabaseError("SQLite contains a foreign key violation.")
    for name in SHERIFF_TABLES:
        table = Base.metadata.tables[name]
        available = {row[1] for row in source.execute(f"PRAGMA table_info({name})")}
        expected = {column.name for column in _legacy_columns(table)}
        if available != expected:
            raise DatabaseError(
                f"SQLite relation {name} does not match the Phase 1 column set."
            )
        if source.execute(
            f"SELECT id FROM {name} GROUP BY id HAVING id IS NULL OR count(*) > 1 LIMIT 1"
        ).fetchone():
            raise DatabaseError(
                f"SQLite relation {name} has a missing or duplicated primary key."
            )
    for name, keys in UNIQUE_KEYS.items():
        for spec in keys:
            fields = ", ".join(spec.names)
            predicate = "WHERE is_current" if spec.current else ""
            if spec.full_report:
                predicate += " AND document_type IN ('LISTINGS', 'RESULTS')"
            if source.execute(
                f"SELECT 1 FROM {name} {predicate} GROUP BY {fields} HAVING count(*) > 1 LIMIT 1"
            ).fetchone():
                raise DatabaseError(
                    f"SQLite relation {name} contains duplicate logical records."
                )
    expected_sql = "SELECT r.* FROM sale_records r JOIN source_documents d ON d.id = r.source_document_id WHERE d.is_current"
    for left, right in (
        (expected_sql, f"SELECT * FROM {CURRENT_VIEW}"),
        (f"SELECT * FROM {CURRENT_VIEW}", expected_sql),
    ):
        if source.execute(f"{left} EXCEPT {right} LIMIT 1").fetchone() is not None:
            raise DatabaseError(
                "The SQLite current sale view differs from its published source documents."
            )
    report.source_current_sales = _source_count(source, CURRENT_VIEW)
    expected_count = source.execute(
        f"SELECT count(*) FROM ({expected_sql})"
    ).fetchone()[0]
    if report.source_current_sales != expected_count:
        raise DatabaseError("The SQLite current sale view contains duplicated records.")


def _plan_table(
    source: sqlite3.Connection,
    connection: Connection,
    table: Table,
    summary: TableMigration,
    report: MigrationReport,
) -> None:
    for batch in _batches(source, table):
        rows = _rows(batch, table, summary, report)
        existing = _by_id(connection, table, rows)
        collisions = _key_collisions(connection, table, rows)
        for row in rows:
            rid = row["id"]
            actual = existing.get(rid)
            if rid in collisions or (actual is not None and not _matches(row, actual)):
                summary.conflicts += 1
                _note(
                    report,
                    f"{table.name} ID {rid}: different PostgreSQL row with the same ID or logical key",
                )
            elif actual is None:
                summary.would_insert += 1
            else:
                summary.skipped += 1
    summary.validation = "failed" if summary.failed or summary.conflicts else "planned"


def _advance_identity(connection: Connection, table: Table) -> None:
    largest = connection.scalar(select(func.max(table.c.id)))
    qualified_table = application_relation(connection, table.name)
    last = connection.scalar(
        text("""
        SELECT pg_sequence_last_value(
            pg_get_serial_sequence(:table, 'id')::regclass
        )
    """),
        {"table": qualified_table},
    )
    if isinstance(largest, int) and largest > 0 and (last is None or largest >= last):
        # RESTART is transactional. setval would survive a rolled-back import.
        connection.execute(
            text(
                f"ALTER TABLE {qualified_table} ALTER COLUMN id RESTART WITH {largest + 1}"
            )
        )


def _copy_table(
    source: sqlite3.Connection,
    connection: Connection,
    table: Table,
    summary: TableMigration,
) -> None:
    initial = summary.destination_count
    for batch in _batches(source, table):
        rows = [_normalize(table, row) for row in batch]
        existing = _by_id(connection, table, rows)
        missing = [row for row in rows if row["id"] not in existing]
        if missing:
            try:
                connection.execute(table.insert(), missing)
            except SQLAlchemyError:
                summary.failed += len(missing)
                summary.validation = "failed"
                raise
            summary.inserted += len(missing)
        actual = _by_id(connection, table, rows)
        for row in rows:
            match = actual.get(row["id"])
            if match is None or not _matches(row, match):
                summary.failed += 1
                summary.validation = "failed"
                raise DatabaseError(
                    f"Import verification failed for {table.name} ID {row['id']}."
                )
    if (
        summary.inserted != summary.would_insert
        or _target_count(connection, table) != initial + summary.inserted
    ):
        summary.validation = "failed"
        raise DatabaseError(f"PostgreSQL count verification failed for {table.name}.")
    if summary.inserted:
        _advance_identity(connection, table)
    summary.validation = "passed"


def _verify_view(
    source: sqlite3.Connection, connection: Connection, report: MigrationReport
) -> None:
    sales = application_relation(connection, "sale_records")
    view = application_relation(connection, CURRENT_VIEW)
    matched = 0
    matched_current = 0
    cursor = source.execute(f"""
        SELECT r.id, v.id IS NOT NULL
        FROM sale_records r LEFT JOIN {CURRENT_VIEW} v ON v.id = r.id ORDER BY r.id
    """)
    while rows := cursor.fetchmany(BATCH_SIZE):
        ids = [row[0] for row in rows]
        vals = connection.execute(
            text(f"""
            SELECT r.id, v.id IS NOT NULL, v.id IS NULL OR (to_jsonb(r) - 'legal') = to_jsonb(v)
            FROM {sales} r
            LEFT JOIN {view} v ON v.id = r.id WHERE r.id = ANY(:ids)
        """),
            {"ids": ids},
        ).all()
        found = {row[0]: (row[1], row[2]) for row in vals}
        if len(found) != len(vals):
            raise DatabaseError(
                "The PostgreSQL current sale view duplicates imported records."
            )
        for rid, current in rows:
            if rid in found:
                matched += 1
                visible, equivalent = found[rid]
                if current != visible or not equivalent:
                    raise DatabaseError(
                        f"Current sale view differs for imported record ID {rid}."
                    )
                matched_current += int(visible)
            elif not report.dry_run:
                raise DatabaseError(f"Sale record ID {rid} is missing after import.")
    summary = next(
        summary for summary in report.tables if summary.source_table == "sale_records"
    )
    expected = summary.skipped if report.dry_run else summary.source_count
    if matched != expected or (
        not report.dry_run and matched_current != report.source_current_sales
    ):
        raise DatabaseError("Current sale view verification failed its record counts.")
    report.matched_current_sales = matched_current


def _transfer(
    source: sqlite3.Connection, connection: Connection, report: MigrationReport
) -> None:
    _validate_source(source, report)
    require_schema(connection)
    if not report.dry_run:
        relations = ", ".join(
            application_relation(connection, name) for name in SHERIFF_TABLES
        )
        connection.execute(text(f"LOCK TABLE {relations} IN SHARE ROW EXCLUSIVE MODE"))
    for name in SHERIFF_TABLES:
        table = Base.metadata.tables[name]
        summary = TableMigration(
            source_table=name,
            source_count=_source_count(source, name),
            destination_count=_target_count(connection, table),
        )
        report.tables.append(summary)
        _plan_table(source, connection, table, summary, report)
    if any(item.validation == "failed" for item in report.tables):
        raise DatabaseError(
            "SQLite import preflight failed. No PostgreSQL rows were changed."
        )
    if not report.dry_run:
        for summary in report.tables:
            _copy_table(
                source, connection, Base.metadata.tables[summary.source_table], summary
            )
    _verify_view(source, connection, report)


def migrate_sqlite(
    source_path: Path, connection: Connection | None, *, dry_run: bool
) -> MigrationReport:
    """Compare and optionally import an immutable view of the original SQLite database."""
    clock = perf_counter()
    report = MigrationReport(source=str(source_path), dry_run=dry_run)
    try:
        if not source_path.is_file():
            report.validation = "no_source"
            report.diagnostics.append(
                "No SQLite database was found. There is nothing to migrate."
            )
            return report
        if connection is None:
            raise DatabaseError(
                "A validated PostgreSQL connection is required for the SQLite import."
            )
        with closing(
            sqlite3.connect(f"{source_path.resolve().as_uri()}?mode=ro", uri=True)
        ) as source:
            source.execute("PRAGMA query_only = ON")
            source.execute("BEGIN")
            with exclusive_run(connection), connection.begin():
                if dry_run:
                    connection.execute(
                        text(
                            "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"
                        )
                    )
                _transfer(source, connection, report)
        report.validation = "passed"
        for summary in report.tables:
            summary.destination_count += summary.inserted
            summary.validation = "passed"
    except (
        DatabaseError,
        SQLAlchemyError,
        sqlite3.Error,
        OSError,
        ValueError,
        ArithmeticError,
    ) as exc:
        report.validation = "failed"
        if isinstance(exc, DatabaseError):
            report.diagnostics.append(str(exc))
        elif isinstance(exc, SQLAlchemyError):
            report.diagnostics.append(
                str(database_error("PostgreSQL import failed and was rolled back", exc))
            )
        else:
            report.diagnostics.append(
                f"SQLite import failed and was rolled back ({type(exc).__name__})."
            )
        for summary in report.tables:
            if summary.validation != "failed":
                summary.validation = "rolled_back" if summary.inserted else "unapplied"
            summary.inserted = 0
    finally:
        report.execution_duration_seconds = round(perf_counter() - clock, 3)
    return report
