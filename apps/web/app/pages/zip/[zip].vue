<script setup lang="ts">
definePageMeta({ key: (r) => r.path });
const route = useRoute();
</script>
<template>
  <PlaceArchive kind="zip" :value="String(route.params.zip)" />
</template>
