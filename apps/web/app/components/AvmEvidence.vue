<script setup lang="ts">
import type { BenchmarkMetadata } from "~~/shared/types";
defineProps<{ item: BenchmarkMetadata }>();
</script>
<template>
  <small
    v-if="item.evidence_quality && item.estimate_channel === 'experimental'"
    class="avm"
  >
    Evidence quality: {{ item.evidence_quality }} · Comparable sales:
    {{ item.comp_count }} nearby (up to 20 selected)<br />
    {{ item.price_basis }} · Valued {{ item.valued_at?.slice(0, 10) }}<br />
    Model: {{ item.model_version }}<br />
    Experimental range. Actual sales can fall outside it. This is not an auction
    price forecast.
  </small>
</template>
<style scoped>
.avm {
  display: block;
  color: var(--secondary);
  line-height: 1.5;
  overflow-wrap: anywhere;
  margin-block: 0.45rem;
}
</style>
