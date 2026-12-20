<script setup lang="ts">
import { Bookmark } from "lucide-vue-next";
const { saved } = useFavorites();
usePageMeta(
  "Saved properties",
  "Property records saved in this browser.",
  "/saved",
  true,
);
</script>
<template>
  <div class="shell">
    <p class="location-line"><Bookmark :size="14" /> Your research</p>
    <h1>Saved properties</h1>
    <p>
      Saved on this device. Open a record for the latest published information.
    </p>
    <div class="saved-grid">
      <PropertyCard v-for="p in saved" :key="p.listing_id" :item="p" />
    </div>
    <div v-if="!saved.length" class="empty">
      <Bookmark />
      <h2>No saved properties yet</h2>
      <p>Use the bookmark on a property card to save it here.</p>
      <NuxtLink to="/sheriff-sales">Browse properties →</NuxtLink>
    </div>
  </div>
</template>
