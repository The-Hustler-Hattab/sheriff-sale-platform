"""Disk-backed import, inspection and quality analysis of the WPRDC export."""

import csv
import json
import shutil
import tempfile
import time
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path
from threading import Event, Thread

import duckdb
import psutil
from duckdb import DuckDBPyConnection

from sheriff_pipeline.assessments.csv_layout import Layout
from sheriff_pipeline.assessments.csv_layout import csv_payload as csv_payload
from sheriff_pipeline.assessments.csv_layout import file_hash as file_hash
from sheriff_pipeline.assessments.csv_layout import inspect_layout as inspect_layout
from sheriff_pipeline.assessments.source import AssessmentError, atomic_text

IDENTIFIERS = {
    "PARID",
    "ALT_ID",
    "PROPERTYZIP",
    "PROPERTYHOUSENUM",
    "PROPERTYUNIT",
    "PROPERTYFRACTION",
    "MUNICODE",
    "SCHOOLCODE",
    "NEIGHCODE",
    "TAXSUBCODE",
    "USECODE",
    "SALECODE",
    "DEEDBOOK",
    "DEEDPAGE",
    "CARDNUMBER",
}
NUMERIC = {
    "LOTAREA",
    "SALEPRICE",
    "PREVSALEPRICE",
    "PREVSALEPRICE2",
    "COUNTYBUILDING",
    "COUNTYLAND",
    "COUNTYTOTAL",
    "COUNTYEXEMPTBLDG",
    "LOCALBUILDING",
    "LOCALLAND",
    "LOCALTOTAL",
    "FAIRMARKETBUILDING",
    "FAIRMARKETLAND",
    "FAIRMARKETTOTAL",
    "STORIES",
    "YEARBLT",
    "TOTALROOMS",
    "BEDROOMS",
    "FULLBATHS",
    "HALFBATHS",
    "FIREPLACES",
    "BSMTGARAGE",
    "FINISHEDLIVINGAREA",
    "TAXYEAR",
}
DATES = {"RECORDDATE", "SALEDATE", "PREVSALEDATE", "PREVSALEDATE2", "ASOFDATE"}
CLASS_CODES = ("R", "U", "I", "C", "O", "G", "F")
COUNTY_PATTERN = "[0-9]{4}[A-Z][0-9A-Z]{11}"
# The WPRDC use description names vacant land explicitly. Class alone is not vacancy.
VACANCY = "upper(trim(USEDESC)) IN ('VACANT LAND','VACANT COMMERCIAL LAND','VACANT INDUSTRIAL LAND','>10 ACRES VACANT')"
COLUMN_NAMES = "Field Name"
NULL_SENTINEL = "\x01__absent_csv_value__\x01"


@dataclass(frozen=True)
class Warehouse:
    """Location and provenance of a reproducible analytical copy."""

    path: Path
    sha256: str
    layout: Layout
    archive_size: int
    rejected_rows: int
    build_seconds: float


@dataclass(frozen=True)
class Field:
    """Definitions published in the WPRDC data dictionary."""

    name: str
    label: str
    definition: str
    declared_type: str


@dataclass
class Measurement:
    """Measured wall time, process RSS and DuckDB spill usage."""

    peak_rss_bytes: int = 0
    peak_temp_bytes: int = 0
    seconds: float = 0


@contextmanager
def measured(spill: Path) -> Iterator[Measurement]:
    """Sample process RSS and query spill files every 100 milliseconds."""
    result = Measurement()
    stop = Event()
    process = psutil.Process()
    start = time.perf_counter()

    def sample() -> None:
        while True:
            result.peak_rss_bytes = max(
                result.peak_rss_bytes, process.memory_info().rss
            )
            size = 0
            for file in spill.rglob("*.tmp"):
                try:
                    size += file.stat().st_size
                except FileNotFoundError:
                    continue
            result.peak_temp_bytes = max(size, result.peak_temp_bytes)
            if stop.wait(0.1):
                break

    thread = Thread(target=sample, daemon=True)
    thread.start()
    try:
        yield result
    finally:
        stop.set()
        thread.join()
        result.seconds = round(time.perf_counter() - start, 3)


def identifier(name: str) -> str:
    """Quote an observed column identifier independently of user filters."""
    return '"' + name.replace('"', '""') + '"'


def _limits(
    connection: DuckDBPyConnection, memory_mb: int, threads: int, spill: Path
) -> None:
    connection.execute("SET memory_limit = ?", [f"{memory_mb}MB"])
    connection.execute("SET threads = ?", [threads])
    connection.execute("SET temp_directory = ?", [str(spill)])


def build(
    path: Path, derived: Path, memory_mb: int, threads: int, digest: str | None = None
) -> Warehouse:
    """Create a reusable all-text DuckDB copy. Keep any malformed-row count explicit."""
    start = time.perf_counter()
    digest = digest or file_hash(path)
    folder = derived / digest
    destination = folder / "assessment.duckdb"
    marker = folder / "warehouse.json"
    if destination.is_file() and marker.is_file():
        metadata = json.loads(marker.read_text(encoding="utf-8"))
        return Warehouse(
            destination,
            digest,
            Layout(**metadata["layout"]),
            int(metadata["archive_size"]),
            int(metadata["rejected_rows"]),
            float(metadata["build_seconds"]),
        )
    folder.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="build-", dir=folder) as scratch:
        stage = Path(scratch)
        with csv_payload(path, stage) as (data, compression):
            layout = inspect_layout(data, compression)
            if layout.encoding == "utf-16":
                utf8 = stage / "utf8.csv"
                with (
                    data.open(encoding="utf-16", newline="") as source,
                    utf8.open("w", encoding="utf-8", newline="") as target,
                ):
                    shutil.copyfileobj(source, target, 1024 * 1024)
                data = utf8
            work = stage / "assessment.duckdb"
            with duckdb.connect(str(work)) as connection:
                # Stable original row order is needed by report and explorer paging.
                _limits(connection, memory_mb, threads, stage / "spill")
                columns = {name: "VARCHAR" for name in layout.columns}
                connection.execute(
                    """CREATE TABLE assessment AS
                    SELECT row_number() OVER () AS _source_row, *
                    FROM read_csv(?, header=true, auto_detect=false, columns=?, delim=?,
                        quote='"', escape='"', nullstr=?, strict_mode=true,
                        store_rejects=true, parallel=false)""",
                    [str(data), columns, layout.delimiter, NULL_SENTINEL],
                )
                errors = scalar(
                    connection, "SELECT count(DISTINCT line) FROM reject_errors"
                )
                if not scalar(connection, "SELECT count(*) FROM assessment"):
                    raise AssessmentError(
                        "The assessment CSV contains no valid records."
                    )
            if not destination.exists():
                work.replace(destination)
            if not marker.exists():
                atomic_text(
                    marker,
                    json.dumps(
                        {
                            "layout": asdict(layout),
                            "archive_size": path.stat().st_size,
                            "rejected_rows": errors,
                            "build_seconds": round(time.perf_counter() - start, 3),
                        }
                    ),
                )
    return Warehouse(
        destination,
        digest,
        layout,
        path.stat().st_size,
        errors,
        round(time.perf_counter() - start, 3),
    )


@contextmanager
def open_warehouse(
    path: Path, memory_mb: int, threads: int
) -> Iterator[DuckDBPyConnection]:
    """Open immutable local assessment data with bounded, isolated scratch storage."""
    with tempfile.TemporaryDirectory(prefix="query-", dir=path.parent) as tmp:
        with duckdb.connect(str(path), read_only=True) as connection:
            _limits(connection, memory_mb, threads, Path(tmp))
            yield connection


def scalar(
    connection: DuckDBPyConnection, query: str, parameters: Sequence[object] = ()
) -> int:
    """Get an integer count."""
    result = connection.execute(query, parameters).fetchone()
    return int(result[0]) if result else 0


def rows(
    connection: DuckDBPyConnection, query: str, parameters: Sequence[object] = ()
) -> list[dict[str, object]]:
    """Return only bounded metadata or aggregate queries as records."""
    result = connection.execute(query, parameters)
    names = [item[0] for item in result.description]
    return [dict(zip(names, row, strict=True)) for row in result.fetchall()]


def load_dictionary(path: Path | None) -> dict[str, Field]:
    """Load official definitions from the archived dictionary if available."""
    if path is None or not path.is_file():
        return {}
    with path.open(encoding="utf-8-sig", newline="") as source:
        return {
            line[COLUMN_NAMES].strip(): Field(
                line[COLUMN_NAMES].strip(),
                line["Field Description"].strip(),
                line["Additional Data Details"].strip(),
                line["Data Type and Length"].strip(),
            )
            for line in csv.DictReader(source)
            if line.get(COLUMN_NAMES)
        }


def data_type(
    column: str, numeric: int, dated: int, nonblank: int, declared: str = ""
) -> str:
    """Infer compatible scalar types while treating codes as strings."""
    if column in IDENTIFIERS or column.endswith(("_ID", "ZIP", "CODE", "FLAG", "DESC")):
        return "text"
    if column in NUMERIC:
        return "numeric"
    if column in DATES:
        return "date"
    if declared.startswith("A"):
        return "text"
    if nonblank > 0 and numeric == nonblank:
        return "numeric"
    if nonblank > 0 and dated == nonblank:
        return "date"
    return "text"


def date_value(value: str) -> str:
    """Accept verified source formats and ISO dates without interpreting ambiguous day order."""
    return f"""CASE WHEN regexp_full_match({value},
        '[0-9]{{4}}-[0-9]{{2}}-[0-9]{{2}}( .*)?|[0-9]{{1,2}}/[0-9]{{1,2}}/[0-9]{{4}}( .*)?|[0-9]{{1,2}}-[0-9]{{1,2}}-[0-9]{{4}}|[0-9]{{1,2}}-[A-Za-z]{{3}}-([0-9]{{2}}|[0-9]{{4}})')
        THEN try_strptime({value}, ['%Y-%m-%d','%Y-%m-%d %H:%M:%S','%m/%d/%Y',
        '%m/%d/%Y %H:%M:%S','%m-%d-%Y','%d-%b-%y','%d-%b-%Y'])::DATE END"""


def numeric_value(value: str) -> str:
    """Parse decimal values without lossy monetary conversion."""
    return f"try_cast(nullif(trim({value}), '') AS DECIMAL(26,6))"


def column_profile(
    connection: DuckDBPyConnection, source: str, name: str, definition: Field | None
) -> dict[str, object]:
    """Profile one field using exact DuckDB aggregates and documented date parsers."""
    quoted = identifier(name)
    value = f"nullif(trim({quoted}), '')"
    numeric = numeric_value(quoted)
    date = date_value(value)
    counts = connection.execute(
        f"""SELECT count(*), count({value}), count(*) FILTER (WHERE {quoted} IS NOT NULL AND {value} IS NULL),
        count(DISTINCT {value}), min(length({value})), max(length({value})), count({numeric}), count({date})
        FROM {source}"""
    ).fetchone()
    if counts is None:
        raise AssessmentError("A column profile query returned no summary.")
    (
        total,
        filled,
        blank,
        distinct,
        minimum_length,
        maximum_length,
        numeric_count,
        date_count,
    ) = counts
    inferred = data_type(
        name,
        numeric_count,
        date_count,
        filled,
        definition.declared_type if definition else "",
    )
    summary: dict[str, object] = {
        "column": name,
        "label": definition.label if definition else name,
        "official_definition": definition.definition if definition else None,
        "declared_type": definition.declared_type if definition else None,
        "inferred_type": inferred,
        "recommended_postgres_type": inferred,
        "records": total,
        "non_null": filled,
        "null": total - filled,
        "null_percentage": round(100 * (total - filled) / total, 4) if total else None,
        "blank": blank,
        "distinct": distinct,
        "distinct_percentage": round(100 * distinct / filled, 4) if filled else None,
        "min_length": minimum_length,
        "max_length": maximum_length,
        "most_frequent": rows(
            connection,
            f"""SELECT {value} AS value, count(*) AS records FROM {source}
                         WHERE {value} IS NOT NULL GROUP BY 1 ORDER BY 2 DESC, 1 LIMIT 8""",
        ),
        "examples": [
            item["value"]
            for item in rows(
                connection,
                f"SELECT {value} AS value FROM {source} WHERE {value} IS NOT NULL LIMIT 3",
            )
        ],
    }
    if inferred == "numeric":
        summary.update(
            rows(
                connection,
                f"""SELECT min(x) AS minimum, max(x) AS maximum, avg(x) AS mean,
            median(x) AS median, stddev_pop(x) AS standard_deviation, quantile_cont(x, .25) AS p25,
            quantile_cont(x, .75) AS p75, quantile_cont(x, .95) AS p95, quantile_cont(x, .99) AS p99,
            count(*) FILTER (WHERE x=0) AS zero, count(*) FILTER (WHERE x<0) AS negative,
            count(*) FILTER (WHERE x IS NULL AND v IS NOT NULL) AS invalid
            FROM (SELECT {numeric} x, {value} v FROM {source})""",
            )[0]
        )
    elif inferred == "date":
        summary.update(
            rows(
                connection,
                f"""SELECT min(x) AS minimum, max(x) AS maximum,
            count(*) FILTER (WHERE x IS NULL AND v IS NOT NULL) AS invalid
            FROM (SELECT {date} x, {value} v FROM {source})""",
            )[0]
        )
    else:
        summary.update(
            rows(
                connection,
                f"SELECT min({value}) AS minimum, max({value}) AS maximum FROM {source}",
            )[0]
        )
    return summary


def profile(
    connection: DuckDBPyConnection,
    columns: list[str],
    definitions: dict[str, Field],
    sample: int | None,
) -> list[dict[str, object]]:
    """Return one profile per source field, preserving header order."""
    if sample:
        connection.execute(
            "CREATE TEMP TABLE profile_sample AS SELECT * FROM assessment ORDER BY _source_row LIMIT ?",
            [sample],
        )
    source = "profile_sample" if sample else "assessment"
    return [
        column_profile(connection, source, column, definitions.get(column))
        for column in columns
    ]


def quality(
    connection: DuckDBPyConnection, columns: list[str], year: int
) -> dict[str, object]:
    """Measure exact quality outcomes in groups with verified classification semantics."""
    present = set(columns)
    scopes = {"all": "true"}
    if "CLASS" in present:
        scopes.update(residential="CLASS='R'", commercial="CLASS='C'")
    if {"USECODE", "USEDESC"} <= present:
        scopes["vacant_land"] = "USECODE IN ('100','110','300','400') AND " + VACANCY
        if "CLASS" in present:
            scopes["residential_nonvacant"] = (
                "CLASS='R' AND NOT coalesce((" + scopes["vacant_land"] + "), false)"
            )
    checks: dict[str, str] = {}
    for column in (
        "PARID",
        "PROPERTYADDRESS",
        "BEDROOMS",
        "FULLBATHS",
        "HALFBATHS",
        "FINISHEDLIVINGAREA",
        "LOTAREA",
        "YEARBLT",
        "COUNTYLAND",
        "COUNTYBUILDING",
        "COUNTYTOTAL",
        "SALEPRICE",
    ):
        if column in present:
            checks[f"missing_{column.lower()}"] = f"nullif(trim({column}), '') IS NULL"
    for column in NUMERIC & present:
        number = numeric_value(column)
        checks[f"negative_{column.lower()}"] = f"{number}<0"
    for column in DATES & present:
        value = f"nullif(trim({column}), '')"
        checks[f"invalid_{column.lower()}"] = (
            f"{value} IS NOT NULL AND {date_value(value)} IS NULL"
        )
    if "YEARBLT" in present:
        checks["construction_year_outside_review_bounds"] = (
            f"{numeric_value('YEARBLT')} NOT BETWEEN 1600 AND {year}"
        )
    if "PROPERTYHOUSENUM" in present:
        checks["zero_house_number"] = "trim(PROPERTYHOUSENUM)='0'"
    if "CLASS" in present:
        permitted = ", ".join(repr(code) for code in CLASS_CODES)
        checks["unexpected_class"] = (
            f"nullif(trim(CLASS), '') IS NOT NULL AND CLASS NOT IN ({permitted})"
        )
    if {"COUNTYTOTAL", "COUNTYLAND", "COUNTYBUILDING"} <= present:
        checks["county_component_disagreement"] = (
            f"{numeric_value('COUNTYTOTAL')} <> {numeric_value('COUNTYLAND')} + {numeric_value('COUNTYBUILDING')}"
        )
    checks["noncanonical_parcel"] = (
        f"nullif(trim(PARID), '') IS NOT NULL AND NOT regexp_full_match(PARID, '{COUNTY_PATTERN}')"
    )
    projection = ", ".join(
        f"count(*) FILTER (WHERE {predicate}) AS {name}"
        for name, predicate in checks.items()
    )
    outcomes: dict[str, object] = {
        scope: rows(
            connection,
            f"SELECT count(*) AS records, {projection} FROM assessment WHERE {where}",
        )[0]
        for scope, where in scopes.items()
    }
    duplicate = rows(
        connection,
        """SELECT count(*) AS keys, coalesce(sum(n-1),0) AS excess_rows
        FROM (SELECT count(*) n FROM assessment WHERE nullif(trim(PARID),'') IS NOT NULL
            GROUP BY PARID HAVING count(*)>1)""",
    )[0]
    record = "row(" + ", ".join(identifier(name) for name in columns) + ")"
    duplicates = scalar(
        connection,
        f"""WITH signatures AS (
      SELECT _source_row, hash({record}) AS signature FROM assessment
    ), candidate_keys AS (
      SELECT signature FROM signatures GROUP BY 1 HAVING count(*)>1
    ), candidates AS (
      SELECT a.* EXCLUDE (_source_row) FROM assessment a
        JOIN signatures s USING(_source_row) JOIN candidate_keys k USING(signature)
    ) SELECT (SELECT count(*) FROM candidates)
            - (SELECT count(*) FROM (SELECT DISTINCT * FROM candidates))""",
    )
    outcomes["duplicate_parcel_ids"] = duplicate
    outcomes["duplicate_original_rows"] = duplicates
    missing_projection = ", ".join(
        f"count(*) FILTER (WHERE nullif(trim({identifier(name)}),'') IS NULL) AS {identifier(name)}"
        for name in columns
    )
    outcomes["column_missing"] = {
        scope: rows(
            connection,
            f"SELECT {missing_projection} FROM assessment WHERE {scopes[scope]}",
        )[0]
        for scope in ("all", "residential")
        if scope in scopes
    }
    distributions: dict[str, list[dict[str, object]]] = {}
    for scope, where in scopes.items():
        if scope not in {"all", "residential"}:
            continue
        for field in (
            "CLASS",
            "MUNIDESC",
            "BEDROOMS",
            "FULLBATHS",
            "HALFBATHS",
            "YEARBLT",
            "FINISHEDLIVINGAREA",
            "COUNTYTOTAL",
        ):
            if field not in present:
                continue
            step = 500 if field == "FINISHEDLIVINGAREA" else 50000
            group = (
                f"floor({numeric_value(field)}/{step})::BIGINT*{step}"
                if field in {"FINISHEDLIVINGAREA", "COUNTYTOTAL"}
                else f"nullif(trim({field}), '')"
            )
            distributions[f"{scope}.{field}"] = rows(
                connection,
                f"SELECT {group} AS bucket, count(*) AS records FROM assessment WHERE {where} GROUP BY 1 ORDER BY records DESC, bucket LIMIT 180",
            )
    outcomes["distributions"] = distributions
    if "ASOFDATE" in present:
        outcomes["asofdate"] = rows(
            connection,
            "SELECT ASOFDATE AS value,count(*) AS records FROM assessment GROUP BY 1 ORDER BY 2 DESC LIMIT 10",
        )
    if "TAXYEAR" in present:
        outcomes["taxyear"] = rows(
            connection,
            "SELECT TAXYEAR AS value,count(*) AS records FROM assessment GROUP BY 1 ORDER BY 2 DESC LIMIT 10",
        )
    return outcomes
