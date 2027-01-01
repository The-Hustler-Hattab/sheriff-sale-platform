<script setup lang="ts">
import { Info, TriangleAlert, Quote } from "lucide-vue-next";
import { illustrations, type ArticleBlock } from "~~/shared/research";
const props = defineProps<{ block: ArticleBlock }>();
const image = computed(
  () => illustrations[props.block.title as keyof typeof illustrations],
);
const notes = { info: Info, warning: TriangleAlert, experience: Quote };
</script>
<template>
  <GuideImage
    v-if="block.kind === 'image'"
    :name="block.title"
    :details="image"
  />
  <LazyBidCalculator v-else-if="block.kind === 'calculator'" />
  <LazyPropertyChecklist v-else-if="block.kind === 'checklist'" />
  <GuideComparison
    v-else-if="block.kind === 'chart' && block.rows"
    :title="block.title"
    :rows="block.rows"
  />
  <details v-else-if="block.kind === 'faq'" class="guide-faq">
    <summary>{{ block.title }}</summary>
    <div v-html="block.html" />
  </details>
  <div
    v-else-if="block.kind === 'table'"
    class="guide-table"
    tabindex="0"
    role="region"
    :aria-label="block.title"
    v-html="block.html"
  />
  <aside
    v-else-if="
      block.kind === 'info' ||
      block.kind === 'experience' ||
      block.kind === 'warning'
    "
    :class="['notice-box', block.kind]"
  >
    <strong
      ><component :is="notes[block.kind]" :size="20" />{{ block.title }}</strong
    >
    <div v-html="block.html" />
  </aside>
  <div v-else :class="['guide-prose', block.kind]" v-html="block.html" />
</template>
