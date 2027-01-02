<script setup lang="ts">
import { Printer, RotateCcw } from "lucide-vue-next";
import groups from "~~/content/checklist.json";
const route = useRoute();
const scope = computed(() => {
  const id = route.query.scope;
  return typeof id === "string" && /^(property|listing)-[1-9]\d{0,18}$/.test(id)
    ? id
    : "general";
});
const key = computed(() => "sheriff-checklist:v1:" + scope.value);
const all = Object.values(groups).flat();
const checked = ref<string[]>([]);
const unavailable = ref(false);
function load() {
  checked.value = [];
  unavailable.value = false;
  try {
    const data: unknown = JSON.parse(localStorage.getItem(key.value) ?? "[]");
    if (Array.isArray(data))
      checked.value = all.filter((item) => data.includes(item));
  } catch {
    unavailable.value = true;
  }
}
function save() {
  try {
    if (checked.value.length)
      localStorage.setItem(key.value, JSON.stringify(checked.value));
    else localStorage.removeItem(key.value);
    unavailable.value = false;
  } catch {
    unavailable.value = true;
  }
}
function reset() {
  if (window.confirm("Clear progress for this checklist?")) {
    checked.value = [];
    save();
  }
}
function printList() {
  window.print();
}
onMounted(load);
watch(key, load);
</script>
<template>
  <section class="check-tool" aria-label="Due diligence checklist">
    <div class="check-head">
      <strong>{{
        scope === "general" ? "General checklist" : scope.replace("-", " #")
      }}</strong>
      <span aria-live="polite"
        >{{ checked.length }} of {{ all.length }} complete</span
      >
      <progress
        aria-label="Checklist progress"
        :value="checked.length"
        :max="all.length"
      />
      <p v-if="unavailable" role="alert">
        Browser storage unavailable. Print a copy to keep your work.
      </p>
      <p v-else>
        Saved in this browser for this checklist only. Review any unresolved
        risk before bidding.
      </p>
      <div>
        <button type="button" @click="printList">
          <Printer :size="16" />Print or Save as PDF
        </button>
        <button type="button" @click="reset" :disabled="!checked.length">
          <RotateCcw :size="15" /> Reset
        </button>
      </div>
    </div>
    <fieldset v-for="(tasks, group) in groups" :key="group">
      <legend>{{ group }}</legend>
      <label v-for="task in tasks" :key="task"
        ><input
          type="checkbox"
          :value="task"
          v-model="checked"
          @change="save"
        />{{ task }}</label
      >
    </fieldset>
  </section>
</template>
