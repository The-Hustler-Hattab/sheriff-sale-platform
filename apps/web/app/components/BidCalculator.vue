<script setup lang="ts">
const fields = [
  "Estimated resale value after repairs",
  "Repair costs",
  "Closing and transaction costs",
  "Potential surviving obligations",
  "Occupancy and possession costs",
  "Holding costs",
  "Contingency reserve",
  "Desired profit",
];
const values = ref(fields.map(() => ""));
function cents(value: string) {
  const cleaned = value.trim();
  if (!/^(?:\d{1,12}|\d{1,3}(?:,\d{3}){1,3})(?:\.\d{1,2})?$/.test(cleaned))
    return null;
  const [whole, fraction = ""] = cleaned.replaceAll(",", "").split(".");
  return Number(whole) * 100 + Number(fraction.padEnd(2, "0"));
}
const parsed = computed(() => values.value.map(cents));
const result = computed(() => {
  let total = 0;
  for (const [index, value] of parsed.value.entries()) {
    if (value === null) return null;
    total += index === 0 ? value : -value;
  }
  return total;
});
const dollars = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
});
</script>
<template>
  <section class="bid-tool" aria-label="Maximum bid calculator">
    <p>
      Enter all eight amounts in US dollars. Use 0 only for a cost you have
      ruled out. These figures stay on this page.
    </p>
    <div class="bid-inputs">
      <label v-for="(field, i) in fields" :key="field"
        >{{ field }}
        <input
          type="text"
          inputmode="decimal"
          v-model="values[i]"
          required
          :aria-invalid="!!values[i] && parsed[i] === null"
          placeholder="0.00"
          :aria-describedby="
            values[i] && parsed[i] === null ? 'bid-error-' + i : undefined
          "
        />
        <small v-if="values[i] && parsed[i] === null" :id="'bid-error-' + i"
          >Enter a nonnegative amount with up to 12 digits and two decimal
          places.</small
        ></label
      >
    </div>
    <div class="bid-result">
      <div>
        Estimated maximum bid
        <output aria-live="polite">{{
          result === null
            ? "Complete all amounts"
            : dollars.format(result / 100)
        }}</output>
      </div>
      <button type="button" @click="values = fields.map(() => '')">
        Clear
      </button>
    </div>
    <p v-if="result !== null && result <= 0">
      These assumptions leave no room for a positive bid.
    </p>
  </section>
</template>
