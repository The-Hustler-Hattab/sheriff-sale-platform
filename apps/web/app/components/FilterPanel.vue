<script setup lang="ts">
import { X } from "lucide-vue-next";
const props = defineProps<{
  current: Record<string, string>;
  options: Record<string, string[]>;
}>();
const emit = defineEmits<{ apply: [Record<string, string>]; close: [] }>();
const form = reactive({ ...props.current });
const dialog = ref<HTMLDialogElement>();
onMounted(() => dialog.value?.showModal());
const legalFilters = {
  caseNumber: "Court case number",
  plaintiff: "Plaintiff",
  defendant: "Defendant",
  attorney: "Plaintiff attorney or firm",
};
const categories: Record<string, string> = {
  saleType: "Sale type",
  category: "Foreclosure category",
  status: "Auction status",
  confidence: "Annual data confidence",
  municipality: "Municipality",
  neighborhood: "Market neighborhood",
  zip: "ZIP code",
  district: "School district",
  type: "Property class",
  use: "Property use",
  condition: "Condition",
  style: "Building style",
};
const ranges: Record<string, string> = {
  activity: "Market Activity Score",
  turnover: "Annual residential turnover (%)",
  annualChange: "Annual median price change (%)",
  threeYearChange: "Three-year median price change (%)",
  fiveYearChange: "Five-year median price change (%)",
  marketPrice: "Quarterly median area sale price ($)",
  marketSales: "Quarterly residential transactions",
  beds: "Bedrooms",
  baths: "Bathrooms",
  living: "Living area (sq ft)",
  lot: "Lot area (sq ft)",
  built: "Year built",
  assessed: "County assessment ($)",
  value: "Market estimate ($)",
  previousPrice: "Previous eligible deed price ($)",
};
</script>
<template>
  <dialog
    aria-label="Property filters"
    ref="dialog"
    class="filters-dialog"
    @close="emit('close')"
  >
    <form @submit.prevent="emit('apply', form)">
      <header>
        <h2>Property filters</h2>
        <button
          type="button"
          class="icon"
          aria-label="Close filters"
          @click="dialog?.close()"
        >
          <X />
        </button>
      </header>
      <div class="filter-body">
        <p>
          Applying a filter includes only records with a reported value for that
          field.
        </p>
        <div class="filter-grid">
          <label v-for="(label, key) in legalFilters" :key="key"
            >{{ label }}
            <input
              v-model.trim="form[key]"
              maxlength="120"
              placeholder="Contains…"
          /></label>
          <label v-for="(label, key) in categories" :key="key"
            >{{ label
            }}<select v-model="form[key]">
              <option value="">Any</option>
              <option
                v-if="form[key] && !options[key]?.includes(form[key]!)"
                :value="form[key]"
              >
                {{ form[key] }}
              </option>
              <option v-for="v in options[key]" :key="v">{{ v }}</option>
            </select></label
          >
          <label
            >Auction year<input
              v-model="form.year"
              type="number"
              min="1900"
              max="2200" /></label
          ><label>Auction date<input v-model="form.date" type="date" /></label>
        </div>
        <fieldset v-for="(label, key) in ranges" :key="key">
          <legend>{{ label }}</legend>
          <div class="filter-grid">
            <label
              >Minimum<input
                v-model="form[key + 'Min']"
                type="number"
                :min="String(key).endsWith('Change') ? -100 : 0"
                step="any"
                :max="form[key + 'Max'] || undefined"
                placeholder="No minimum" /></label
            ><label
              >Maximum<input
                v-model="form[key + 'Max']"
                type="number"
                step="any"
                :min="
                  form[key + 'Min'] ||
                  (String(key).endsWith('Change') ? -100 : 0)
                "
                placeholder="No maximum"
            /></label>
          </div>
        </fieldset>
        <div class="filter-grid">
          <label
            >Market Activity Score availability<select v-model="form.scored">
              <option value="">Include all</option>
              <option value="true">Scored areas</option>
              <option value="false">Insufficient Data</option>
            </select></label
          >
          <label
            >Area market data<select v-model="form.marketAvailable">
              <option value="">Include all areas</option>
              <option value="true">Published statistics available</option>
              <option value="false">Insufficient data or unmatched</option>
            </select></label
          >
          <label
            >Stories<input
              v-model="form.stories"
              type="number"
              min="0"
              step="0.5" /></label
          ><label
            >Basement garage<select v-model="form.garage">
              <option value="">Any</option>
              <option value="true">Has recorded spaces</option>
              <option value="false">Zero recorded spaces</option>
            </select></label
          ><label
            >Market estimate<select v-model="form.valued">
              <option value="">Any</option>
              <option value="true">Available</option>
              <option value="false">Unavailable</option>
            </select></label
          ><label
            >Historical range<select v-model="form.ranged">
              <option value="">Any</option>
              <option value="true">Available</option>
              <option value="false">Unavailable</option>
            </select></label
          ><label
            >Previous eligible sale from<input
              v-model="form.previousFrom"
              type="date" /></label
          ><label
            >Previous eligible sale through<input
              v-model="form.previousTo"
              type="date"
          /></label>
        </div>
      </div>
      <div class="dialog-actions">
        <button
          type="button"
          @click="Object.keys(form).forEach((k) => (form[k] = ''))"
        >
          Reset fields</button
        ><UButton type="submit" class="primary">Apply filters</UButton>
      </div>
    </form>
  </dialog>
</template>
