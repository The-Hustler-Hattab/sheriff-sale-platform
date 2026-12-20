<script setup lang="ts">
import { Compass } from "lucide-vue-next";
import type { Detail } from "~~/shared/types";
const props = defineProps<{ listingId: number }>();
const open = ref(false),
  busy = ref(false),
  error = ref(""),
  record = shallowRef<Detail>(),
  trigger = ref<HTMLButtonElement>();
let serial = 0;
watch(
  () => props.listingId,
  () => {
    serial++;
    open.value = false;
    busy.value = false;
    record.value = undefined;
    error.value = "";
  },
);
async function toggle() {
  open.value = !open.value;
  if (!open.value || record.value || busy.value) return;
  const ticket = ++serial;
  busy.value = true;
  error.value = "";
  try {
    const item = await $fetch<Detail>("/api/v1/listings/" + props.listingId);
    if (serial === ticket) record.value = item;
  } catch {
    if (serial === ticket)
      error.value =
        "Research links are temporarily unavailable. Close and reopen to retry.";
  } finally {
    if (serial === ticket) busy.value = false;
  }
}
function close() {
  open.value = false;
  trigger.value?.focus();
}
</script>
<template>
  <div class="research-menu" @click.stop @keydown.esc.stop="close">
    <button
      type="button"
      ref="trigger"
      class="text-btn"
      :aria-expanded="open"
      @click="toggle"
    >
      <Compass :size="15" />Research tools
    </button>
    <div v-if="open" class="research-drawer">
      <p v-if="busy" role="status">Loading research tools…</p>
      <p v-else-if="error" role="alert">{{ error }}</p>
      <PropertyResearch v-else-if="record" :item="record" compact />
    </div>
  </div>
</template>
