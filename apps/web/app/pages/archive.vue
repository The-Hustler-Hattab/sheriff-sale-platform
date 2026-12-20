<script setup lang="ts">
import type { Auction, Place } from "~~/shared/types";
import { archivePath, prettyDate, readable, slug } from "~~/shared/format";
const api = useRequestFetch();
const { data, error } = await useAsyncData("archive-directory", async () => {
  const [dates, places, zips] = await Promise.all([
    api<Auction[]>("/api/v1/auctions"),
    api<Place[]>("/api/v1/municipalities"),
    api<Place[]>("/api/v1/municipalities", { query: { kind: "zip_code" } }),
  ]);
  return { dates, places, zips };
});
if (error.value)
  throw createError({
    statusCode: 503,
    statusMessage: "Archive temporarily unavailable",
  });
const today = useState("auction-local-date", () =>
  new Intl.DateTimeFormat("en-CA", {
    timeZone: "America/New_York",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(new Date()),
);
const upcoming = computed(
  () =>
    data.value?.dates
      .filter((d) => d.advertised && d.auction_date >= today.value)
      .toReversed() || [],
);
const years = [
  ...new Set(data.value?.dates.map((a) => a.auction_date.slice(0, 4))),
];
usePageMeta(
  "Auction archive",
  "Browse published auction dates, municipalities and ZIP codes across Allegheny County.",
  "/archive",
  !years.length,
);
</script>
<template>
  <div class="shell">
    <nav class="crumb">
      <NuxtLink to="/sheriff-sales">Property search</NuxtLink> / Archive
    </nav>
    <h1>Auction archive</h1>
    <p>
      Explore advertisements and results by the date printed on the county
      report.
    </p>
    <section v-if="upcoming.length" class="report-section">
      <h2>Upcoming advertised dates</h2>
      <ul>
        <li v-for="d in upcoming" :key="d.auction_date">
          <NuxtLink
            :to="{ path: '/sheriff-sales', query: { date: d.auction_date } }"
            >{{ prettyDate(d.auction_date) }}</NuxtLink
          >
          � {{ d.count }} property records
        </li>
      </ul>
      <p>Individual cases may have subsequent status changes.</p>
    </section>
    <div class="archive-grid">
      <section v-for="y in years" :key="y" class="report-section">
        <h2>
          <NuxtLink :to="'/sheriff-sales/' + y">{{ y }} →</NuxtLink>
        </h2>
        <ul>
          <li
            v-for="a in data?.dates.filter((d) => d.auction_date.startsWith(y))"
            :key="a.auction_date"
          >
            <NuxtLink :to="archivePath(a.auction_date)">{{
              prettyDate(a.auction_date)
            }}</NuxtLink>
            · {{ a.advertised ? "Advertisement" : "Results" }} ·
            {{ a.count }} records
          </li>
        </ul>
      </section>
    </div>
    <details
      v-for="kind in ['places', 'zips'] as const"
      :key="kind"
      class="report-section"
    >
      <summary>
        {{ kind === "zips" ? "ZIP code" : "Municipality" }} archives
      </summary>
      <div class="directory">
        <NuxtLink
          v-for="p in data?.[kind].filter((x) => x.count >= 3)"
          :key="p.name"
          :to="(kind === 'zips' ? '/zip/' : '/municipality/') + slug(p.name)"
          >{{ readable(p.name) }} ({{ p.count }})</NuxtLink
        >
      </div>
    </details>
  </div>
</template>
