<script setup lang="ts">
import type { NuxtError } from "#app";
defineProps<{ error: NuxtError }>();
useHead({
  title: "Allegheny Sheriff Sales",
  meta: [{ name: "robots", content: "noindex" }],
});
</script>
<template>
  <header class="mast error-header">
    <a class="brand" href="/"
      ><img src="/favicon.svg" alt="" width="36" height="36" />Allegheny Sheriff
      Sales</a
    >
    <ThemeSwitcher />
  </header>
  <main class="shell">
    <h1>
      {{ error.statusCode === 404 ? "Page not found" : "Page unavailable" }}
    </h1>
    <p v-if="error.statusCode === 404">
      Check the address or look up a property by address, municipality or parcel
      ID.
    </p>
    <p v-else>Please try again later.</p>
    <a href="/sheriff-sales">Return to property search</a>
  </main>
</template>
<style scoped>
.error-header {
  flex-direction: row;
  padding-block: 8px;
}
.shell p {
  margin-bottom: 1rem;
}
</style>
