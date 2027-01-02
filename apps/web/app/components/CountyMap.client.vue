<script setup lang="ts">
import { readMapPaint, repaintLayers } from "~/mapPaint";
import type * as GeoJSON from "geojson";
import maplibregl, {
  type Map as GLMap,
  type GeoJSONSource,
  type StyleSpecification,
} from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
import {
  ChevronDown,
  Crosshair,
  MapPin,
  X,
  LocateFixed,
  Layers,
} from "lucide-vue-next";
import type { Marker, RollingMarket } from "~~/shared/types";
import {
  propertyFacts,
  propertyPath,
  money,
  readable,
  reason,
} from "~~/shared/format";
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
const layersOpen = ref(true);
const layerPanelId = useId();
const notice = ref("");
const marketMetric = ref<
  | "activity_score"
  | "residential_turnover"
  | "standard"
  | "median_price"
  | "median_ppsf"
  | "transactions"
  | "change_1y"
  | "change_3y"
  | "change_5y"
>("standard");
const marketEnd = ref("");
const periods = ref<string[]>([]);
const annualMetric = computed(
  () =>
    marketMetric.value === "activity_score" ||
    marketMetric.value === "residential_turnover",
);
const annualCache = new Map<string, RollingMarket[]>();
const annualById = ref(new Map<string, RollingMarket>());
const marketLevel = ref("municipality");
const mapReady = ref(false);
const overlayMessage = ref("");
const areaInfo = ref("");
const selectedArea = ref<{ code: string; name: string; row?: MarketRow }>();
type MarketRow = {
  area_id: string;
  sale_quarter: string;
  transactions: number;
  change_1y: string | null;
  change_3y: string | null;
  change_5y: string | null;
  median_price: string;
  median_ppsf: string | null;
};
const cachedLayers = new Map<string, GeoJSON.FeatureCollection>();
const cachedMetrics = new Map<string, MarketRow[]>();
const legend = computed(() =>
  marketMetric.value === "activity_score"
    ? [3, 5, 7, 9]
    : marketMetric.value === "residential_turnover"
      ? [1, 2, 3, 5]
      : marketMetric.value.startsWith("change_")
        ? [-10, 0, 10, 25]
        : marketMetric.value === "transactions"
          ? [5, 15, 30, 60]
          : marketMetric.value === "median_ppsf"
            ? [50, 100, 175, 250]
            : [75000, 150000, 250000, 400000],
);
const { saved, contains } = useFavorites();
const scheme = useScheme();
const paint = shallowRef(readMapPaint());
const palette = computed(() => paint.value.palette);
function repaint() {
  paint.value = readMapPaint();
  if (!map || !mapReady.value) return;
  if (!config.mapStyle) repaintLayers(map, paint.value.base);
  repaintLayers(map, paint.value.overlays);
}
watch(scheme, repaint);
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
      paint: paint.value.base.paper,
    },
    {
      id: "districts",
      type: "fill",
      source: "districts",
      paint: paint.value.base.districts,
    },
    {
      id: "bounds",
      type: "line",
      source: "districts",
      paint: {
        ...paint.value.base.bounds,
        "line-width": 1,
        "line-dasharray": [3, 2],
      },
    },
    {
      id: "rivers",
      type: "fill",
      source: "water",
      paint: paint.value.base.rivers,
    },
    {
      id: "routes-edge",
      type: "line",
      source: "roads",
      paint: {
        ...paint.value.base["routes-edge"],
        "line-width": ["interpolate", ["linear"], ["zoom"], 8, 1.5, 13, 5],
      },
    },
    {
      id: "routes",
      type: "line",
      source: "roads",
      paint: {
        ...paint.value.base.routes,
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
        ...paint.value.base.names,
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
        saved: contains(p),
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
      mapReady.value = true;
      const describe = (event: maplibregl.MapMouseEvent) => {
        if (!m.getLayer("market-fill")) return;
        const p = m.queryRenderedFeatures(event.point, {
          layers: ["market-fill"],
        })[0]?.properties;
        areaInfo.value = p ? p.name + " · " + p.value : "";
      };
      m.on("mousemove", describe);
      m.on("click", (event) => {
        describe(event);
        if (
          !m.getLayer("market-fill") ||
          m.queryRenderedFeatures(event.point, { layers: ["groups", "dots"] })
            .length
        )
          return;
        const p = m.queryRenderedFeatures(event.point, {
          layers: ["market-fill"],
        })[0]?.properties;
        selectedArea.value = p
          ? {
              code: String(p.code),
              name: String(p.name),
              row: cachedMetrics
                .get(marketLevel.value)
                ?.find((r) => r.area_id === String(p.code)),
            }
          : undefined;
      });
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
          ...paint.value.overlays.groups,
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
        paint: paint.value.overlays.counts,
      });
      m.addLayer({
        id: "dots",
        type: "circle",
        source: "parcels",
        filter: ["!", ["has", "point_count"]],
        paint: {
          "circle-radius": [
            "case",
            ["boolean", ["feature-state", "hover"], false],
            10,
            ["get", "saved"],
            8,
            7,
          ],
          ...paint.value.overlays.dots,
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
          ...paint.value.overlays.values,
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
          ...paint.value.overlays.highlight,
          "circle-opacity": 0.25,
          "circle-stroke-width": 3,
        },
      });
      // The user may have switched while the GeoJSON was loading.
      repaint();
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
        let hovered: number | string | undefined;
        const clearHover = () => {
          if (hovered != null)
            m.removeFeatureState({ source: "parcels", id: hovered }, "hover");
          hovered = undefined;
        };
        m.on("mousemove", layer, (event) => {
          const id = event.features?.[0]?.id;
          if (hovered === id) return;
          clearHover();
          hovered = id;
          if (id != null)
            m.setFeatureState({ source: "parcels", id }, { hover: true });
        });
        m.on("mouseenter", layer, () => {
          m.getCanvas().style.cursor = "pointer";
        });
        m.on("mouseleave", layer, () => {
          clearHover();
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
watch(saved, () => {
  (map?.getSource("parcels") as GeoJSONSource | undefined)?.setData(data());
});
watch(() => props.highlight, setHighlight);
watch(
  [mapReady, marketMetric, marketLevel, marketEnd],
  async (_, __, cleanup) => {
    const m = map;
    if (!m || !mapReady.value) return;
    let active = true;
    cleanup(() => {
      active = false;
    });
    for (const id of ["market-outline", "market-fill"])
      if (m.getLayer(id)) m.removeLayer(id);
    if (m.getSource("market")) m.removeSource("market");
    areaInfo.value = "";
    selectedArea.value = undefined;
    overlayMessage.value = "";
    const metric = marketMetric.value,
      level = marketLevel.value;
    if (metric === "standard") return;
    overlayMessage.value = "Loading market data…";
    try {
      const end = annualMetric.value ? marketEnd.value : "";
      const cacheKey = level + "-" + end;
      const [geo, stats, annual, availablePeriods] = await Promise.all([
        cachedLayers.get(level) ??
          $fetch<GeoJSON.FeatureCollection>("/market/" + level + ".geojson"),
        cachedMetrics.get(level) ??
          $fetch<MarketRow[]>("/api/v1/market-overlay/" + level),
        annualCache.get(cacheKey) ??
          $fetch<RollingMarket[]>("/api/v1/rolling-market/" + level, {
            query: end ? { end } : {},
          }),
        periods.value.length
          ? periods.value
          : $fetch<string[]>("/api/v1/rolling-periods"),
      ]);
      cachedLayers.set(level, geo);
      cachedMetrics.set(level, stats);
      if (!active) return;
      annualCache.set(cacheKey, annual);
      periods.value = availablePeriods;
      annualById.value = new Map(annual.map((a) => [a.rolling_area_id, a]));
      const byId = new Map(stats.map((row) => [row.area_id, row]));
      const features = geo.features.map((f) => {
        const row = byId.get(String(f.properties?.code));
        const value =
          metric === "activity_score" || metric === "residential_turnover"
            ? annualById.value.get(String(f.properties?.code))?.[metric]
            : row?.[metric];
        const index =
          value == null
            ? 0
            : 1 + legend.value.filter((limit) => Number(value) >= limit).length;
        return {
          ...f,
          properties: {
            ...f.properties,
            value:
              value == null
                ? "Insufficient data"
                : Number(value).toLocaleString("en-US", {
                    maximumFractionDigits: 2,
                  }),
            bin: index,
          },
        };
      });
      m.addSource("market", {
        type: "geojson",
        data: { type: "FeatureCollection", features },
      });
      m.addLayer(
        {
          id: "market-fill",
          type: "fill",
          source: "market",
          paint: {
            ...paint.value.overlays["market-fill"],
            "fill-opacity": 0.68,
          },
        },
        config.mapStyle ? "groups" : "names",
      );
      m.addLayer(
        {
          id: "market-outline",
          type: "line",
          source: "market",
          paint: {
            ...paint.value.overlays["market-outline"],
            "line-width": 0.8,
          },
        },
        config.mapStyle ? "groups" : "names",
      );
      overlayMessage.value =
        (annualMetric.value
          ? annual[0]?.reporting_end +
            (annual.some((a) => a.inventory_status === "Estimated")
              ? " · Estimated using later inventory"
              : "")
          : stats[0]?.sale_quarter) ?? "Insufficient data";
    } catch {
      if (active) overlayMessage.value = "Market data could not load.";
    }
  },
);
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
    <div v-if="detail" class="map-title">
      <Layers :size="16" /> Parcel location
    </div>
    <button
      v-else
      type="button"
      class="layer-toggle"
      aria-label="Layers"
      :title="layersOpen ? 'Hide layer controls' : 'Show layer controls'"
      :aria-controls="layerPanelId"
      :aria-expanded="layersOpen"
      @click="layersOpen = !layersOpen"
    >
      <Layers :size="16" />
      <span>Layers</span>
      <ChevronDown :size="14" />
    </button>
    <div
      v-if="!detail"
      v-show="layersOpen"
      :id="layerPanelId"
      class="market-controls"
      :class="{ standard: marketMetric === 'standard' }"
    >
      <label
        >Map layer
        <select v-model="marketMetric">
          <option value="standard">Standard property map</option>
          <option value="activity_score">Market Activity Score</option>
          <option value="residential_turnover">
            Annual residential turnover (%)
          </option>
          <option value="median_price">Median sale price ($)</option>
          <option value="median_ppsf">Median price per square foot ($)</option>
          <option value="transactions">Residential sales volume</option>
          <option v-for="n in [1, 3, 5]" :key="n" :value="'change_' + n + 'y'">
            {{ n }}-year price change (same quarter, %)
          </option>
        </select></label
      >
      <template v-if="marketMetric !== 'standard'">
        <label v-if="annualMetric"
          >Annual period<select v-model="marketEnd">
            <option value="">Latest complete period</option>
            <option v-for="p in periods.slice(1)" :key="p" :value="p">
              {{ p }}
            </option>
          </select></label
        >
        <select v-model="marketLevel" aria-label="Market geography">
          <option value="municipality">Municipalities</option>
          <option value="neighborhood">Pittsburgh neighborhoods</option>
          <option value="tract">Census tracts</option>
          <option value="zcta">ZIP Code Tabulation Areas</option>
        </select>
        <small>{{ overlayMessage }} · {{ areaInfo }}</small>
        <div v-if="selectedArea" class="market-area-summary">
          <strong>{{ selectedArea.name }}</strong> · {{ marketLevel }}
          <template v-if="annualById.get(selectedArea.code)">
            <p>
              Score
              {{
                annualById.get(selectedArea.code)?.activity_score ??
                "Insufficient Data"
              }}
              · Confidence
              {{ annualById.get(selectedArea.code)?.data_confidence }}
            </p>
            <p>
              {{ annualById.get(selectedArea.code)?.rolling_transactions }}
              sales · Median
              {{
                money(annualById.get(selectedArea.code)?.rolling_median_price)
              }}
              · Advertised listings at refresh
              {{
                annualById.get(selectedArea.code)?.active_listings ??
                "Unavailable"
              }}
            </p>
            <p>
              {{ annualById.get(selectedArea.code)?.inventory_status }} ·
              Inventory
              {{
                annualById.get(selectedArea.code)?.inventory_observed ??
                "unavailable"
              }}
              · {{ annualById.get(selectedArea.code)?.score_version }}
            </p>
            <p>
              Annual turnover
              {{
                annualById.get(selectedArea.code)?.residential_turnover == null
                  ? "Insufficient Data"
                  : Number(
                      annualById.get(selectedArea.code)?.residential_turnover,
                    ).toFixed(2) + "%"
              }}
            </p>
            <p>
              12 months ending
              {{ annualById.get(selectedArea.code)?.reporting_end }} · Updated
              {{ annualById.get(selectedArea.code)?.refreshed_at.slice(0, 10) }}
            </p>
          </template>
          <NuxtLink
            :to="{
              path: route.path,
              query: {
                ...route.query,
                areaLevel: marketLevel,
                areaCode: selectedArea.code,
                page: undefined,
              },
            }"
            >View properties in this area</NuxtLink
          >
          <button @click="selectedArea = undefined">Close</button>
        </div>
        <small
          ><span v-for="(color, i) in palette" :key="color" class="market-bin"
            ><i :style="{ background: color }" />{{
              i === 0 ? "N/A" : i === 1 ? "<" + legend[0] : legend[i - 2] + "+"
            }}</span
          ></small
        >
        <small
          >Boundaries from U.S. Census Bureau and
          <a href="https://data.wprdc.org/dataset/neighborhoods2"
            >City of Pittsburgh (CC BY)</a
          >, simplified.</small
        >
      </template>
    </div>
    <button v-if="moved && !detail" class="search-area" @click="area">
      <Crosshair :size="15" />Search this area
    </button>
    <button class="map-reset" aria-label="Reset map position" @click="reset">
      <LocateFixed :size="18" />
    </button>
    <div class="map-key">
      <i /> Verified parcel centroid
      <template v-if="points.some(contains)"
        ><i class="saved-dot" /> Saved</template
      >
    </div>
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
      <p>
        <AuctionBadge :status="picked.status" />
        <template v-if="propertyFacts(picked)">
          · {{ propertyFacts(picked) }}</template
        >
      </p>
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
      <AvmEvidence :item="picked" />
      <ResearchMenu :listing-id="picked.listing_id" />
    </aside>
  </div>
</template>
<style scoped>
.layer-toggle,
.market-controls {
  position: absolute;
  left: 10px;
  z-index: 2;
  background: var(--map-control);
  color: var(--ink);
  border: 1px solid var(--line);
  border-radius: 0.4rem;
  box-shadow: var(--shadow);
}
.layer-toggle {
  top: 11px;
  display: flex;
  align-items: center;
  gap: 6px;
  height: 36px;
  padding: 0 10px;
  font-size: 13px;
  font-weight: 600;
}
.layer-toggle:hover {
  background: var(--hover);
}
.layer-toggle[aria-expanded="true"] svg:last-child {
  transform: rotate(180deg);
}
.county-map:has(.layer-toggle) {
  container-type: inline-size;
}
@container (max-width: 400px) {
  .layer-toggle span {
    display: none;
  }
}
.market-controls {
  top: 54px;
  width: clamp(14rem, 44%, 21rem);
  min-width: min(12rem, 75%);
  max-width: min(28rem, 75%);
  min-height: 6rem;
  max-height: min(55%, calc(100% - 9rem));
  resize: both;
  overflow: auto;
  overscroll-behavior: contain;
  overflow-wrap: anywhere;
  padding: 0.55rem 0.7rem 0.9rem;
  display: grid;
  align-content: start;
  gap: 0.35rem;
  grid-template-columns: minmax(0, 1fr);
}
.market-controls.standard {
  /* Ignore a previous manual height when the legend is hidden. */
  height: auto !important;
  min-height: 0;
  resize: horizontal;
}
.market-controls label {
  font-size: 13px;
  font-weight: 600;
}
.map-key .saved-dot {
  background: var(--map-saved);
}
.market-controls select {
  display: block;
  border: 1px solid var(--control-border);
  background: var(--input);
  color: var(--ink);
  border-radius: 4px;
  padding: 4px;
  font-size: 12px;
  font-weight: 400;
  text-overflow: ellipsis;
  appearance: auto;
  width: 100%;
  max-width: 100%;
}
.market-bin {
  display: inline-flex;
  align-items: center;
  margin-right: 0.3rem;
  gap: 0.15rem;
}
.market-bin i {
  width: 0.7rem;
  height: 0.7rem;
  box-shadow: 0 0 0 1px var(--control-border);
}
</style>
