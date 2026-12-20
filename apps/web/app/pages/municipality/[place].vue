<script setup lang="ts">
definePageMeta({ key: (r) => r.path });
const route = useRoute();
</script>
<template>
  <PlaceArchive kind="municipality" :value="String(route.params.place)" />
</template>
