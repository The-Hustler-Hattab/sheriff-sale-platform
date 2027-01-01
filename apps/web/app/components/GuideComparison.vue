<script setup lang="ts">
import { money } from "~~/shared/format";
const props = defineProps<{ title: string; rows: [string, number][] }>();
const max = computed(() => Math.max(1, ...props.rows.map((row) => row[1])));
</script>
<template>
  <figure class="bid-graph">
    <figcaption>{{ title }}</figcaption>
    <div v-for="[label, value] in rows" :key="label">
      <div>
        {{ label }} <strong>{{ money(value) }}</strong>
      </div>
      <span aria-hidden="true"
        ><i :style="{ width: (100 * value) / max + '%' }"
      /></span>
    </div>
  </figure>
</template>
