"""Bounded dashboard queries against versioned assessment files."""

import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

import streamlit as st
from duckdb import Error as DuckError

from sheriff_pipeline.assessments.analysis import (
    identifier,
    open_warehouse,
    rows,
    scalar,
)
from sheriff_pipeline.assessments.commands import latest_report, reports_root
from sheriff_pipeline.assessments.source import AssessmentError, newest

PAGE_SIZE = 25
EXPLORER_COLUMNS = (
    "PARID",
    "PROPERTYHOUSENUM",
    "PROPERTYADDRESS",
    "MUNIDESC",
    "PROPERTYZIP",
    "CLASS",
    "USEDESC",
    "COUNTYTOTAL",
    "FINISHEDLIVINGAREA",
)


@dataclass(frozen=True)
class ExplorerFilters:
    """Filters applied before bounded pagination."""

    parcel: str = ""
    address: str = ""
    municipality: str = ""
    zip_code: str = ""
    classification: str = ""


def mapping(value: object) -> dict[str, object]:
    """Read a JSON object only when it is an object."""
    if not isinstance(value, dict):
        return {}
    return {str(key): item for key, item in value.items()}


def records(value: object) -> list[dict[str, object]]:
    """Return JSON rows or an empty collection."""
    return (
        [mapping(item) for item in value if isinstance(item, dict)]
        if isinstance(value, list)
        else []
    )


def current_digest(root: Path) -> str | None:
    """Resolve the currently selected local bulk version."""
    archive = newest(root)
    return archive[1].sha256 if archive else None


def current_report(
    root: Path, name: str
) -> tuple[dict[str, object], Path | None, bool]:
    """Select the matching current version first and flag an older fallback."""
    folder = reports_root(root)
    digest = current_digest(root)
    picked = latest_report(folder, name, digest=digest)
    if picked is None and digest:
        old = latest_report(folder, name)
        return (
            (_read_json(old, old.stat().st_mtime_ns), old, True)
            if old
            else ({}, None, False)
        )
    return (
        (_read_json(picked, picked.stat().st_mtime_ns), picked, False)
        if picked
        else ({}, None, False)
    )


@st.cache_data(ttl=60, max_entries=36, show_spinner=False)
def _read_json(path: Path, stamp: int) -> dict[str, object]:
    return mapping(json.loads(path.read_bytes()))


def warehouse_path(root: Path) -> Path | None:
    """Find the disk-backed copy of the currently archived version."""
    digest = current_digest(root)
    if digest is None:
        return None
    path = root / "derived" / "assessments" / digest / "assessment.duckdb"
    return path if path.is_file() else None


@st.cache_data(
    ttl=30, max_entries=64, show_spinner="Reading the local assessment snapshot"
)
def search(
    path: Path,
    filters: ExplorerFilters,
    page_number: int,
    memory: int,
    threads: int,
) -> tuple[int, list[dict[str, object]]]:
    """Filter and page in DuckDB. Only requested rows leave the analytical engine."""
    try:
        with open_warehouse(path, memory, threads) as connection:
            existing = {
                item["column_name"] for item in rows(connection, "DESCRIBE assessment")
            }
            display = [
                identifier(name) for name in EXPLORER_COLUMNS if name in existing
            ]
            clauses = ["true"]
            params: list[object] = []
            for name, value, partial in (
                ("PARID", filters.parcel, True),
                ("PROPERTYADDRESS", filters.address, True),
                ("MUNIDESC", filters.municipality, False),
                ("PROPERTYZIP", filters.zip_code, False),
                ("CLASS", filters.classification, False),
            ):
                if not value.strip() or name not in existing:
                    continue
                field = identifier(name)
                if name == "PROPERTYADDRESS" and "PROPERTYHOUSENUM" in existing:
                    fraction = (
                        "nullif(trim(PROPERTYFRACTION),'')"
                        if "PROPERTYFRACTION" in existing
                        else "NULL"
                    )
                    field = f"concat_ws(' ',nullif(trim(PROPERTYHOUSENUM),''),{fraction},PROPERTYADDRESS)"
                clauses.append(
                    f"contains(upper({field}), upper(?))"
                    if partial
                    else f"upper(trim({field}))=upper(?)"
                )
                params.append(value.strip())
            suffix = " WHERE " + " AND ".join(clauses)
            total = scalar(
                connection, "SELECT count(*) FROM assessment" + suffix, params
            )
            projection = ", ".join(["_source_row", *display])
            data = rows(
                connection,
                f"SELECT {projection} FROM assessment {suffix} ORDER BY _source_row LIMIT ? OFFSET ?",
                [*params, PAGE_SIZE, (page_number - 1) * PAGE_SIZE],
            )
            return total, data
    except DuckError:
        raise AssessmentError(
            "The assessment copy could not be read. Rerun the local assessment profile."
        ) from None


@st.cache_data(ttl=30, max_entries=48, show_spinner=False)
def detail(path: Path, number: int, memory: int, threads: int) -> dict[str, object]:
    """Fetch one original county row by its stable local sequence."""
    with open_warehouse(path, memory, threads) as connection:
        found = rows(
            connection,
            "SELECT * EXCLUDE (_source_row) FROM assessment WHERE _source_row=?",
            [number],
        )
        return found[0] if found else {}


@st.cache_data(ttl=60, max_entries=24, show_spinner=False)
def evidence(
    path: Path, outcome: str, parcel: str, page: int, marker: int
) -> tuple[int, list[dict[str, object]]]:
    """Query the bounded local evidence CSV while preserving leading zeroes."""
    import duckdb

    source = "read_csv(?, header=true, all_varchar=true)"
    with duckdb.connect() as connection:
        clauses = ["true"]
        args: list[object] = [str(path)]
        if outcome and path.name == "parcel_match_details.csv":
            clauses.append("result=?")
            args.append(outcome)
        if parcel.strip():
            clauses.append("contains(upper(raw), upper(?))")
            args.append(parcel.strip())
        where = " AND ".join(clauses)
        total = scalar(connection, f"SELECT count(*) FROM {source} WHERE {where}", args)
        return total, rows(
            connection,
            f"SELECT * FROM {source} WHERE {where} ORDER BY raw LIMIT 25 OFFSET ?",
            [*args, (page - 1) * PAGE_SIZE],
        )


def text_value(record: Mapping[str, object], key: str) -> str:
    """Present a labeled field while keeping absent values visible."""
    item = record.get(key)
    return str(item) if item is not None and item != "" else "Unavailable"
