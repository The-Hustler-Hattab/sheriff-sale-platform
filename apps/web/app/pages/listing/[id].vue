<script setup lang="ts">
import type { Detail } from "~~/shared/types";
import { prettyDate, readable } from "~~/shared/format";
definePageMeta({ key: (route) => route.path });
const route = useRoute();
if (!/^\d+$/.test(String(route.params.id)))
  throw createError({ statusCode: 404 });
const { data, error } = await useFetch<Detail>(
  "/api/v1/listings/" + route.params.id,
);
if (!data.value)
  throw createError({
    statusCode: error.value?.statusCode || 503,
    statusMessage: "Auction record unavailable",
  });
const p = data.value;
usePageMeta(
  (readable(p.address) || "Auction record") +
    " · " +
    prettyDate(p.auction_date),
  "Dated sheriff sale record and official document for case " +
    p.case_number +
    ".",
  route.path,
  !!p.property_id || !p.address,
);
</script>
<template><PropertyReport :item="p" /></template>
