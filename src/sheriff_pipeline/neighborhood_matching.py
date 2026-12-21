"""Stream parcel points through authoritative boundary indexes."""

import csv
import json
from collections import Counter
from itertools import batched
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from shapely import points

from sheriff_pipeline.assessments.csv_layout import file_hash
from sheriff_pipeline.neighborhood_boundaries import Boundaries


def match_parcels(raw: Path, centroids: Path, output: Path) -> None:
    """Write one match status per input point and level, with a source manifest."""
    paths = {
        level: raw / f"market-{level}-2020.geojson"
        for level in ("county", "municipality", "tract", "zcta")
    }
    paths["neighborhood"] = raw / "pgh-market-neighborhoods.geojson"
    layers = {
        level: Boundaries.load(
            path,
            "hood_no" if level == "neighborhood" else "GEOID",
            "hood" if level == "neighborhood" else "NAME",
        )
        for level, path in paths.items()
    }
    counts: Counter[str] = Counter()
    output.parent.mkdir(parents=True, exist_ok=True)
    with (
        TemporaryDirectory(dir=output.parent) as temp,
        centroids.open(newline="", encoding="utf-8-sig") as source,
    ):
        target = Path(temp) / "matches.csv"
        with target.open("w", newline="", encoding="utf-8") as stream:
            writer = csv.writer(stream)
            writer.writerow(["parcel_id", *layers])
            for batch in batched(csv.DictReader(source), 4096):
                coordinates: list[tuple[float, float]] = []
                for row in batch:
                    try:
                        x, y = float(row["LONG"]), float(row["LAT"])
                        if not (-180 <= x <= 180 and -90 <= y <= 90):
                            raise ValueError
                        coordinates.append((x, y))
                    except ValueError:
                        coordinates.append((float("nan"), float("nan")))
                point_array = points(np.array(coordinates))
                matches: dict[str, list[str]] = {}
                for level, layer in layers.items():
                    values = ["unmatched"] * len(batch)
                    indices, polygons = layer.tree.query(
                        point_array, predicate="intersects"
                    )
                    for idx, polygon in zip(indices, polygons, strict=True):
                        i = int(idx)
                        values[i] = (
                            layer.areas[int(polygon)].identifier
                            if values[i] == "unmatched"
                            else "ambiguous"
                        )
                    for i, value in enumerate(values):
                        if not np.isfinite(coordinates[i][0]):
                            values[i] = "missing_coordinate"
                        elif level != "county" and matches["county"][i] == "unmatched":
                            values[i] = "outside_county"
                        counts[
                            level
                            + "."
                            + ("matched" if values[i].isdigit() else values[i])
                        ] += 1
                    matches[level] = values
                writer.writerows(
                    [row["PIN"], *(matches[level][i] for level in layers)]
                    for i, row in enumerate(batch)
                )
        target.replace(output)
    manifest = {
        "centroids": file_hash(centroids),
        "boundaries": {level: file_hash(path) for level, path in paths.items()},
        "output": file_hash(output),
        "point_counts": dict(counts),
    }
    output.with_suffix(".json").write_text(
        json.dumps(manifest, indent=2), encoding="utf-8"
    )
