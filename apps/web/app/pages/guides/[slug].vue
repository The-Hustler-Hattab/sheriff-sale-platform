<script setup lang="ts">
import { ChevronRight, ArrowLeft, ArrowRight } from "lucide-vue-next";
import { prettyDate } from "~~/shared/format";
import type { GuideArticle, GuideMeta } from "~~/shared/research";
import "~/assets/research.css";
definePageMeta({ key: (r) => r.path });
const route = useRoute();
const config = useRuntimeConfig().public;
const slug = String(route.params.slug);
if (!/^[a-z0-9-]+$/.test(slug))
  throw createError({ statusCode: 404, statusMessage: "Guide not found" });
const [{ data, error }, { data: library }] = await Promise.all([
  useFetch<GuideArticle>("/api/guides/" + slug),
  useFetch<GuideMeta[]>("/api/guides"),
]);
if (!data.value)
  throw createError({
    statusCode: error.value?.statusCode || 404,
    statusMessage: "Guide not found",
  });
const article = data.value;
const items = library.value ?? [];
const index = items.findIndex((item) => item.slug === slug);
const adjacent = [items[index - 1], items[index + 1]];
const related = items.filter((item) => article.related.includes(item.slug));
const canonical = "/guides/" + slug;
usePageMeta(
  article.seoTitle,
  article.seoDescription,
  canonical,
  false,
  article,
);
useSeoMeta({
  articlePublishedTime: article.published,
  articleModifiedTime: article.updated,
  articleSection: article.category,
  author: article.author,
});
useHead({
  script: [
    {
      type: "application/ld+json",
      textContent: JSON.stringify({
        "@context": "https://schema.org",
        "@type": "Article",
        headline: article.title,
        description: article.seoDescription,
        mainEntityOfPage: new URL(canonical, config.siteOrigin).href,
        image: new URL("/guides/" + article.image, config.siteOrigin).href,
        datePublished: article.published,
        dateModified: article.updated,
        author: { "@type": "Organization", name: article.author },
        publisher: { "@type": "Organization", name: config.siteName },
        articleSection: article.category,
        keywords: article.tags,
      }).replace(/</g, "\\u003c"),
    },
  ],
});
const toc = [
  ...article.toc,
  { id: "official-resources", label: "Official resources" },
];
</script>
<template>
  <article class="shell publication long-read">
    <nav class="crumb" aria-label="Breadcrumb">
      <NuxtLink to="/sheriff-sales">Property search</NuxtLink>
      <ChevronRight :size="13" />
      <NuxtLink to="/guides">Research Guides</NuxtLink>
      <ChevronRight :size="13" />
      <span aria-current="page">{{ article.category }}</span>
    </nav>
    <header class="story-header">
      <div>
        <span class="kicker"
          >{{ article.category }} · {{ article.minutes }} min read</span
        >
        <h1>{{ article.title }}</h1>
        <p>{{ article.description }}</p>
        <div class="byline">
          By {{ article.author }}<br />Published
          <time :datetime="article.published">{{
            prettyDate(article.published)
          }}</time>
          · Updated
          <time :datetime="article.updated">{{
            prettyDate(article.updated)
          }}</time>
        </div>
      </div>
      <img
        :src="'/guides/' + article.image"
        :alt="article.alt"
        width="720"
        height="356"
        fetchpriority="high"
      />
    </header>
    <div class="reading-layout">
      <aside class="contents">
        <nav aria-label="Table of contents">
          <strong>On this page</strong
          ><a v-for="link in toc" :key="link.id" :href="'#' + link.id">{{
            link.label
          }}</a>
        </nav>
        <details>
          <summary>On this page</summary>
          <a v-for="link in toc" :key="link.id" :href="'#' + link.id">{{
            link.label
          }}</a>
        </details>
      </aside>
      <div class="reading-body">
        <GuideBlock
          v-for="(block, i) in article.blocks"
          :key="i"
          :block="block"
        />
        <GuideResources :references="article.references" />
        <p class="guide-note">
          Independent of Allegheny County government. This guide is for
          education and provides no legal, financial or title insurance advice.
          Verify current auction terms with the Sheriff’s Office and consult
          qualified Pennsylvania real estate, legal and title professionals
          before bidding.
        </p>
        <NuxtLink to="/sheriff-sales" class="explore-sales"
          >Explore sheriff sale properties <ArrowRight :size="16"
        /></NuxtLink>
      </div>
    </div>
    <section class="related-reading">
      <h2>Related guides</h2>
      <div class="reading-grid">
        <GuideCard
          v-for="item in related"
          :key="item.slug"
          :article="item"
          related
        />
      </div>
    </section>
    <nav class="sequence" aria-label="Guide sequence">
      <NuxtLink
        v-for="(a, i) in adjacent"
        :key="i"
        :to="a ? '/guides/' + a.slug : '/guides'"
        ><strong
          ><ArrowLeft v-if="!i" :size="16" />{{
            a ? (i ? "Next guide" : "Previous guide") : "All guides"
          }}<ArrowRight v-if="i" :size="16" /></strong
        >{{ a?.title }}</NuxtLink
      >
    </nav>
  </article>
</template>
