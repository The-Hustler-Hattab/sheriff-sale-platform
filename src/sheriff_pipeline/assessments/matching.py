"""Read-only sheriff profiling and set-based, nonpersistent parcel comparisons."""

import json
from datetime import date
from pathlib import Path

from duckdb import DuckDBPyConnection
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from sheriff_pipeline.assessments.analysis import identifier, rows
from sheriff_pipeline.assessments.identifiers import CANONICAL
from sheriff_pipeline.assessments.identifiers import ParcelForm as ParcelForm
from sheriff_pipeline.assessments.identifiers import ParcelKey as ParcelKey
from sheriff_pipeline.assessments.identifiers import parcel_key as parcel_key
from sheriff_pipeline.postgres import (
    application_relation,
    checked_connection,
    create_database_engine,
    database_error,
)
from sheriff_pipeline.settings import Settings


def _form(raw: str) -> str:
    return parcel_key(raw).form.value


def _key(raw: str) -> str:
    return parcel_key(raw).key or ""


def export_sheriff(settings: Settings, destination: Path, as_of: date) -> int:
    """Stream one SQL query in an enforced read-only PostgreSQL transaction."""
    engine = create_database_engine(settings.database_url(), settings.database_schema())
    count = 0
    try:
        with checked_connection(engine) as connection, connection.begin():
            connection.execute(
                text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            )
            connection.execute(text("SET LOCAL statement_timeout = '60s'"))
            properties = application_relation(connection, "sale_properties")
            sales = application_relation(connection, "sale_records")
            current = application_relation(connection, "current_sale_records")
            documents = application_relation(connection, "source_documents")
            query = text(f"""
                SELECT row_to_json(t)::text FROM (
                    SELECT p.id, s.sale_number, p.property_address AS address, p.municipality,
                           p.zip_code AS zip, p.parcel_ids,
                           c.id IS NOT NULL AS published,
                           coalesce(c.id IS NOT NULL AND d.document_type='LISTINGS' AND
                              s.sale_status='ACTIVE' AND s.sale_date >= :as_of, false) AS upcoming
                    FROM {properties} p
                    JOIN {sales} s ON s.id=p.sale_record_id
                    JOIN {documents} d ON d.id=s.source_document_id
                    LEFT JOIN {current} c ON c.id=s.id
                    ORDER BY p.id
                ) t
            """)
            with connection.execute(
                query.execution_options(stream_results=True), {"as_of": as_of}
            ) as result:
                with destination.open("w", encoding="utf-8", newline="\n") as output:
                    for row in result:
                        output.write(row[0] + "\n")
                        count += 1
    except SQLAlchemyError as exc:
        raise database_error(
            "Could not read sheriff sale assessment comparison input", exc
        ) from None
    finally:
        engine.dispose()
    return count


def load_sheriff(connection: DuckDBPyConnection, properties: Path, count: int) -> None:
    """Build local scope membership and preserve JSON array occurrence order."""
    projection = {
        "id": "BIGINT",
        "sale_number": "VARCHAR",
        "address": "VARCHAR",
        "municipality": "VARCHAR",
        "zip": "VARCHAR",
        "parcel_ids": "VARCHAR[]",
        "published": "BOOLEAN",
        "upcoming": "BOOLEAN",
    }
    if count:
        connection.execute(
            "CREATE TEMP TABLE sheriff AS SELECT * FROM read_json(?, format='newline_delimited', columns=?)",
            [str(properties), projection],
        )
    else:
        declaration = ", ".join(f'"{k}" {v}' for k, v in projection.items())
        connection.execute(f"CREATE TEMP TABLE sheriff ({declaration})")
    connection.create_function("parcel_form", _form, ["VARCHAR"], "VARCHAR")
    connection.create_function("parcel_lookup_key", _key, ["VARCHAR"], "VARCHAR")
    connection.execute("""CREATE TEMP TABLE occurrences AS
        SELECT p.id, p.published, p.upcoming, a.raw
        FROM sheriff p, unnest(p.parcel_ids) AS a(raw)""")
    connection.execute("""CREATE TEMP TABLE sheriff_ids AS
        SELECT raw, parcel_form(raw) AS form, nullif(parcel_lookup_key(raw),'') AS lookup_key
        FROM (SELECT DISTINCT raw FROM occurrences WHERE nullif(trim(raw),'') IS NOT NULL)""")
    connection.execute("""CREATE TEMP VIEW property_scopes AS
        SELECT 'historical' AS scope, * FROM sheriff
        UNION ALL SELECT 'published', * FROM sheriff WHERE published
        UNION ALL SELECT 'upcoming_active', * FROM sheriff WHERE upcoming""")
    connection.execute("""CREATE TEMP VIEW parcel_scopes AS
        SELECT 'historical' AS scope, * FROM occurrences
        UNION ALL SELECT 'published', * FROM occurrences WHERE published
        UNION ALL SELECT 'upcoming_active', * FROM occurrences WHERE upcoming""")


def _shape(field: str) -> str:
    return f"""concat(CASE WHEN {field}<>trim({field}) THEN 'outer whitespace: ' ELSE '' END,
        regexp_replace(regexp_replace(trim({field}), '[0-9]', '9', 'g'), '[A-Za-z]', 'A', 'g'))"""


def patterns(
    connection: DuckDBPyConnection, columns: list[str], *, sheriff: bool
) -> dict[str, object]:
    """Count observed structural patterns, including nonstandard lengths and suffixes."""
    result: dict[str, object] = {
        "county_patterns": rows(
            connection,
            f"""SELECT {_shape("PARID")} AS pattern,
            length(PARID) AS length, count(*) AS records, min(PARID) AS example
            FROM assessment GROUP BY 1,2 ORDER BY 3 DESC, 1""",
        ),
        "county_keys": rows(
            connection,
            f"""SELECT count(*) AS records,
            count(DISTINCT nullif(trim(PARID), '')) AS distinct_nonblank,
            count(*) FILTER (WHERE nullif(trim(PARID),'') IS NULL) AS missing,
            count(*) FILTER (WHERE regexp_full_match(PARID, '{CANONICAL}') AND right(PARID,6)<>'000000') AS nonzero_suffix,
            count(*) FILTER (WHERE PARID<>upper(PARID)) AS lowercase
            FROM assessment""",
        )[0],
    }
    if "ALT_ID" in columns:
        result["alternate_patterns"] = rows(
            connection,
            f"""SELECT {_shape("ALT_ID")} AS pattern,
            count(*) AS records, min(ALT_ID) AS example FROM assessment GROUP BY 1 ORDER BY 2 DESC, 1""",
        )
    if sheriff:
        result["sheriff_patterns"] = rows(
            connection,
            f"""SELECT p.scope, {_shape("p.raw")} AS pattern,
            count(*) AS occurrences, count(DISTINCT p.raw) AS distinct_identifiers,
            min(p.raw) AS example, s.form
            FROM parcel_scopes p LEFT JOIN sheriff_ids s ON p.raw=s.raw
            GROUP BY 1,2,6 ORDER BY 1,3 DESC,2""",
        )
        result["sheriff_scopes"] = rows(
            connection,
            """WITH counts AS (
                SELECT scope,id,count(*) AS occurrences,
                    count(*) FILTER (WHERE nullif(trim(raw),'') IS NOT NULL) AS nonblank,
                    count(DISTINCT CASE WHEN nullif(trim(raw),'') IS NOT NULL THEN raw END) AS distinct_within
                FROM parcel_scopes GROUP BY 1,2
            ), keys AS (
                SELECT scope,count(DISTINCT raw) FILTER (WHERE nullif(trim(raw),'') IS NOT NULL) AS distinct_raw_ids
                FROM parcel_scopes GROUP BY 1
            )
            SELECT p.scope,count(*) AS properties, any_value(k.distinct_raw_ids) AS distinct_raw_ids,
                coalesce(sum(m.occurrences),0) AS parcel_occurrences,
                count(*) FILTER (WHERE coalesce(m.nonblank,0)=0) AS missing_parcels,
                count(*) FILTER (WHERE coalesce(array_length(p.parcel_ids),0)=0) AS empty_arrays,
                count(*) FILTER (WHERE m.nonblank>1) AS multiparcel,
                count(*) FILTER (WHERE m.nonblank>m.distinct_within) AS duplicate_within_property,
                count(*) FILTER (WHERE nullif(trim(p.address),'') IS NULL) AS missing_address,
                count(*) FILTER (WHERE nullif(trim(p.municipality),'') IS NULL) AS missing_municipality,
                count(*) FILTER (WHERE nullif(trim(p.zip),'') IS NULL) AS missing_zip
            FROM property_scopes p LEFT JOIN counts m USING(scope,id) LEFT JOIN keys k USING(scope)
            GROUP BY p.scope ORDER BY p.scope""",
        )
    return result


def _county_candidates(connection: DuckDBPyConnection, columns: list[str]) -> None:
    expected = (
        "ALT_ID",
        "PROPERTYHOUSENUM",
        "PROPERTYFRACTION",
        "PROPERTYADDRESS",
        "MUNIDESC",
        "PROPERTYZIP",
        "CLASS",
    )
    projection = ", ".join(
        identifier(name) if name in columns else f"NULL::VARCHAR AS {name}"
        for name in expected
    )
    connection.execute(f"""CREATE TEMP VIEW county AS
        SELECT _source_row AS row_id, PARID AS parcel, {projection},
            CASE WHEN regexp_full_match(PARID, '{CANONICAL}') THEN PARID END AS canonical
        FROM assessment""")
    connection.execute(f"""CREATE TEMP TABLE parcel_candidates AS
        SELECT 'exact' AS strategy, s.raw, c.row_id, true AS eligible
          FROM sheriff_ids s JOIN county c ON s.raw=c.parcel
        UNION ALL
        SELECT 'normalized', s.raw, c.row_id,
          s.form<>'{ParcelForm.SHORT}' OR right(c.canonical,6)='000000'
          FROM sheriff_ids s JOIN county c ON c.canonical=s.lookup_key OR (
            s.form='{ParcelForm.SHORT}' AND left(c.parcel,10)=s.lookup_key)
        UNION ALL
        SELECT 'alternate', s.raw, c.row_id, true
          FROM sheriff_ids s JOIN county c ON s.raw=c.ALT_ID AND nullif(trim(c.ALT_ID),'') IS NOT NULL""")
    connection.execute("""CREATE TEMP TABLE strategy_counts AS
        SELECT strategy,raw,count(*) AS candidate_rows,
            CASE WHEN count(*)=1 AND bool_and(eligible) THEN min(row_id) END AS unique_row
        FROM parcel_candidates GROUP BY strategy,raw""")
    # Exact identifiers win only when their exact source row is unique. Disagreement
    # among eligible normalized and alternate candidates is explicitly unresolved.
    connection.execute("""CREATE TEMP TABLE decisions AS
        SELECT s.raw,
            CASE WHEN coalesce(e.candidate_rows,0)>1 THEN NULL
                 WHEN e.unique_row IS NOT NULL THEN e.unique_row
                 WHEN coalesce(n.candidate_rows,0)>1 OR coalesce(a.candidate_rows,0)>1 THEN NULL
                 WHEN n.unique_row IS NOT NULL AND a.unique_row IS NOT NULL AND n.unique_row<>a.unique_row THEN NULL
                 ELSE coalesce(n.unique_row,a.unique_row) END AS row_id,
            CASE WHEN coalesce(e.candidate_rows,0)>1 THEN 'ambiguous'
                 WHEN e.unique_row IS NOT NULL THEN 'exact'
                 WHEN coalesce(n.candidate_rows,0)>1 OR coalesce(a.candidate_rows,0)>1
                      OR (n.unique_row IS NOT NULL AND a.unique_row IS NOT NULL AND n.unique_row<>a.unique_row) THEN 'ambiguous'
                 WHEN n.unique_row IS NOT NULL THEN 'normalized'
                 WHEN a.unique_row IS NOT NULL THEN 'alternate'
                 WHEN s.lookup_key IS NULL THEN 'unsupported'
                 ELSE 'unmatched' END AS result
        FROM sheriff_ids s
        LEFT JOIN strategy_counts e ON e.raw=s.raw AND e.strategy='exact'
        LEFT JOIN strategy_counts n ON n.raw=s.raw AND n.strategy='normalized'
        LEFT JOIN strategy_counts a ON a.raw=s.raw AND a.strategy='alternate'""")


def _property_results(connection: DuckDBPyConnection) -> None:
    connection.execute("""CREATE TEMP TABLE property_summary AS
        WITH matched AS (
            SELECT o.id, count(*) FILTER (WHERE nullif(trim(o.raw),'') IS NOT NULL) AS supplied,
                count(*) FILTER (WHERE d.row_id IS NOT NULL) AS matched,
                count(*) FILTER (WHERE d.result='ambiguous') AS ambiguous
            FROM occurrences o LEFT JOIN decisions d ON o.raw=d.raw GROUP BY o.id)
        SELECT p.id, p.sale_number, p.address, p.municipality, p.zip, p.parcel_ids, p.published, p.upcoming,
            coalesce(m.supplied,0) AS supplied, coalesce(m.matched,0) AS matched,
            CASE WHEN coalesce(m.supplied,0)=0 THEN 'missing'
                 WHEN m.supplied=m.matched THEN 'fully_matched'
                 WHEN m.matched>0 THEN 'partially_matched'
                 WHEN m.ambiguous>0 THEN 'ambiguous'
                 ELSE 'unmatched' END AS result
        FROM sheriff p LEFT JOIN matched m USING(id)""")
    connection.execute(r"""CREATE TEMP TABLE address_candidates AS
        SELECT DISTINCT p.id,c.row_id FROM property_summary p JOIN county c
          ON regexp_replace(upper(trim(p.address)), '\s+', ' ', 'g') =
             regexp_replace(upper(trim(concat_ws(' ',nullif(trim(c.PROPERTYHOUSENUM),''),
               nullif(trim(c.PROPERTYFRACTION),''), nullif(trim(c.PROPERTYADDRESS),'')))), '\s+', ' ', 'g')
          AND (p.zip=c.PROPERTYZIP OR upper(trim(p.municipality))=upper(trim(c.MUNIDESC)))
        WHERE p.result<>'fully_matched' AND regexp_matches(trim(p.address), '^[1-9][0-9]*\s')""")


def match(
    connection: DuckDBPyConnection, columns: list[str], output: Path
) -> dict[str, object]:
    """Evaluate parcel and nonbinding address candidates while retaining every raw value."""
    _county_candidates(connection, columns)
    _property_results(connection)
    report: dict[str, object] = {}
    report["strategies"] = rows(
        connection,
        """WITH raw_scope AS (
            SELECT scope,raw,count(*) AS occurrences FROM parcel_scopes JOIN sheriff_ids USING(raw) GROUP BY 1,2
        ), steps AS (SELECT unnest(['exact','normalized','alternate']) AS strategy)
        SELECT r.scope, s.strategy, sum(r.occurrences) AS occurrences, count(*) AS identifiers,
            count(c.unique_row) AS unique_matches, count(*) FILTER (WHERE c.candidate_rows>1) AS ambiguous,
            count(*) FILTER (WHERE c.unique_row IS NULL AND coalesce(c.candidate_rows,0)<=1) AS unmatched,
            count(*) FILTER (WHERE i.lookup_key IS NULL) AS unsupported_format,
            count(*) FILTER (WHERE d.result=s.strategy) AS accepted_in_sequence,
            round(100.0*count(c.unique_row)/count(*),4) AS percentage
        FROM raw_scope r JOIN sheriff_ids i USING(raw) JOIN decisions d USING(raw)
        CROSS JOIN steps s LEFT JOIN strategy_counts c ON c.raw=r.raw AND c.strategy=s.strategy
        GROUP BY 1,2 ORDER BY 1,2""",
    )
    report["property_outcomes"] = rows(
        connection,
        """SELECT s.scope,p.result,count(*) AS properties,
            count(*) FILTER (WHERE p.supplied>1) AS multiparcel
        FROM property_scopes s JOIN property_summary p USING(id) GROUP BY 1,2 ORDER BY 1,2""",
    )
    report["identifier_outcomes"] = rows(
        connection,
        """SELECT p.scope,d.result,count(DISTINCT d.raw) AS identifiers
        FROM parcel_scopes p JOIN decisions d USING(raw) GROUP BY 1,2 ORDER BY 1,2""",
    )
    report["address_candidates"] = rows(
        connection,
        """SELECT s.scope,count(*) AS eligible_properties,
        count(*) FILTER (WHERE c.n=1) AS single_candidate,
        count(*) FILTER (WHERE c.n>1) AS multiple_candidates,
        count(*) FILTER (WHERE c.n IS NULL) AS no_candidate
        FROM property_scopes s JOIN property_summary p USING(id)
        LEFT JOIN (SELECT id,count(*) n FROM address_candidates GROUP BY 1) c USING(id)
        WHERE p.result<>'fully_matched' AND nullif(trim(p.address),'') IS NOT NULL
        GROUP BY 1 ORDER BY 1""",
    )
    report["normalization_collisions"] = rows(
        connection,
        """SELECT count(*) AS colliding_sheriff_keys
        FROM strategy_counts WHERE strategy='normalized' AND candidate_rows>1""",
    )[0]
    report["matched_quality"] = rows(
        connection,
        """SELECT count(*) AS distinct_county_rows,
        count(*) FILTER (WHERE nullif(trim(PROPERTYADDRESS),'') IS NULL) AS missing_address,
        count(*) FILTER (WHERE nullif(trim(MUNIDESC),'') IS NULL) AS missing_municipality,
        count(*) FILTER (WHERE nullif(trim(PROPERTYZIP),'') IS NULL) AS missing_zip
        FROM county WHERE row_id IN (SELECT row_id FROM decisions WHERE row_id IS NOT NULL)""",
    )[0]
    conflict = """SELECT DISTINCT p.id, p.sale_number, p.address, p.municipality, p.zip,
        o.raw, c.parcel, c.PROPERTYHOUSENUM, c.PROPERTYADDRESS, c.MUNIDESC, c.PROPERTYZIP,
        p.zip IS NOT NULL AND nullif(c.PROPERTYZIP,'') IS NOT NULL AND left(p.zip,5)<>left(c.PROPERTYZIP,5) AS zip_conflict,
        nullif(trim(p.municipality),'') IS NOT NULL AND nullif(trim(c.MUNIDESC),'') IS NOT NULL
            AND upper(trim(p.municipality))<>upper(trim(c.MUNIDESC)) AS municipality_text_differs,
        nullif(trim(p.address),'') IS NOT NULL AND nullif(trim(c.PROPERTYADDRESS),'') IS NOT NULL
            AND upper(trim(p.address))<>upper(trim(concat_ws(' ',nullif(trim(c.PROPERTYHOUSENUM),''),nullif(trim(c.PROPERTYFRACTION),''),c.PROPERTYADDRESS))) AS address_text_differs
        FROM sheriff p JOIN occurrences o USING(id) JOIN decisions d USING(raw)
        JOIN county c ON d.row_id=c.row_id"""
    connection.execute(f"CREATE TEMP TABLE evidence_conflicts AS {conflict}")
    report["evidence_disagreement"] = rows(
        connection,
        """SELECT count(*) AS property_identifier_pairs,
        count(*) FILTER (WHERE zip_conflict) AS zip_conflicts,
        count(*) FILTER (WHERE municipality_text_differs) AS municipality_text_differences,
        count(*) FILTER (WHERE address_text_differs) AS address_text_differences FROM evidence_conflicts""",
    )[0]
    evidence = """SELECT p.id, p.sale_number, p.address, p.municipality, p.zip, o.raw, s.form, s.lookup_key,
            d.result, c.parcel, c.canonical, c.PROPERTYHOUSENUM, c.PROPERTYADDRESS, c.MUNIDESC,
            c.PROPERTYZIP, c.CLASS FROM occurrences o JOIN sheriff p USING(id)
            JOIN sheriff_ids s USING(raw) JOIN decisions d USING(raw)
            LEFT JOIN county c ON d.row_id=c.row_id"""
    report["examples"] = rows(
        connection,
        f"""SELECT * FROM ({evidence}) q
        QUALIFY row_number() OVER(PARTITION BY result ORDER BY id,raw) <= 8 ORDER BY result,id,raw""",
    )
    exports = {
        "parcel_match_details": evidence,
        "unmatched_parcels": "SELECT * FROM property_summary WHERE result IN ('unmatched','missing','partially_matched')",
        "ambiguous_matches": """SELECT p.id,p.sale_number,p.address,p.municipality,p.zip,
            d.raw,s.form,s.lookup_key,d.result,c.strategy,a.parcel,a.canonical,a.PROPERTYHOUSENUM,
            a.PROPERTYADDRESS,a.MUNIDESC,a.PROPERTYZIP,a.CLASS,c.eligible
            FROM decisions d JOIN sheriff_ids s USING(raw) JOIN occurrences o USING(raw)
            JOIN sheriff p ON p.id=o.id JOIN parcel_candidates c USING(raw)
            JOIN county a ON c.row_id=a.row_id WHERE d.result='ambiguous'""",
        "normalization_collisions": """SELECT s.raw,s.form,s.lookup_key,c.candidate_rows
            FROM strategy_counts c JOIN sheriff_ids s USING(raw) WHERE strategy='normalized' AND candidate_rows>1""",
        "parcel_evidence_conflicts": "SELECT * FROM evidence_conflicts WHERE zip_conflict OR municipality_text_differs OR address_text_differs",
        "address_candidates": """SELECT p.id,p.sale_number,p.address,p.municipality,p.zip,c.parcel,c.PROPERTYADDRESS,c.MUNIDESC,c.PROPERTYZIP,c.CLASS
            FROM address_candidates a JOIN sheriff p USING(id) JOIN county c ON a.row_id=c.row_id""",
    }
    for name, query in exports.items():
        target = str(output / f"{name}.csv").replace("'", "''")
        connection.execute(f"COPY ({query}) TO '{target}' (FORMAT CSV, HEADER)")
    report["limitations"] = [
        "Shorthand candidates require a single county stem and the zero-suffix record. Nonzero variants prevent automatic selection.",
        "Address matches are candidates only. Different source text can reflect abbreviations, municipality naming, or missing ZIP codes.",
        "Coverage is measured against one county export and does not establish match accuracy or parcel continuity.",
    ]
    return report


def export_metadata(destination: Path, *, as_of: date, count: int) -> None:
    """Keep the scope and row count without retaining exported PostgreSQL input."""
    destination.write_text(
        json.dumps(
            {"as_of_allegheny_date": str(as_of), "exported_property_rows": count}
        ),
        encoding="utf-8",
    )
