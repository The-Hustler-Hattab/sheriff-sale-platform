<script setup lang="ts">
import {
  Search as SearchIcon,
  SlidersHorizontal,
  CalendarDays,
  ChevronLeft,
  ChevronRight,
  MapPin,
  List,
  Map as MapIcon,
  X,
  RotateCcw,
  Compass,
  ArrowUpRight,
} from "lucide-vue-next";
import type { Page, Auction, MapPage, Card } from "~~/shared/types";
import { prettyDate, archivePath, readable } from "~~/shared/format";
const props = withDefaults(
  defineProps<{
    base?: Record<string, string>;
    heading?: string;
    archive?: boolean;
  }>(),
  { base: () => ({}), heading: "Explore sheriff sales", archive: false },
);
const route = useRoute();
const router = useRouter();
const state = computed(() =>
  Object.fromEntries(
    Object.entries(route.query).filter(
      (entry): entry is [string, string] =>
        typeof entry[1] === "string" && entry[1] !== "",
    ),
  ),
);
const query = computed(() => ({ ...state.value, ...props.base }));
const api = useRequestFetch();
const { data: calendar } = await useAsyncData(
  "auction-calendar",
  (_app, { signal }) => api<Auction[]>("/api/v1/auctions", { signal }),
);
const { data: options } = await useAsyncData(
  "public-facets",
  (_app, { signal }) =>
    api<Record<string, string[]>>("/api/v1/filters", { signal }),
);
const { data, error, status, refresh } = await useAsyncData(
  () => "records:" + JSON.stringify(query.value),
  (_app, { signal }) =>
    api<Page>("/api/v1/listings", { query: query.value, signal, retry: 0 }),
  { dedupe: "cancel" },
);
const { data: points, error: mapError } = useAsyncData(
  () => "points:" + JSON.stringify(query.value),
  (_app, { signal }) =>
    api<MapPage>("/api/v1/map/properties", {
      query: query.value,
      signal,
      retry: 0,
    }),
  { server: false, dedupe: "cancel" },
);
const latest = computed(
  () => calendar.value?.find((a) => a.advertised)?.auction_date,
);
const months = computed(() =>
  Array.from(new Set(calendar.value?.map((a) => a.auction_date.slice(0, 7)))),
);
const selectedMonth = computed(
  () =>
    query.value.month ??
    (query.value.year || query.value.date
      ? "all"
      : (latest.value?.slice(0, 7) ?? "")),
);
const matchingDate = computed(() =>
  calendar.value?.find(
    (a) => a.auction_date.slice(0, 7) === selectedMonth.value,
  ),
);
const period = computed(() =>
  selectedMonth.value === "all"
    ? "All auction dates"
    : selectedMonth.value
      ? prettyDate(selectedMonth.value + "-01", true)
      : "Latest advertisement",
);
const canonical = computed(
  () =>
    (route.path === "/" ? "/sheriff-sales" : route.path) +
    (props.archive && state.value.page ? "?page=" + state.value.page : ""),
);
usePageMeta(
  () => props.heading,
  () =>
    data.value
      ? data.value.total +
        " published property records. Browse auction dates, county assessments and verified parcel locations."
      : "Search published Allegheny County sheriff sale records.",
  canonical,
  () =>
    !!error.value ||
    !data.value?.total ||
    (props.archive && data.value.total < 3) ||
    Object.keys(state.value).some((k) => !props.archive || k !== "page"),
);
if (import.meta.server && error.value)
  setResponseStatus(error.value.statusCode || 503);
if (props.archive && !error.value && !data.value?.items.length)
  throw createError({
    statusCode: 404,
    statusMessage: "No published records for this archive",
  });
const search = ref(state.value.q || "");
let timer: ReturnType<typeof setTimeout> | undefined;
watch(
  () => state.value.q,
  (v) => {
    clearTimeout(timer);
    search.value = v || "";
  },
);
let pendingQuery: Record<string, string> | undefined;
async function update(changes: Record<string, string>, replace = false) {
  const next = {
    ...(pendingQuery ?? router.currentRoute.value.query),
    ...changes,
  };
  if (!Object.hasOwn(changes, "page")) delete next.page;
  const cleaned = Object.fromEntries(
    Object.entries(next).filter(
      (entry): entry is [string, string] =>
        typeof entry[1] === "string" && entry[1] !== "",
    ),
  );
  pendingQuery = cleaned;
  try {
    await router[replace ? "replace" : "push"]({
      path: route.path,
      query: cleaned,
    });
  } finally {
    if (pendingQuery === cleaned) pendingQuery = undefined;
  }
}
function submitSearch() {
  clearTimeout(timer);
  void update({ q: search.value });
}
function textInput() {
  clearTimeout(timer);
  timer = setTimeout(() => update({ q: search.value }, true), 300);
}
onBeforeUnmount(() => clearTimeout(timer));
const more = ref(false),
  mobileMap = ref(false),
  highlight = ref<number | null>(null),
  selected = ref<Card>();
const list = ref<HTMLElement>();
const scrolls = useState<Record<string, number>>("list-scroll", () => ({}));
onBeforeRouteLeave(() => {
  clearTimeout(timer);
  scrolls.value = {
    [route.fullPath]: list.value?.scrollTop || 0,
    ...Object.fromEntries(
      Object.entries(scrolls.value)
        .filter(([k]) => k !== route.fullPath)
        .slice(0, 15),
    ),
  };
});
const interactive = ref(false);
onMounted(() => {
  interactive.value = true;
  if (list.value) list.value.scrollTop = scrolls.value[route.fullPath] || 0;
});
watch(query, () => {
  selected.value = undefined;
  highlight.value = null;
  if (list.value) list.value.scrollTop = 0;
});
async function selectMap(id: number) {
  highlight.value = id;
  const card = data.value?.items.find((i) => i.listing_id === id);
  if (!card) {
    const p = await api<Card>("/api/v1/listings/" + id);
    if (highlight.value !== id) return;
    selected.value = p;
  }
  await nextTick();
  const el = document.getElementById("record-" + id);
  if (el && list.value)
    list.value.scrollTop +=
      el.getBoundingClientRect().top - list.value.getBoundingClientRect().top;
}
function selectMonth(month: string) {
  if (props.archive)
    return navigateTo({
      path: "/sheriff-sales",
      query: {
        ...query.value,
        year: undefined,
        date: undefined,
        page: undefined,
        month,
      },
    });
  return update({ month, year: "", date: "" });
}
function value(event: Event) {
  return (event.target as HTMLSelectElement).value;
}
function apply(changes: Record<string, string>) {
  more.value = false;
  void update(
    Object.fromEntries(
      Object.entries(changes).map(([key, value]) => [key, String(value ?? "")]),
    ),
  );
}
const labels: Record<string, string> = {
  q: "Search",
  bbox: "Map area",
  bedsMin: "Minimum beds",
  bathsMin: "Minimum baths",
  assessedMin: "Minimum assessment",
  month: "Month",
  sort: "Sort",
};
const checked = ref<number[]>([]);
function selectOne(id: number) {
  checked.value = checked.value.includes(id)
    ? checked.value.filter((i) => i !== id)
    : [...checked.value, id];
}
watch(
  () =>
    JSON.stringify(
      Object.entries(query.value).filter(([k]) => k !== "page" && k !== "sort"),
    ),
  () => {
    checked.value = [];
  },
);
const chips = computed(() =>
  Object.entries(state.value).filter(
    ([key]) => key !== "page" && key !== "sort",
  ),
);
const pages = computed(() =>
  data.value ? Math.ceil(data.value.total / data.value.limit) : 0,
);
</script>
<template>
  <div class="discovery">
    <div class="search-head">
      <div>
        <div class="location-line">
          <MapPin :size="14" /> Allegheny County, Pennsylvania
        </div>
        <h1>{{ heading }}</h1>
      </div>
      <div class="search-box">
        <SearchIcon :size="19" /><input
          v-model="search"
          type="search"
          aria-label="Search address, municipality, ZIP or parcel"
          placeholder="Address, municipality, ZIP or parcel ID"
          @input="textInput"
          @keydown.enter="submitSearch"
        />
      </div>
    </div>
    <div class="toolbar">
      <label class="filter period"
        ><CalendarDays :size="16" /><select
          aria-label="Auction month"
          :disabled="!interactive"
          :value="selectedMonth"
          @change="selectMonth(value($event))"
        >
          <option v-if="!selectedMonth" value="">Latest advertisement</option>
          <option value="all">All auction dates</option>
          <option v-for="m in months" :key="m" :value="m">
            {{ prettyDate(m + "-01", true) }}
          </option>
        </select></label
      >
      <label class="filter"
        ><select
          aria-label="Minimum bedrooms"
          :value="state.bedsMin || ''"
          @change="update({ bedsMin: value($event) })"
        >
          <option value="">Beds</option>
          <option v-for="n in 6" :key="n" :value="n">{{ n }}+ beds</option>
        </select></label
      >
      <label class="filter"
        ><select
          aria-label="Minimum bathrooms"
          :value="state.bathsMin || ''"
          @change="update({ bathsMin: value($event) })"
        >
          <option value="">Baths</option>
          <option v-for="n in [1, 1.5, 2, 2.5, 3, 4]" :key="n" :value="n">
            {{ n }}+ baths
          </option>
        </select></label
      >
      <button class="filter" @click="more = true">
        <SlidersHorizontal :size="16" />More filters</button
      ><button
        v-if="chips.length"
        class="text-btn"
        @click="router.push({ path: route.path, query: {} })"
      >
        Clear all
      </button>
      <div class="toolbar-end">
        <NuxtLink to="/how-sheriff-sales-work"
          >Sale guide <ArrowUpRight :size="14"
        /></NuxtLink>
      </div>
    </div>
    <div v-if="chips.length" class="chips">
      <button v-for="[k, v] in chips" :key="k" @click="update({ [k]: '' })">
        {{ labels[k] || readable(k) }} {{ k === "bbox" ? "" : v }}
        <X :size="13" />
      </button>
    </div>
    <div class="workspace" :class="{ 'show-map': mobileMap }">
      <section class="map-pane" aria-label="Geographic property search">
        <ClientOnly
          ><LazyCountyMap
            :points="points?.items || []"
            :failed="!!mapError"
            :truncated="points?.truncated"
            :highlight="highlight"
            @select="selectMap"
            @area="update({ bbox: $event })"
          /><template #fallback
            ><div class="map-loading">Loading county map…</div></template
          ></ClientOnly
        >
      </section>
      <section class="results">
        <div class="result-head">
          <div>
            <p class="overline">
              {{
                matchingDate?.advertised
                  ? "Advertisement cycle"
                  : matchingDate
                    ? "Published results"
                    : "Auction records"
              }}
            </p>
            <h2>{{ period }}</h2>
          </div>
          <NuxtLink
            v-if="matchingDate"
            :to="archivePath(matchingDate.auction_date)"
            aria-label="Open auction archive"
            ><CalendarDays :size="21"
          /></NuxtLink>
        </div>
        <div class="result-meta">
          <DownloadResults
            :search="query"
            :period="period"
            :total="data?.total || 0"
            :page-count="data?.items.length || 0"
            :selected="checked"
          />
          <span aria-live="polite"
            ><strong>{{ data?.total?.toLocaleString("en-US") ?? "—" }}</strong>
            property records</span
          ><label
            >Sort
            <select
              aria-label="Sort results"
              :value="state.sort || 'recent'"
              @change="update({ sort: value($event) })"
            >
              <option value="recent">Most recent</option>
              <option value="address">Address</option>
              <option value="assessment">Assessed value</option>
              <option value="area">Living area</option>
              <option value="estimate">Displayed estimate</option>
            </select></label
          >
        </div>
        <div ref="list" class="result-list" :aria-busy="status === 'pending'">
          <div v-if="error" class="empty">
            <RotateCcw />
            <h3>
              {{
                error.statusCode === 422
                  ? "Check your filters"
                  : "Records temporarily unavailable"
              }}
            </h3>
            <p>
              {{
                error.statusCode === 422
                  ? "Clear the filters to start a new search."
                  : "The publication service could not be reached."
              }}
            </p>
            <button
              @click="
                error.statusCode === 422 ? router.push(route.path) : refresh()
              "
            >
              Try again
            </button>
          </div>
          <div v-else-if="!data?.items.length" class="empty">
            <Compass />
            <h3>No matching properties</h3>
            <p>Try another auction month or widen your filters.</p>
            <NuxtLink to="/sheriff-sales">Latest advertisements →</NuxtLink>
          </div>
          <template v-else
            ><PropertyCard
              v-if="
                selected &&
                !data.items.some((c) => c.listing_id === selected?.listing_id)
              "
              :item="selected"
              active />
            <div class="selection-tools">
              <button
                @click="
                  checked = [
                    ...new Set([
                      ...checked,
                      ...data.items.map((p) => p.listing_id),
                    ]),
                  ]
                "
              >
                Select current page</button
              ><span>{{ checked.length }} selected</span
              ><button v-if="checked.length" @click="checked = []">
                Clear selection
              </button>
            </div>
            <div
              v-for="p in data.items"
              :key="p.listing_id"
              class="selectable-card"
            >
              <label
                ><input
                  type="checkbox"
                  :checked="checked.includes(p.listing_id)"
                  @change="selectOne(p.listing_id)"
                  :aria-label="'Select ' + (p.address || p.listing_id)"
                />
                Select</label
              ><PropertyCard
                :item="p"
                :active="highlight === p.listing_id"
                @mouseenter="highlight = p.listing_id"
                @mouseleave="highlight = null"
                @focusin="highlight = p.listing_id"
              />
            </div>
            <nav
              v-if="pages > 1"
              class="pagination"
              aria-label="Search result pages"
            >
              <NuxtLink
                v-if="data.page > 1"
                :to="{ query: { ...state, page: String(data.page - 1) } }"
                ><ChevronLeft />Previous</NuxtLink
              ><span>Page {{ data.page }} of {{ pages }}</span
              ><NuxtLink
                v-if="data.page < pages"
                :to="{ query: { ...state, page: String(data.page + 1) } }"
                >Next<ChevronRight
              /></NuxtLink></nav
          ></template>
        </div>
      </section>
    </div>
    <button class="mobile-toggle" @click="mobileMap = !mobileMap">
      <component :is="mobileMap ? List : MapIcon" :size="16" />{{
        mobileMap ? "Show list" : "Show map"
      }}
    </button>
    <FilterPanel
      v-if="more"
      :current="state"
      :options="options || {}"
      @apply="apply"
      @close="more = false"
    />
  </div>
</template>
