<script setup lang="ts">
import { Info } from "lucide-vue-next";
import { auctionStatus, statusCodes } from "~~/shared/auction";
import { guides } from "~~/shared/guides";
import { number } from "~~/shared/format";
const props = defineProps<{
  selected: string;
  counts?: Record<string, number>;
  updated?: string | null;
}>();
defineEmits<{ select: [string] }>();
const rail = ref<HTMLElement>();
const choices = computed(() => {
  const counts = props.counts;
  const all = counts && Object.values(counts).reduce((a, b) => a + b, 0);
  return Array.from(
    new Set([...statusCodes, ...Object.keys(counts || {}), props.selected]),
    (code) => ({
      ...auctionStatus(code),
      code,
      count: code === "ALL" ? all : counts && (counts[code] ?? 0),
    }),
  );
});
const updatedLabel = computed(
  () =>
    props.updated &&
    new Intl.DateTimeFormat("en-US", {
      month: "short",
      day: "numeric",
      year: "numeric",
      hour: "numeric",
      minute: "2-digit",
      timeZone: "America/New_York",
      timeZoneName: "short",
    }).format(new Date(props.updated)),
);
function reveal() {
  const bar = rail.value;
  const button = bar?.querySelector<HTMLElement>('[aria-pressed="true"]');
  if (!bar || !button) return;
  const left = button.offsetLeft - bar.scrollLeft;
  if (left < 0 || left + button.offsetWidth > bar.clientWidth)
    bar.scrollLeft =
      button.offsetLeft - (bar.clientWidth - button.offsetWidth) / 2;
}
onMounted(() => {
  reveal();
  const observer = new ResizeObserver(reveal);
  observer.observe(rail.value!);
  onBeforeUnmount(() => observer.disconnect());
});
watch(choices, reveal, { flush: "post" });
</script>
<template>
  <div class="auction-strip">
    <div
      class="status-options"
      role="group"
      aria-label="Auction status"
      ref="rail"
    >
      <button
        v-for="choice in choices"
        :key="choice.code"
        :aria-pressed="selected === choice.code"
        :class="choice.tone"
        :title="choice.description"
        :aria-description="choice.description"
        @click="$emit('select', choice.code === 'ALL' ? 'all' : choice.code)"
      >
        <i aria-hidden="true" />{{ choice.label }}
        <span>{{ choice.count == null ? "—" : number(choice.count) }}</span>
      </button>
    </div>
    <div class="verification">
      <Info :size="14" aria-hidden="true" />
      <p>
        Auction statuses can change before the sale. Verify current availability
        with the
        <a :href="guides.disclaimer?.source"
          >Allegheny County Sheriff’s Office</a
        >
        before bidding.
      </p>
      <time v-if="updated" :datetime="updated"
        >Latest record update · {{ updatedLabel }}</time
      >
    </div>
  </div>
</template>
