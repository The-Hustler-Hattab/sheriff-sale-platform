<script setup lang="ts">
import { quantity } from "~~/shared/format";
import { filterLabel } from "~~/shared/filters";
import { Download, X } from "lucide-vue-next";
const props = defineProps<{
  search: Record<string, string>;
  period: string;
  total: number;
  selected: number[];
  pageCount: number;
}>();
const filterSummary = computed(() =>
  Object.entries(props.search)
    .filter(([key]) => !["month", "page", "limit"].includes(key))
    .map(([key, v]) => filterLabel(key, v))
    .join("  |  "),
);
const dialog = ref<HTMLDialogElement>();
const format = ref<"xlsx" | "csv">("xlsx"),
  scope = ref<"all" | "page" | "selected">("all"),
  busy = ref(false),
  message = ref("");
function open() {
  message.value = "";
  scope.value = "all";
  dialog.value?.showModal();
}
async function download() {
  if (busy.value) return;
  busy.value = true;
  message.value = "Preparing your download…";
  try {
    const response = await fetch("/api/v1/listings/export", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        search: props.search,
        scope: scope.value,
        format: format.value,
        selected: scope.value === "selected" ? props.selected : [],
      }),
    });
    if (!response.ok) {
      const err = await response.json();
      throw new Error(
        typeof err.detail === "string" ? err.detail : "Download unavailable",
      );
    }
    const url = URL.createObjectURL(await response.blob());
    const link = document.createElement("a");
    link.href = url;
    link.download =
      response.headers
        .get("Content-Disposition")
        ?.match(/filename="([^"]+)"/)?.[1] ||
      "allegheny-sheriff-sales." + format.value;
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    message.value = "Download prepared.";
  } catch (e) {
    message.value = e instanceof Error ? e.message : "Download failed.";
  } finally {
    busy.value = false;
  }
}
</script>
<template>
  <button class="text-btn" @click="open">
    <Download :size="15" aria-hidden="true" />Download results
  </button>
  <dialog
    ref="dialog"
    aria-label="Download property data"
    class="filters-dialog"
  >
    <form @submit.prevent="download">
      <header>
        <h2>Download property data</h2>
        <button
          type="button"
          class="icon"
          aria-label="Close download"
          @click="dialog?.close()"
        >
          <X />
        </button>
      </header>
      <div class="filter-body">
        <p>{{ period }} · {{ quantity(total, "record", "matching") }}</p>
        <p v-if="filterSummary">{{ filterSummary }}</p>
        <div class="filter-grid">
          <label
            >File format<select v-model="format">
              <option value="xlsx">Excel workbook (.xlsx)</option>
              <option value="csv">CSV (.csv)</option>
            </select></label
          ><label
            >Include<select v-model="scope">
              <option value="all">
                All {{ quantity(total, "record", "matching") }}
              </option>
              <option value="selected" :disabled="!selected.length">
                {{ quantity(selected.length, "record", "selected") }}
              </option>
              <option value="page">Current page ({{ pageCount }})</option>
            </select></label
          >
        </div>
        <p v-if="format === 'csv'">
          Excel may convert CSV identifiers to numbers. Choose XLSX to preserve
          leading zeros.
        </p>
        <p role="status">{{ message }}</p>
      </div>
      <div class="dialog-actions">
        <button type="button" @click="dialog?.close()">Cancel</button
        ><button class="primary" :disabled="busy || !total">
          Download {{ format.toUpperCase() }}
        </button>
      </div>
    </form>
  </dialog>
</template>
