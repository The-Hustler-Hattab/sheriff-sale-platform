"""Retrospective area statistics from the reviewed countywide v2 sale projection."""

import argparse
import hmac
import json
from pathlib import Path

import duckdb
from pydantic import BaseModel

from sheriff_pipeline.assessments.csv_layout import file_hash


class MatchManifest(BaseModel):
    """Link a spatial assignment archive to its source point vintage."""

    output: str
    centroids: str


class Evidence(BaseModel):
    """Relevant hashes from the countywide residential data manifest."""

    version: str
    inputs: dict[str, str]
    outputs: dict[str, str]


def calculate(
    events: Path,
    centroids: Path,
    key_file: Path,
    output: Path,
    matches: Path | None = None,
    validation_year: int | None = None,
    inventory_manifest: Path | None = None,
) -> None:
    """Group canonical residential sales by geographic identifiers supplied with parcel points."""
    manifest = Evidence.model_validate_json(
        (events.parent / "summary.json").read_bytes()
    )
    if (
        manifest.version != "countywide-residential-v1"
        or file_hash(events) != manifest.outputs.get("countywide-events.csv")
        or file_hash(key_file) != manifest.inputs.get("pseudonym_key")
    ):
        raise ValueError("Frozen event or parcel identity evidence mismatch")
    key = key_file.read_bytes()

    def parcel_key(pin: str) -> str:
        return hmac.digest(key, ("parcel:" + pin).encode(), "sha256").hex()[:24]

    with duckdb.connect() as db:
        db.execute("SET threads=1")
        db.execute("SET memory_limit='512MB'")
        db.create_function("parcel_key", parcel_key, ["VARCHAR"], "VARCHAR")
        db.execute(
            """CREATE TABLE points AS SELECT parcel_key(PIN) parcel_key,
            min('42003'||MUNI_FIPS) municipality, min(MUNI_LABEL) municipality_name,
            min(GEOID) tract,min(NEIGHBORHOOD_NUMBER) neighborhood,
            min(CITY_NEIGHBORHOOD) neighborhood_name
            FROM read_csv(?,all_varchar=true) WHERE PIN IS NOT NULL GROUP BY PIN
            HAVING count(distinct (LAT,LONG,MUNI_FIPS,GEOID,NEIGHBORHOOD_NUMBER))=1
            AND bool_and(coalesce(FIPS_STATE='42' AND FIPS_COUNTY='003' AND
            try_cast(LAT AS DOUBLE) BETWEEN 40.1 AND 40.8 AND
            try_cast(LONG AS DOUBLE) BETWEEN -80.5 AND -79.5,false))""",
            [str(centroids)],
        )
        if matches is not None:
            manifest_data = MatchManifest.model_validate_json(
                matches.with_suffix(".json").read_bytes()
            )
            if manifest_data.output != file_hash(
                matches
            ) or manifest_data.centroids != file_hash(centroids):
                raise ValueError("Spatial assignment archive mismatch")
            db.execute(
                """CREATE TABLE spatial AS SELECT parcel_key(parcel_id) parcel_key,
                min(municipality) muni, min(neighborhood) hood, min(tract) tract_id, min(zcta) zcta
                FROM read_csv(?, all_varchar=true) WHERE county='42003' GROUP BY parcel_id
                HAVING count(distinct (municipality,neighborhood,tract,zcta))=1""",
                [str(matches)],
            )
            db.execute("""CREATE TABLE resolved AS SELECT p.parcel_key,s.muni municipality,
                CASE WHEN s.muni=p.municipality THEN p.municipality_name ELSE s.muni END municipality_name,
                s.tract_id tract,CASE WHEN regexp_full_match(s.hood,'[0-9]+') THEN s.hood END neighborhood,
                CASE WHEN s.hood=p.neighborhood THEN p.neighborhood_name ELSE s.hood END neighborhood_name,
                CASE WHEN regexp_full_match(s.zcta,'[0-9]{5}') THEN s.zcta END zcta
                FROM points p JOIN spatial s USING(parcel_key) WHERE regexp_full_match(s.muni,'[0-9]{10}')
                AND regexp_full_match(s.tract_id,'[0-9]{11}')""")
        else:
            db.execute(
                "CREATE TABLE resolved AS SELECT *,NULL::VARCHAR zcta FROM points"
            )
        db.execute(
            """CREATE TABLE sales AS SELECT e.*,p.municipality AS muni_id,
            municipality_name, tract, neighborhood, neighborhood_name, zcta,
            try_cast(nominal AS DECIMAL(20,2)) price,
            CASE WHEN quality_reason='ready' THEN try_cast(finished_living_area AS INTEGER) END sqft
            FROM read_csv(?,all_varchar=true) e LEFT JOIN resolved p USING(parcel_key)
            WHERE quality_reason IN ('ready','missing_area','nonpositive_area')""",
            [str(events)],
        )
        db.execute("""CREATE TABLE statistics AS WITH areas AS (
            SELECT s.*,a.* FROM sales s, LATERAL (VALUES
            ('county','42003','Allegheny County'),('municipality',muni_id,municipality_name),
            ('zcta',zcta,zcta),('tract',tract,tract),('neighborhood',neighborhood,neighborhood_name)
            ) a(geography,area_id,area_name) WHERE area_id IS NOT NULL)
            SELECT geography,area_id,min(area_name) area_name,sale_year,sale_quarter,
            count(*) transactions,count(distinct parcel_key) properties_sold,
            median(price) median_price,avg(price) average_price,
            quantile_cont(price,.25) lower_quartile,quantile_cont(price,.75) upper_quartile,
            count(sqft) area_sample,median(sqft) median_area,median(price/nullif(sqft,0)) median_ppsf
            FROM areas GROUP BY geography,area_id,sale_year,sale_quarter""")
        output.parent.mkdir(parents=True, exist_ok=True)
        from tempfile import TemporaryDirectory

        with TemporaryDirectory(dir=output.parent) as directory:
            stage = Path(directory) / "statistics.csv"
            db.execute(
                "COPY (SELECT * FROM statistics ORDER BY geography,area_id,sale_quarter) TO ? (HEADER,FORMAT CSV)",
                [str(stage)],
            )
            stage.replace(output)
        print(
            json.dumps(
                dict(
                    zip(
                        [
                            "residential_sales",
                            "distinct_parcels",
                            "with_municipality",
                            "with_tract",
                            "with_neighborhood",
                            "positive_area",
                        ],
                        db.execute(
                            "SELECT count(*),count(distinct parcel_key),count(muni_id),count(tract),count(neighborhood),count(sqft) FROM sales"
                        ).fetchall()[0],
                        strict=True,
                    )
                )
            )
        )
        if validation_year is not None:
            from sheriff_pipeline.neighborhood_validation import validate

            if matches is None or inventory_manifest is None:
                raise ValueError(
                    "Validation needs spatial matches and a full inventory manifest"
                )
            validate(
                db,
                validation_year,
                inventory_manifest,
                matches,
                output.with_name(f"scores-{validation_year}.csv"),
            )
        print(f"Centroid SHA-256 {file_hash(centroids)}")


def main(argv: list[str]) -> int:
    """Replay local geographic statistics without altering research inputs."""
    parser = argparse.ArgumentParser(prog="sheriff-pipeline neighborhood")
    sub = parser.add_subparsers(dest="action", required=True)
    calculate_parser = sub.add_parser(
        "statistics", help="Calculate retrospective quarterly area statistics"
    )
    for name in ("events", "centroids", "key", "output"):
        calculate_parser.add_argument("--" + name, type=Path, required=True)
    calculate_parser.add_argument(
        "--apply",
        action="store_true",
        help="Store the recalculated statistics in configured PostgreSQL",
    )
    calculate_parser.add_argument("--matches", type=Path)
    calculate_parser.add_argument("--validate-year", type=int)
    calculate_parser.add_argument("--inventory-manifest", type=Path)
    match = sub.add_parser(
        "match", help="Match county parcel points against archived boundary layers"
    )
    match.add_argument("--raw", type=Path, required=True)
    match.add_argument("--centroids", type=Path, required=True)
    match.add_argument("--output", type=Path, required=True)
    render = sub.add_parser("render", help="Build simplified GeoJSON for MapLibre")
    render.add_argument("--raw", type=Path, required=True)
    render.add_argument("--output", type=Path, required=True)
    publish = sub.add_parser(
        "publish-matches",
        help="Refresh listing-to-area matches with PUBLIC_PUBLISHER_URL",
    )
    publish.add_argument("--matches", type=Path, required=True)
    sub.add_parser("discover", help="List reviewed boundary releases")
    fetch = sub.add_parser("download", help="Archive hash-verified geographic releases")
    fetch.add_argument("--raw", type=Path, required=True)
    refresh = sub.add_parser(
        "refresh",
        help="Validate archived inputs, update spatial assignments and rolling inventory, and atomically publish",
    )
    refresh.add_argument("--root", type=Path)
    refresh.add_argument("--inputs", type=Path)
    refresh.add_argument("--apply", action="store_true")
    refresh.add_argument(
        "--archive-assessment",
        action="store_true",
        help="Archive the current official county assessment before calculation",
    )
    args = parser.parse_args(argv)
    if args.action == "refresh":
        from sheriff_pipeline.neighborhood_matching import match_parcels
        from sheriff_pipeline.neighborhood_sources import download, releases
        from sheriff_pipeline.neighborhood_store import store as store_quarterly
        from sheriff_pipeline.postgres import create_database_engine
        from sheriff_pipeline.rolling_market import Inputs, build
        from sheriff_pipeline.rolling_publication import commit_release
        from sheriff_pipeline.settings import load_settings

        settings = load_settings()
        root = (args.root or settings.data_dir).resolve()
        config = (
            Inputs.model_validate_json(args.inputs.read_bytes())
            if args.inputs
            else Inputs()
        )
        if args.archive_assessment:
            from sheriff_pipeline.assessments.source import discover, http_client
            from sheriff_pipeline.assessments.source import download as archive_resource

            with http_client(120) as client:
                catalog = discover(client)
                archive_resource(client, root, catalog, catalog.resource(), retries=2)
        download(root / "raw")
        matches = root / config.matches
        provenance = (
            json.loads(matches.with_suffix(".json").read_bytes())
            if matches.with_suffix(".json").exists()
            else {}
        )
        if (
            not matches.exists()
            or provenance.get("centroids") != file_hash(root / config.centroids)
            or provenance.get("output") != file_hash(matches)
            or set(provenance.get("boundaries", {}).values())
            != {r.sha256 for r in releases()}
        ):
            match_parcels(root / "raw", root / config.centroids, matches)
        release_path = build(root, config, root / "reports/neighborhood/rolling")
        quarter_file = release_path / "quarterly.csv"
        calculate(
            root / config.events,
            root / config.centroids,
            root / config.key,
            quarter_file,
            matches,
        )
        if args.apply:
            engine = create_database_engine(
                settings.database_url(), settings.database_schema()
            )
            try:
                with engine.begin() as db:
                    identity = commit_release(db, release_path, matches)
                    store_quarterly(
                        db, root / config.events, root / config.centroids, quarter_file
                    )
                print(f"Published rolling release {identity}")
            finally:
                engine.dispose()
        print(release_path)
        return 0
    if args.action in {"discover", "download"}:
        from sheriff_pipeline.neighborhood_sources import download, releases

        if args.action == "download":
            download(args.raw)
        else:
            print(json.dumps([r.model_dump(mode="json") for r in releases()], indent=2))
        return 0
    if args.action == "publish-matches":
        import os

        from sqlalchemy import create_engine

        from sheriff_pipeline.neighborhood_publication import publish as publish_areas

        engine = create_engine(os.environ["PUBLIC_PUBLISHER_URL"])
        try:
            with engine.begin() as connection:
                total = publish_areas(connection, args.matches)
            print(f"Published {total} parcel matches")
        finally:
            engine.dispose()
        return 0
    if args.action == "match":
        from sheriff_pipeline.neighborhood_matching import match_parcels

        match_parcels(args.raw, args.centroids, args.output)
        return 0
    if args.action == "render":
        from sheriff_pipeline.neighborhood_boundaries import render_layers

        render_layers(args.raw, args.output)
        return 0
    calculate(
        args.events,
        args.centroids,
        args.key,
        args.output,
        args.matches,
        args.validate_year,
        args.inventory_manifest,
    )
    if args.apply:
        from sheriff_pipeline.neighborhood_store import store
        from sheriff_pipeline.postgres import create_database_engine
        from sheriff_pipeline.settings import load_settings

        settings = load_settings()
        engine = create_database_engine(
            settings.database_url(), settings.database_schema()
        )
        try:
            with engine.begin() as db:
                run = store(db, args.events, args.centroids, args.output)
            print(f"Committed statistics run {run}")
        finally:
            engine.dispose()
    return 0
