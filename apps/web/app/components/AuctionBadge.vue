<script setup lang="ts">
import { auctionStatus } from "~~/shared/auction";
const props = defineProps<{ status?: string | null }>();
const presentation = computed(() => auctionStatus(props.status));
</script>
<template>
  <span
    class="status"
    :class="presentation.tone"
    :title="presentation.description"
  >
    <i aria-hidden="true" />{{ presentation.label }}
  </span>
</template>
