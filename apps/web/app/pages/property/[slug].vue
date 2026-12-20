<script setup lang="ts">
import type { Detail } from "~~/shared/types";
import { propertyPath, prettyDate, readable } from "~~/shared/format";
definePageMeta({ key: (route) => route.path });
const route = useRoute();
const id = String(route.params.slug).match(/-(\d+)$/)?.[1];
if (!id)
  throw createError({ statusCode: 404, statusMessage: "Unknown property" });
const { data, error } = await useFetch<Detail>("/api/v1/properties/" + id);
if (!data.value)
  throw createError({
    statusCode: error.value?.statusCode || 503,
    statusMessage: "Property record unavailable",
  });
const p = data.value;
if (route.path !== propertyPath(p))
  await navigateTo(propertyPath(p), { redirectCode: 301, replace: true });
usePageMeta(
  readable(p.address) + " | Sheriff sale history",
  readable(p.municipality) +
    " property record for " +
    prettyDate(p.auction_date) +
    ". Explore verified parcel facts and published auction history.",
  propertyPath(p),
);
</script>
<template><PropertyReport :item="p" /></template>
