<script setup lang="ts">
import { guides } from "~~/shared/guides";
definePageMeta({ key: (r) => r.path });
const route = useRoute(),
  key = String(route.params.guide);
const guide = Object.hasOwn(guides, key) ? guides[key] : undefined;
if (!guide)
  throw createError({ statusCode: 404, statusMessage: "Page not found" });
usePageMeta(guide.title, guide.summary, route.path);
</script>
<template>
  <article class="shell guide">
    <nav class="crumb">
      <NuxtLink to="/sheriff-sales">Property search</NuxtLink> /
      {{ guide.title }}
    </nav>
    <h1>{{ guide.title }}</h1>
    <p class="intro">{{ guide.summary }}</p>
    <section v-for="[heading, body] in guide.sections" :key="heading">
      <h2>{{ heading }}</h2>
      <p>{{ body }}</p>
    </section>
    <a v-if="guide.source" class="source-link" :href="guide.source"
      >{{ guide.sourceLabel }} ↗</a
    >
  </article>
</template>
