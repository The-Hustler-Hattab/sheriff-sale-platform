<script setup lang="ts">
import { ExternalLink } from "lucide-vue-next";
import { resources, type Resource } from "~~/shared/research";
const props = defineProps<{ references?: Resource[] }>();
const entries = computed(
  () =>
    props.references?.map((key) => resources[key]) ?? Object.values(resources),
);
</script>
<template>
  <section id="official-resources" class="resource-list">
    <h2>Official resources</h2>
    <div>
      <a
        v-for="[label, description, url] in entries"
        :key="url"
        :href="url"
        rel="noopener noreferrer"
        target="_blank"
      >
        <strong>{{ label }} <ExternalLink :size="13" /></strong
        ><span>{{ description }}</span>
      </a>
    </div>
  </section>
</template>
