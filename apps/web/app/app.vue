<script setup lang="ts">
import { Bookmark, LibraryBig, BookOpen } from "lucide-vue-next";
const config = useRuntimeConfig().public;
const { saved } = useFavorites();
</script>
<template>
  <a class="skip" href="#content">Skip to content</a>
  <header class="mast">
    <NuxtLink to="/" class="brand"
      ><img src="/favicon.svg" alt="" width="36" height="36" />{{
        config.siteName
      }}</NuxtLink
    >
    <nav aria-label="Primary">
      <NuxtLink to="/sheriff-sales" class="browse-link"
        >Property search</NuxtLink
      ><NuxtLink
        to="/guides"
        class="guides-link"
        :class="{ 'router-link-active': $route.path.startsWith('/guides/') }"
        ><BookOpen :size="16" /> Research Guides</NuxtLink
      ><NuxtLink to="/archive" aria-label="Auction archive"
        ><LibraryBig :size="16" /> <span>Auction archive</span></NuxtLink
      ><NuxtLink to="/saved"
        ><Bookmark :size="16" /> Saved
        <small v-if="saved.length">{{ saved.length }}</small></NuxtLink
      >
      <ThemeSwitcher />
    </nav>
  </header>
  <main id="content"><NuxtPage /></main>
  <footer>
    <div>
      <strong>{{ config.siteName }}</strong>
      <p>
        Independent property research. Verify auction details with the Allegheny
        County Sheriff’s Office.
      </p>
    </div>
    <nav aria-label="Information">
      <NuxtLink
        v-for="p in [
          'about',
          'data-sources',
          'valuation-methodology',
          'how-sheriff-sales-work',
          'privacy',
          'disclaimer',
        ]"
        :key="p"
        :to="'/' + p"
        >{{ p.replaceAll("-", " ") }}</NuxtLink
      >
    </nav>
  </footer>
</template>
