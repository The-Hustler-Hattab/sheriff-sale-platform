<script setup lang="ts">
import type { Deed } from "~~/shared/types";
import { money, prettyDate } from "~~/shared/format";
const props = defineProps<{ deeds: Deed[] }>();
const series = computed(() =>
  props.deeds
    .filter((d) => d.eligibility === "ELIGIBLE" && d.price && d.sale_date)
    .toReversed(),
);
const points = computed(() => {
  const data = series.value.map((d) => ({
    time: Date.parse(d.sale_date!),
    value: Number(d.price),
  }));
  const times = data.map((p) => p.time),
    values = data.map((p) => p.value);
  return data.map((p) => [
    10 +
      (300 * (p.time - Math.min(...times))) /
        (Math.max(...times) - Math.min(...times) || 1),
    90 - (80 * p.value) / (Math.max(...values) || 1),
  ]);
});
</script>
<template>
  <figure v-if="points.length >= 2" class="chart">
    <figcaption>
      Eligible recorded prices · {{ prettyDate(series[0]?.sale_date) }} –
      {{ prettyDate(series.at(-1)?.sale_date) }}
    </figcaption>
    <svg
      viewBox="0 0 320 100"
      role="img"
      aria-label="Historical nominal eligible deed prices, detailed in the table"
    >
      <polyline
        :points="points.map((p) => p.join(',')).join(' ')"
        fill="none"
        stroke="var(--chart-line)"
        stroke-width="2"
      />
      <circle
        v-for="(p, i) in points"
        :key="i"
        :cx="p[0]"
        :cy="p[1]"
        r="3"
        fill="var(--chart-point)"
      >
        <title>
          {{ prettyDate(series[i]?.sale_date) }} ·
          {{ money(series[i]?.price ?? null) }}
        </title>
      </circle>
    </svg>
  </figure>
</template>
