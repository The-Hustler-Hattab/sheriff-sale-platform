<script setup lang="ts">
import type { Place } from "~~/shared/types";
import { readable, slug } from "~~/shared/format";
const props = defineProps<{ kind: "municipality" | "zip"; value: string }>();
const { data, error } = await useFetch<Place[]>("/api/v1/municipalities", {
  query: { kind: props.kind === "zip" ? "zip_code" : "municipality" },
});
if (error.value)
  throw createError({
    statusCode: 503,
    statusMessage: "Archive temporarily unavailable",
  });
const place = data.value?.find((p) => slug(p.name) === props.value);
if (!place)
  throw createError({ statusCode: 404, statusMessage: "Unknown location" });
</script>
<template>
  <Discovery
    :heading="readable(place.name) + ' sheriff sales'"
    :base="{ [kind]: place.name, month: 'all' }"
    archive
  />
</template>
