<script setup lang="ts">
definePageMeta({ key: (route) => route.path });
const route = useRoute();
const year = String(route.params.year),
  month = String(route.params.month || "");
const names = Array.from({ length: 12 }, (_, i) =>
  new Intl.DateTimeFormat("en-US", { month: "long", timeZone: "UTC" }).format(
    new Date(Date.UTC(2000, i, 1)),
  ),
);
const i = names.findIndex((n) => n.toLowerCase() === month);
if (!/^(19|20)\d{2}$/.test(year) || (month && i < 0))
  throw createError({
    statusCode: 404,
    statusMessage: "Unknown auction archive",
  });
const base: Record<string, string> = month
  ? { month: year + "-" + String(i + 1).padStart(2, "0") }
  : { year };
</script>
<template>
  <Discovery
    :heading="(month ? names[i] + ' ' : '') + year + ' auction archive'"
    :base="base"
    archive
  />
</template>
