<script setup lang="ts">
import type * as GeoJSON from "geojson";
import maplibregl, {
  type Map as GLMap,
  type GeoJSONSource,
  type StyleSpecification,
} from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
import { Crosshair, MapPin, X, LocateFixed, Layers } from "lucide-vue-next";
import type { Marker } from "~~/shared/types";
import { propertyPath, money, readable, reason } from "~~/shared/format";
const props = defineProps<{
  points: Marker[];
  highlight?: number | null;
  truncated?: boolean;
  detail?: boolean;
  failed?: boolean;
}>();
const emit = defineEmits<{ select: [number]; area: [string] }>();
const config = useRuntimeConfig().public;
const container = ref<HTMLElement>();
const notice = ref("");
const moved = ref(false);
const picked = ref<Marker>();
const route = useRoute();
const cameras = useState<
  Record<string, { center: [number, number]; zoom: number }>
>("map-cameras", () => ({}));
let map: GLMap | undefined;
let timer: ReturnType<typeof setTimeout> | undefined;
let observer: ResizeObserver | undefined;
const initial = () =>
  props.detail && props.points[0]
    ? {
        center: [props.points[0].longitude, props.points[0].latitude] as [
          number,
          number,
        ],
        zoom: 13,
      }
    : { center: [-79.999, 40.444] as [number, number], zoom: 9.45 };
const local: StyleSpecification = {
  version: 8,
  sources: {
    districts: {
      type: "geojson",
      generateId: true,
      data: "/maps/municipalities.geojson",
      attribution: "Allegheny County GIS",
    },
    water: { type: "geojson", data: "/maps/rivers.geojson" },
    roads: {
      type: "geojson",
      data: "/maps/roads.geojson",
      attribution: "U.S. Census Bureau, TIGERweb",
    },
  },
  layers: [
    {
      id: "paper",
      type: "background",
      paint: { "background-color": "#edece3" },
    },
    {
      id: "districts",
      type: "fill",
      source: "districts",
      paint: {
        "fill-color": [
          "match",
          ["%", ["id"], 5],
          0,
          "#e1e9dc",
          1,
          "#edeee2",
          2,
          "#e7ebdc",
          3,
          "#e1e8de",
          "#ebebdf",
        ],
      },
    },
    {
      id: "bounds",
      type: "line",
      source: "districts",
      paint: {
        "line-color": "#bcc8b7",
        "line-width": 1,
        "line-dasharray": [3, 2],
      },
    },
    {
      id: "rivers",
      type: "fill",
      source: "water",
      paint: { "fill-color": "#a4cddc" },
    },
    {
      id: "routes-edge",
      type: "line",
      source: "roads",
      paint: {
        "line-color": "#c6c4b6",
        "line-width": ["interpolate", ["linear"], ["zoom"], 8, 1.5, 13, 5],
      },
    },
    {
      id: "routes",
      type: "line",
      source: "roads",
      paint: {
        "line-color": "#fffdf7",
        "line-width": ["interpolate", ["linear"], ["zoom"], 8, 1, 13, 3.5],
      },
    },
    {
      id: "names",
      type: "symbol",
      source: "districts",
      layout: {
        "text-field": ["get", "NAME"],
        "text-size": 10,
        "text-font": ["sans-serif"],
        "text-max-width": 8,
        "text-padding": 12,
      },
      paint: {
        "text-color": "#56645c",
        "text-halo-color": "#f2f2e8",
        "text-halo-width": 1.6,
      },
    },
  ],
};
function data(): GeoJSON.FeatureCollection<GeoJSON.Point> {
  return {
    type: "FeatureCollection",
    features: props.points.map((p) => ({
      type: "Feature",
      id: p.listing_id,
      geometry: { type: "Point", coordinates: [p.longitude, p.latitude] },
      properties: {
        id: p.listing_id,
        value:
          p.estimate != null
            ? (p.estimate_channel === "experimental"
                ? "Exp. " + p.price_basis + " · "
                : "") + money(p.estimate)
            : "",
      },
    })),
  };
}
function reset() {
  map?.flyTo({ ...initial(), duration: 300 });
  picked.value = undefined;
}
function area() {
  const b = map?.getBounds();
  if (b)
    emit(
      "area",
      [b.getWest(), b.getSouth(), b.getEast(), b.getNorth()]
        .map((n) => n.toFixed(5))
        .join(","),
    );
  moved.value = false;
}
function setHighlight(id: number | null | undefined) {
  if (map?.getLayer("highlight"))
    map.setFilter("highlight", ["==", ["get", "id"], id ?? -1]);
}
onMounted(() => {
  if (!container.value) return;
  try {
    const m = new maplibregl.Map({
      container: container.value,
      style: config.mapStyle || local,
      ...(cameras.value[route.fullPath] || initial()),
      minZoom: 7,
      maxZoom: 17,
      attributionControl: { compact: true },
      dragRotate: false,
      pitchWithRotate: false,
    });
    map = m;
    m.addControl(
      new maplibregl.NavigationControl({ showCompass: false }),
      "top-right",
    );
    m.addControl(
      new maplibregl.ScaleControl({ unit: "imperial" }),
      "bottom-right",
    );
    m.on("error", () => {
      notice.value =
        "Some map layers could not load. Property records are available in the list.";
    });
    m.on("load", () => {
      m.addSource("parcels", {
        type: "geojson",
        data: data(),
        cluster: true,
        clusterMaxZoom: 14,
        clusterRadius: 38,
      });
      m.addLayer({
        id: "groups",
        type: "circle",
        source: "parcels",
        filter: ["has", "point_count"],
        paint: {
          "circle-radius": ["step", ["get", "point_count"], 14, 8, 19, 35, 24],
          "circle-color": "#244a80",
          "circle-stroke-color": "#fff",
          "circle-stroke-width": 2,
        },
      });
      m.addLayer({
        id: "counts",
        type: "symbol",
        source: "parcels",
        filter: ["has", "point_count"],
        layout: {
          "text-field": ["to-string", ["get", "point_count_abbreviated"]],
          "text-font": ["sans-serif"],
          "text-size": 12,
        },
        paint: { "text-color": "white" },
      });
      m.addLayer({
        id: "dots",
        type: "circle",
        source: "parcels",
        filter: ["!", ["has", "point_count"]],
        paint: {
          "circle-radius": 7,
          "circle-color": "#2863b0",
          "circle-stroke-color": "white",
          "circle-stroke-width": 2,
        },
      });
      m.addLayer({
        id: "values",
        type: "symbol",
        source: "parcels",
        minzoom: 12,
        layout: {
          "text-field": ["get", "value"],
          "text-font": ["sans-serif"],
          "text-size": 12,
          "text-offset": [0, 1.5],
        },
        paint: {
          "text-color": "#162f55",
          "text-halo-color": "white",
          "text-halo-width": 2,
        },
      });
      m.addLayer({
        id: "highlight",
        type: "circle",
        source: "parcels",
        filter: ["==", ["get", "id"], -1],
        paint: {
          "circle-radius": 11,
          "circle-color": "#fff",
          "circle-opacity": 0.25,
          "circle-stroke-width": 3,
          "circle-stroke-color": "#102b50",
        },
      });
      setHighlight(props.highlight);
      m.on("click", "groups", async (event) => {
        const f = event.features?.[0];
        if (!f || f.geometry.type !== "Point") return;
        const zoom = await (
          m.getSource("parcels") as GeoJSONSource
        ).getClusterExpansionZoom(Number(f.properties.cluster_id));
        m.easeTo({
          center: [f.geometry.coordinates[0]!, f.geometry.coordinates[1]!],
          zoom,
        });
      });
      m.on("click", "dots", (event) => {
        const id = Number(event.features?.[0]?.properties.id);
        const p = props.points.find((p) => p.listing_id === id);
        if (!p) return;
        picked.value = p;
        emit("select", id);
        m.easeTo({
          center: [p.longitude, p.latitude],
          zoom: Math.max(12, m.getZoom()),
        });
      });
      for (const layer of ["dots", "groups"]) {
        m.on("mouseenter", layer, () => {
          m.getCanvas().style.cursor = "pointer";
        });
        m.on("mouseleave", layer, () => {
          m.getCanvas().style.cursor = "";
        });
      }
    });
    m.on("moveend", () => {
      clearTimeout(timer);
      timer = setTimeout(() => {
        const center = m.getCenter();
        cameras.value = {
          [route.fullPath]: {
            center: [center.lng, center.lat],
            zoom: m.getZoom(),
          },
          ...Object.fromEntries(
            Object.entries(cameras.value)
              .filter(([k]) => k !== route.fullPath)
              .slice(0, 15),
          ),
        };
        moved.value = true;
      }, 260);
    });
    observer = new ResizeObserver(() => m.resize());
    observer.observe(container.value);
  } catch {
    notice.value =
      "Interactive map unavailable. Browse the property list for all records.";
  }
});
watch(
  () => props.points,
  () => {
    picked.value = undefined;
    (map?.getSource("parcels") as GeoJSONSource | undefined)?.setData(data());
  },
);
watch(() => props.highlight, setHighlight);
onBeforeUnmount(() => {
  clearTimeout(timer);
  observer?.disconnect();
  map?.remove();
});
</script>
<template>
  <div class="county-map">
    <div
      ref="container"
      class="map-canvas"
      aria-label="Map of verified parcel locations"
    />
    <div class="map-title">
      <Layers :size="16" /> {{ detail ? "Parcel location" : "Parcel map" }}
    </div>
    <button v-if="moved && !detail" class="search-area" @click="area">
      <Crosshair :size="15" />Search this area
    </button>
    <button class="map-reset" aria-label="Reset map position" @click="reset">
      <LocateFixed :size="18" />
    </button>
    <div class="map-key"><i /> Verified parcel centroid</div>
    <div
      v-if="notice || failed || !points.length || truncated"
      class="map-notice"
    >
      {{
        notice ||
        (failed
          ? "Map points could not load."
          : truncated
            ? "Showing 500 points. Search a smaller area."
            : "No verified coordinates for this selection.")
      }}
    </div>
    <aside v-if="picked" class="map-preview">
      <button
        class="icon"
        aria-label="Close property preview"
        @click="picked = undefined"
      >
        <X :size="16" /></button
      ><small><MapPin :size="13" /> Parcel centroid</small
      ><NuxtLink :to="propertyPath(picked)"
        >{{ readable(picked.address) || "View property" }} →</NuxtLink
      >
      <p v-if="picked.estimate != null">
        {{
          picked.estimate_channel === "experimental"
            ? "Experimental · " + picked.price_basis
            : "Validated"
        }}
        · {{ money(picked.estimate) }}
      </p>
      <small v-if="picked.lower_bound != null"
        >Range {{ money(picked.lower_bound) }} –
        {{ money(picked.upper_bound) }}</small
      >
      <small v-if="picked.estimate_reason || picked.range_reason">{{
        reason(picked.estimate_reason || picked.range_reason)
      }}</small>
      <ResearchMenu :listing-id="picked.listing_id" />
    </aside>
  </div>
</template>
