"""Read authoritative GeoJSON polygons and index them for coordinate matching."""

import json
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel
from shapely import STRtree, make_valid
from shapely.geometry import MultiPolygon, Point, Polygon, mapping, shape
from shapely.geometry.base import BaseGeometry


class Feature(BaseModel):
    """GeoJSON feature with provider-specific identifiers."""

    geometry: dict[str, object]
    properties: dict[str, object]


class Collection(BaseModel):
    """Validate the feature list before indexing the layer."""

    features: list[Feature]


@dataclass(frozen=True)
class Area:
    """Full analytical boundary in WGS84 and the provider's stable identifier."""

    identifier: str
    name: str
    polygon: BaseGeometry


class Boundaries:
    """Index one level and vintage. Shared edges return multiple candidates."""

    def __init__(self, areas: list[Area]) -> None:
        self.areas: tuple[Area, ...] = tuple(areas)
        self.tree: STRtree = STRtree([area.polygon for area in areas])

    def matches(self, longitude: float, latitude: float) -> list[str]:
        """Return all covering polygons in deterministic identifier order."""
        if not (-180 <= longitude <= 180 and -90 <= latitude <= 90):
            raise ValueError("Invalid WGS84 coordinate")
        return sorted(
            self.areas[int(i)].identifier
            for i in self.tree.query(Point(longitude, latitude), predicate="intersects")
        )

    @classmethod
    def load(cls, path: Path, id_field: str, name_field: str) -> "Boundaries":
        """Reject missing or duplicated identifiers and unusable polygons."""
        areas: list[Area] = []
        identifiers: set[str] = set()
        for feature in Collection.model_validate_json(path.read_bytes()).features:
            code = feature.properties[id_field]
            name = feature.properties[name_field]
            polygon = shape(feature.geometry)
            if not polygon.is_valid:
                polygon = make_valid(polygon)
            if (
                not isinstance(code, (int, str))
                or not isinstance(name, str)
                or not name.strip()
                or str(code) in identifiers
            ):
                raise ValueError(
                    f"Missing or duplicated geographic identifier in {path.name}"
                )
            if polygon.is_empty or not isinstance(polygon, (Polygon, MultiPolygon)):
                raise ValueError(f"Invalid polygon for {code}")
            identifiers.add(str(code))
            areas.append(Area(str(code), name, polygon))
        if not areas:
            raise ValueError("Boundary release is empty")
        return cls(areas)


def render_layers(raw: Path, output: Path) -> None:
    """Clip display layers to the county and simplify copies for MapLibre."""
    county = (
        Boundaries.load(raw / "market-county-2020.geojson", "GEOID", "NAME")
        .areas[0]
        .polygon
    )
    output.mkdir(parents=True, exist_ok=True)
    for level in ("municipality", "tract", "zcta", "neighborhood"):
        city = level == "neighborhood"
        path = raw / (
            "pgh-market-neighborhoods.geojson"
            if city
            else f"market-{level}-2020.geojson"
        )
        bounds = Boundaries.load(
            path, "hood_no" if city else "GEOID", "hood" if city else "NAME"
        )
        features: list[dict[str, object]] = []
        for area in bounds.areas:
            polygon = (
                area.polygon.intersection(county) if level == "zcta" else area.polygon
            )
            if polygon.area < 0.00000001:
                continue
            features.append(
                {
                    "type": "Feature",
                    "id": area.identifier,
                    "properties": {"code": area.identifier, "name": area.name},
                    "geometry": mapping(
                        polygon.simplify(0.00018, preserve_topology=True)
                    ),
                }
            )
        (output / f"{level}.geojson").write_text(
            json.dumps(
                {"type": "FeatureCollection", "features": features},
                separators=(",", ":"),
            ),
            encoding="utf-8",
        )
