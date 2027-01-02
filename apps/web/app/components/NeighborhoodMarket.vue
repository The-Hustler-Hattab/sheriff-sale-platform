<script setup lang="ts">
import type { RollingMarket } from "~~/shared/types";
const props = defineProps<{ listingId: number }>();
interface Quarter {
  area_name: string;
  geography: string;
  sale_quarter: string;
  transactions: number;
  properties_sold: number;
  median_price: string;
  median_ppsf: string | null;
  area_sample: number;
}
const api = useRequestFetch();
const { data, error } = await useAsyncData(
  "listing-market-" + props.listingId,
  () => api<Quarter[]>("/api/v1/listings/" + props.listingId + "/market"),
);
const { data: county } = await useAsyncData("market-county-history", () =>
  api<Quarter[]>("/api/v1/market/county/42003"),
);
const { data: annualRows, error: annualError } = await useAsyncData(
  "rolling-" + props.listingId,
  () =>
    api<RollingMarket[]>(
      "/api/v1/listings/" + props.listingId + "/rolling-market",
    ),
);
const annual = computed(() => annualRows.value?.[0]);
const recent = computed(() => data.value?.[0]);
function change(years: number): number | null {
  const current = recent.value;
  if (!current || current.transactions < 20) return null;
  const previous = data.value?.find(
    (q) =>
      q.sale_quarter ===
      String(Number(current.sale_quarter.slice(0, 4)) - years) +
        current.sale_quarter.slice(4),
  );
  if (
    !previous ||
    previous.transactions < 20 ||
    Number(previous.median_price) <= 0
  )
    return null;
  return (
    100 * (Number(current.median_price) / Number(previous.median_price) - 1)
  );
}
const changes = computed(() =>
  [1, 3, 5].map((years) => {
    const value = change(years);
    if (value === null) return { years, label: "Insufficient data", tone: "" };
    const label = value.toFixed(1);
    return {
      years,
      label: (Number(label) > 0 ? "+" : "") + label + "%",
      tone: Number(label) > 0 ? "gain" : Number(label) < 0 ? "decline" : "",
    };
  }),
);
const dollars = (value: string | null) =>
  value == null
    ? "Unavailable"
    : Number(value).toLocaleString("en-US", {
        style: "currency",
        currency: "USD",
        maximumFractionDigits: 0,
      });
const trend = computed(() => data.value?.slice(0, 8).toReversed() ?? []);
const ceiling = computed(() =>
  Math.max(1, ...trend.value.map((q) => Number(q.median_price))),
);
</script>
<template>
  <section class="report-section neighborhood">
    <h2>Neighborhood Market Intelligence</h2>
    <p v-if="error">Market records could not be loaded.</p>
    <p v-else-if="!recent">
      Quarterly statistics are unavailable for this parcel.
    </p>
    <template v-else>
      <h3>{{ recent.area_name }}</h3>
      <p>
        {{
          recent.geography === "municipality"
            ? "Municipality-level fallback"
            : "Pittsburgh neighborhood"
        }}
        · {{ recent.sale_quarter }}
      </p>
      <dl>
        <dt>Median residential sale price</dt>
        <dd>{{ dollars(recent.median_price) }}</dd>
        <dt>Median price per square foot</dt>
        <dd>
          {{ dollars(recent.median_ppsf) }} · {{ recent.area_sample }} sales
          with measured area
        </dd>
        <template v-for="item in changes" :key="item.years">
          <dt>{{ item.years }}-year median price change (same quarter)</dt>
          <dd :class="item.tone">{{ item.label }}</dd>
        </template>
        <dt>Allegheny County median, same quarter</dt>
        <dd>
          {{
            dollars(
              county?.find((q) => q.sale_quarter === recent?.sale_quarter)
                ?.median_price ?? null,
            )
          }}
        </dd>
        <dt>Residential sales</dt>
        <dd>
          {{ recent.transactions }} across {{ recent.properties_sold }} parcels
        </dd>
      </dl>
      <details open>
        <summary>Quarterly median sale price</summary>
        <table>
          <tbody>
            <tr v-for="q in trend" :key="q.sale_quarter">
              <th scope="row">{{ q.sale_quarter }}</th>
              <td>
                <meter
                  min="0"
                  :max="ceiling"
                  :value="Number(q.median_price)"
                  :aria-label="dollars(q.median_price)"
                />
              </td>
              <td>{{ dollars(q.median_price) }}</td>
            </tr>
          </tbody>
        </table>
      </details>
      <p>
        Reported sale prices are nominal. The mix of properties sold can change
        each quarter. Quarters with fewer than five sales are omitted.
      </p>
    </template>
    <section v-if="annual" class="annual-market">
      <h3>Annual market activity</h3>
      <p>
        {{ annual.window_months }} months ending {{ annual.reporting_end }} ·
        {{
          annual.rolling_level === "municipality"
            ? "Municipality fallback"
            : annual.rolling_level
        }}
        {{ annual.rolling_area_id }} · Refreshed
        {{ annual.refreshed_at.slice(0, 10) }}
      </p>
      <dl>
        <dt>Market Activity Score</dt>
        <dd>
          {{ annual.activity_score ?? "Insufficient Data" }} ·
          {{ annual.activity_class }}
        </dd>
        <dt>Data confidence</dt>
        <dd>{{ annual.data_confidence }}</dd>
        <dt>Residential turnover</dt>
        <dd>
          {{
            annual.residential_turnover == null
              ? "Insufficient Data"
              : Number(annual.residential_turnover).toFixed(2) + "%"
          }}
        </dd>
        <dt>Latest residential inventory</dt>
        <dd>
          {{ annual.latest_inventory?.toLocaleString() ?? "Unavailable" }} ·
          {{ annual.latest_inventory_observed }}
        </dd>
        <dt>Inventory basis and method</dt>
        <dd>
          {{ annual.inventory_status }} · {{ annual.score_version }} ·
          {{ annual.inventory_source }}
        </dd>
        <dt>Period inventory</dt>
        <dd>
          {{
            annual.residential_inventory?.toLocaleString() ??
            "No contemporaneous observation"
          }}
          {{ annual.inventory_observed }}
        </dd>
        <dt>Eligible sales</dt>
        <dd>
          {{ annual.rolling_transactions }} · median
          {{ dollars(annual.rolling_median_price) }}
        </dd>
        <dt>Upcoming advertised listings at refresh</dt>
        <dd>{{ annual.active_listings }}</dd>
      </dl>
    </section>
    <p v-else-if="annualError">Annual market data unavailable.</p>
    <details>
      <summary>How is this score calculated?</summary>
      <p>
        The descriptive score ranks annual residential turnover against areas of
        the same geographic level. Turnover counts distinct parcels sold
        relative to a full residential inventory observed within 92 days before
        period end. A score requires at least 20 sold parcels, 100 inventory
        parcels and five qualifying peers. Estimated dashboard turnover may use
        a later county inventory within 90 days. This retrospective estimate was
        unavailable at period end. Missing inventory leaves the score
        unavailable. Confidence describes the evidence for the annual
        statistics. Neither measure estimates buyer demand or future returns.
      </p>
    </details>
  </section>
</template>
<style scoped>
.neighborhood dt {
  color: var(--muted);
  font-size: 13px;
  margin-top: 10px;
}
.neighborhood dd {
  font-variant-numeric: tabular-nums;
  font-weight: 600;
}
.neighborhood .gain {
  color: var(--success);
}
.neighborhood .decline {
  color: var(--danger);
}
.neighborhood details,
.annual-market {
  margin-top: 16px;
}
.neighborhood summary {
  font-weight: 600;
  color: var(--link);
}
.neighborhood table {
  margin-top: 8px;
}
</style>
