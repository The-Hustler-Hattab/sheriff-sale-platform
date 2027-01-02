<script setup lang="ts">
import { ChevronDown, X } from "lucide-vue-next";
import {
  activeCount,
  advancedKeys,
  keysFor,
  optionLabel,
  sections,
  type Criteria,
} from "~~/shared/filters";
import { quantity } from "~~/shared/format";
const props = defineProps<{
  current: Criteria;
  options: Record<string, string[]>;
  preview: (changes: Criteria, signal: AbortSignal) => Promise<number>;
  total?: number;
}>();
const emit = defineEmits<{ apply: [Criteria]; close: [] }>();
const form = reactive<Criteria>({ ...props.current });
const dialog = ref<HTMLDialogElement>();
const count = ref(props.total);
const expanded = reactive(
  new Set(
    sections.filter((s) => activeCount(keysFor(s), form)).map((s) => s.title),
  ),
);
const fields = sections.flatMap(keysFor);
const changes = computed(() =>
  Object.fromEntries(
    fields
      .filter((k) => (form[k] || "") !== (props.current[k] || ""))
      .map((k) => [k, form[k] || ""]),
  ),
);
const reversedDates = computed(
  () =>
    form.previousFrom && form.previousTo && form.previousFrom > form.previousTo,
);
function reversed(key: string) {
  const min = form[key + "Min"],
    max = form[key + "Max"];
  return !!min && !!max && Number(min) > Number(max);
}
const invalid = computed(
  () =>
    reversedDates.value ||
    sections.some((s) => s.fields.some((f) => reversed(f.key))),
);
function reset(keys: string[]) {
  for (const key of keys) form[key] = "";
}
function input(event: Event, key: string) {
  form[key] = (event.target as HTMLInputElement).value.trim();
}
function toggle(title: string) {
  if (expanded.has(title)) expanded.delete(title);
  else expanded.add(title);
}
watch(
  changes,
  (draft, _, cleanup) => {
    count.value = undefined;
    if (!Object.keys(draft).length) {
      count.value = props.total;
      return;
    }
    if (invalid.value || dialog.value?.querySelector("input:invalid")) return;
    const controller = new AbortController();
    const timer = setTimeout(async () => {
      if (dialog.value?.querySelector("input:invalid")) return;
      try {
        const total = await props.preview(draft, controller.signal);
        if (!controller.signal.aborted) count.value = total;
      } catch {
        // A failed preview must not prevent applying a valid search.
      }
    }, 350);
    cleanup(() => {
      clearTimeout(timer);
      controller.abort();
    });
  },
  { flush: "post" },
);
onMounted(() => dialog.value?.showModal());
function apply() {
  if (invalid.value) return;
  dialog.value?.close();
  emit("apply", changes.value);
}
</script>
<template>
  <dialog
    aria-labelledby="advanced-title"
    ref="dialog"
    class="filters-dialog advanced"
    @close="emit('close')"
  >
    <form @submit.prevent="apply">
      <header>
        <h2 id="advanced-title">More filters</h2>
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
          Filters use reported values only. Missing values are excluded when a
          range is set.
        </p>
        <div class="expand-tools">
          <button
            type="button"
            @click="sections.forEach((s) => expanded.add(s.title))"
          >
            Expand all
          </button>
          <button type="button" @click="expanded.clear()">Collapse all</button>
        </div>
        <section
          v-for="(section, i) in sections"
          :key="section.title"
          class="filter-section"
        >
          <div class="section-head">
            <h3>
              <button
                type="button"
                :aria-expanded="expanded.has(section.title)"
                :aria-controls="'filters-' + i"
                @click="toggle(section.title)"
              >
                <component :is="section.icon" :size="18" aria-hidden="true" />{{
                  section.title
                }}
                <span
                  v-if="activeCount(keysFor(section), form)"
                  class="filter-count"
                  >{{ activeCount(keysFor(section), form) }}</span
                >
                <ChevronDown :size="17" aria-hidden="true" />
              </button>
            </h3>
            <button
              v-if="activeCount(keysFor(section), form)"
              type="button"
              class="text-btn"
              :aria-label="'Reset ' + section.title"
              @click="reset(keysFor(section))"
            >
              Reset
            </button>
          </div>
          <div
            v-show="expanded.has(section.title)"
            :id="'filters-' + i"
            class="filter-grid advanced-grid"
            @invalid.capture="expanded.add(section.title)"
          >
            <template v-for="field in section.fields" :key="field.key">
              <fieldset v-if="field.kind === 'range'">
                <legend>{{ field.label }}</legend>
                <div class="filter-grid">
                  <label v-for="suffix in ['Min', 'Max']" :key="suffix"
                    >{{ suffix === "Min" ? "Minimum" : "Maximum" }}
                    <input
                      type="number"
                      :value="form[field.key + suffix]"
                      @input="input($event, field.key + suffix)"
                      :min="
                        field.key === 'activity'
                          ? 1
                          : field.key.endsWith('Change')
                            ? -100
                            : 0
                      "
                      :max="field.key === 'activity' ? 10 : 1e12"
                      :step="field.key === 'activity' ? 1 : 'any'"
                      :aria-invalid="reversed(field.key)"
                      placeholder="Any"
                    />
                  </label>
                </div>
                <p v-if="reversed(field.key)" role="alert">
                  Minimum cannot exceed maximum.
                </p>
                <p v-if="field.key === 'caseCost'">
                  Reported for the entire case. This is not an opening bid.
                </p>
              </fieldset>
              <label v-else
                >{{ field.label }}
                <select
                  v-if="field.kind === 'choice'"
                  :value="form[field.key] || ''"
                  @change="input($event, field.key)"
                >
                  <option value="">Any</option>
                  <template v-if="field.choices">
                    <option
                      v-for="(label, key) in field.choices"
                      :key="key"
                      :value="key"
                    >
                      {{ label }}
                    </option>
                  </template>
                  <template v-else>
                    <option
                      v-for="option in new Set(
                        [...(options[field.key] || []), form[field.key]].filter(
                          Boolean,
                        ),
                      )"
                      :key="option"
                      :value="option"
                    >
                      {{ optionLabel(option!) }}
                    </option>
                  </template>
                </select>
                <input
                  v-else
                  :value="form[field.key]"
                  @input="input($event, field.key)"
                  :type="field.kind"
                  maxlength="120"
                  :min="
                    field.key === 'year'
                      ? 1900
                      : field.kind === 'number'
                        ? 0
                        : undefined
                  "
                  :max="field.key === 'year' ? 2200 : undefined"
                  :step="field.key === 'stories' ? 0.5 : undefined"
                  :placeholder="field.kind === 'text' ? 'Contains…' : 'Any'"
                />
              </label>
              <p
                v-if="field.key === 'previousTo' && reversedDates"
                role="alert"
              >
                Start date cannot be after the end date.
              </p>
            </template>
          </div>
        </section>
      </div>
      <div class="dialog-actions">
        <button type="button" @click="reset(advancedKeys)">
          Reset filters
        </button>
        <button type="button" @click="dialog?.close()">Cancel</button>
        <button
          type="submit"
          class="primary"
          :disabled="!!invalid"
          aria-live="polite"
        >
          {{
            count == null
              ? "Show matching properties"
              : "Show " + quantity(count, "property")
          }}
        </button>
      </div>
    </form>
  </dialog>
</template>
