<script setup lang="ts">
const config = useRuntimeConfig().public;
</script>
<template>
  <aside
    v-if="config.adsEnabled && $slots.default"
    aria-label="Advertisement"
    class="ad-slot"
  >
    <slot />
  </aside>
</template>
