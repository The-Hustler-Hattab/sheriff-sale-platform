<script setup lang="ts">
import { ZoomIn, X } from "lucide-vue-next";
const props = defineProps<{
  name: string;
  details: readonly [number, number, string, string];
}>();
const dialog = ref<HTMLDialogElement>();
const src = computed(() => "/guides/" + props.name);
</script>
<template>
  <figure class="record-image">
    <button
      type="button"
      :aria-label="'Enlarge image: ' + details[2]"
      @click="dialog?.showModal()"
    >
      <img
        :src="src + '.webp'"
        :srcset="
          src +
          '-small.webp ' +
          details[0] / 2 +
          'w, ' +
          src +
          '.webp ' +
          details[0] +
          'w'
        "
        sizes="(max-width: 800px) 94vw, 760px"
        :width="details[0]"
        :height="details[1]"
        :alt="details[2]"
        loading="lazy"
      />
      <span><ZoomIn :size="16" /> Enlarge</span>
    </button>
    <figcaption>{{ details[3] }}</figcaption>
    <dialog
      ref="dialog"
      aria-label="Enlarged record"
      @click.self="dialog?.close()"
    >
      <button type="button" autofocus @click="dialog?.close()">
        <X :size="18" /> Close
      </button>
      <div tabindex="0" role="region" aria-label="Scroll to view full image">
        <img
          :src="src + '.webp'"
          :alt="details[2]"
          :width="details[0]"
          :height="details[1]"
          loading="lazy"
        />
      </div>
      <p>{{ details[3] }}</p>
    </dialog>
  </figure>
</template>
