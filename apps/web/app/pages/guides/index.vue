<script setup lang="ts">
import { ArrowRight, Search, ChevronRight } from "lucide-vue-next";
import type { GuideMeta } from "~~/shared/research";
import { paths } from "~~/shared/research";
import { prettyDate } from "~~/shared/format";
import "~/assets/research.css";

const { data } = await useFetch<GuideMeta[]>("/api/guides");
if (!data.value?.length)
  throw createError({ statusCode: 503, statusMessage: "Guides unavailable" });
const library = data.value;
const lead = library.find((a) => a.featured) ?? library[0]!;
usePageMeta(
  "Research Guides for Allegheny County Sheriff Sales",
  "Learn how to research Pittsburgh foreclosure auctions, follow court cases, check liens and set a maximum bid with practical guides and tools.",
  "/guides",
  false,
  { image: lead.image, alt: lead.alt },
);
const search = ref("");
const category = ref("All guides");
const categories = ["All guides", ...new Set(library.map((a) => a.category))];
const filtered = computed(
  () => category.value !== "All guides" || !!search.value.trim(),
);
const results = computed(() =>
  library.filter((a) => {
    if (!filtered.value) return a !== lead;
    const index = [a.title, a.description, a.category, ...a.tags]
      .join(" ")
      .toLowerCase();
    return (
      (category.value === "All guides" || category.value === a.category) &&
      search.value
        .trim()
        .toLowerCase()
        .split(/\s+/)
        .every((word) => index.includes(word))
    );
  }),
);
function reset() {
  search.value = "";
  category.value = "All guides";
}
</script>
<template>
  <div class="shell publication">
    <header class="library-head">
      <div>
        <h1>Research Guides</h1>
        <p>
          Learn how to research Allegheny County sheriff sale properties before
          you bid.
        </p>
      </div>
      <label class="search-box"
        ><Search :size="19" /><input
          v-model="search"
          type="search"
          placeholder="Search guides and tools"
          aria-label="Search guides"
      /></label>
    </header>
    <template v-if="!filtered">
      <NuxtLink :to="'/guides/' + lead.slug" class="lead-story">
        <img
          :src="'/guides/' + lead.image"
          :alt="lead.alt"
          width="720"
          height="356"
          fetchpriority="high" />
        <div>
          <span class="kicker">Featured guide</span>
          <h2>{{ lead.title }}</h2>
          <p>{{ lead.description }}</p>
          <div class="byline">
            {{ lead.minutes }} min read · Updated {{ prettyDate(lead.updated) }}
          </div>
          <strong>Read the guide <ArrowRight :size="17" /></strong></div
      ></NuxtLink>
      <nav class="learning-path" aria-label="Beginner learning path">
        <strong>New to bidding?</strong>
        <NuxtLink
          v-for="([path, label], i) in [
            [paths.start, 'Learn the basics'],
            [paths.court, 'Read the docket'],
            [paths.liens, 'Check liens'],
            [paths.bid, 'Set a budget'],
            [paths.checklist, 'Run the checklist'],
          ]"
          :key="path"
          :to="path!"
          ><span>{{ i + 1 }}</span
          >{{ label }}</NuxtLink
        >
      </nav>
    </template>
    <div class="category-bar" role="group" aria-label="Filter by category">
      <button
        v-for="name in categories"
        :key="name"
        :aria-pressed="category === name"
        @click="category = name"
      >
        {{ name }}
      </button>
    </div>
    <p v-if="filtered" class="byline" role="status">
      {{ results.length }} {{ results.length === 1 ? "guide" : "guides" }} found
      <button class="reset-guides" @click="reset">Clear filters</button>
    </p>
    <div class="reading-grid">
      <GuideCard v-for="a in results" :key="a.slug" :article="a" />
    </div>
    <p v-if="!results.length">
      Try a different topic, such as “parcel” or “budget”.
    </p>
    <GuideResources />
    <NuxtLink class="explore-sales" to="/sheriff-sales"
      >Explore upcoming sheriff sales <ChevronRight :size="17"
    /></NuxtLink>
  </div>
</template>
