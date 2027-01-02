import type { ExpressionSpecification, Map as GLMap } from "maplibre-gl";

// WebGL paint cannot resolve var(). Sample the same tokens as the DOM
// legend once per change. Market features keep bin numbers, not RGB values.
export function readMapPaint() {
  const style = getComputedStyle(document.documentElement);
  const token = (name: string) =>
    style.getPropertyValue("--map-" + name).trim();
  const districts = token("districts").split(/\s+/);
  const palette = token("market").split(/\s+/);
  const hover: ExpressionSpecification = [
    "boolean",
    ["feature-state", "hover"],
    false,
  ];
  const ring = token("ring");
  const base = {
    paper: { "background-color": token("land") },
    districts: {
      "fill-color": [
        "to-color",
        ["at", ["%", ["id"], 5], ["literal", districts]],
      ],
    },
    bounds: { "line-color": token("boundary") },
    rivers: { "fill-color": token("water") },
    "routes-edge": { "line-color": token("road-edge") },
    routes: { "line-color": token("road") },
    names: { "text-color": token("label"), "text-halo-color": token("halo") },
  } satisfies Paint;
  const overlays = {
    groups: {
      "circle-color": ["case", hover, token("highlight"), token("cluster")],
      "circle-stroke-color": ring,
    },
    counts: { "text-color": ring },
    dots: {
      "circle-color": [
        "case",
        hover,
        token("highlight"),
        ["get", "saved"],
        token("saved"),
        token("point"),
      ],
      "circle-stroke-color": ring,
    },
    values: { "text-color": token("value"), "text-halo-color": ring },
    highlight: {
      "circle-color": ring,
      "circle-stroke-color": token("highlight"),
    },
    "market-fill": {
      "fill-color": ["to-color", ["at", ["get", "bin"], ["literal", palette]]],
    },
    "market-outline": { "line-color": token("outline") },
  } satisfies Paint;
  return { base, overlays, palette };
}

type Paint = Record<string, Record<string, string | ExpressionSpecification>>;

export function repaintLayers(map: GLMap, layers: Paint) {
  for (const [id, paint] of Object.entries(layers)) {
    if (!map.getLayer(id)) continue;
    for (const [key, value] of Object.entries(paint))
      map.setPaintProperty(id, key, value);
  }
}
