<script setup lang="ts">
import { ArrowUpRight } from "lucide-vue-next";
import type { GuideMeta } from "~~/shared/research";
import { prettyDate } from "~~/shared/format";
defineProps<{ article: GuideMeta; related?: boolean }>();
</script>
<template>
  <NuxtLink class="story-card" :to="'/guides/' + article.slug">
    <img
      :src="'/guides/' + article.image"
      width="720"
      height="356"
      :alt="article.alt"
      loading="lazy"
    />
    <span class="kicker"
      >{{ article.category }}{{ article.featured ? " · Featured" : ""
      }}<ArrowUpRight :size="17"
    /></span>
    <component :is="related ? 'h3' : 'h2'">{{ article.title }}</component>
    <p v-if="!related">{{ article.description }}</p>
    <div class="byline">
      {{ article.minutes }} min read · Updated {{ prettyDate(article.updated) }}
    </div>
  </NuxtLink>
</template>
