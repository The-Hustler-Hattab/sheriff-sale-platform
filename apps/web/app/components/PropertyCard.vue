<script setup lang="ts">
import {
  Bookmark,
  BedDouble,
  Bath,
  Ruler,
  ArrowUpRight,
  MapPin,
} from "lucide-vue-next";
import { auctionStatus } from "~~/shared/auction";
import { benchmarkMoney, reason } from "~~/shared/format";
import type { Card } from "~~/shared/types";
import {
  caseMoney,
  propertyPath,
  prettyDate,
  quantity,
  money,
  readable,
} from "~~/shared/format";
defineProps<{ item: Card; active?: boolean }>();
const { toggle, contains } = useFavorites();
</script>
<template>
  <article
    class="property-card"
    :class="{ selected: active }"
    :id="'record-' + item.listing_id"
  >
    <div class="card-top">
      <span
        class="status"
        :class="auctionStatus(item.status).tone"
        :title="auctionStatus(item.status).description"
        ><i />{{ auctionStatus(item.status).label }}</span
      ><span class="card-date">{{ prettyDate(item.auction_date) }}</span
      ><button
        class="icon save"
        :aria-label="contains(item) ? 'Remove saved property' : 'Save property'"
        :aria-pressed="contains(item)"
        @click="toggle(item)"
      >
        <Bookmark :size="17" :fill="contains(item) ? 'currentColor' : 'none'" />
      </button>
    </div>
    <h3>
      <NuxtLink :to="propertyPath(item)"
        >{{ readable(item.address) || "Address unavailable" }}
        <ArrowUpRight :size="16"
      /></NuxtLink>
    </h3>
    <p class="case-line">
      {{ readable(item.sale_type?.replaceAll("_", " ")) || "Type unavailable" }}
      ·
      <NuxtLink :to="'/listing/' + item.listing_id"
        >Case {{ item.case_number }}</NuxtLink
      >
      <span v-if="item.cost_and_tax_bid != null">
        · Case cost &amp; tax bid {{ caseMoney(item.cost_and_tax_bid) }}</span
      >
    </p>
    <p class="place">
      <MapPin :size="14" />{{
        [readable(item.municipality), "PA", item.zip_code]
          .filter(Boolean)
          .join(" · ")
      }}
    </p>
    <div
      v-if="
        item.bedrooms != null ||
        item.bathrooms != null ||
        item.living_area != null
      "
      class="facts"
    >
      <span v-if="item.bedrooms != null"
        ><BedDouble /> {{ quantity(item.bedrooms, "bed") }}</span
      ><span v-if="item.bathrooms != null"
        ><Bath /> {{ quantity(item.bathrooms, "bath") }}</span
      ><span v-if="item.living_area != null"
        ><Ruler /> {{ quantity(item.living_area, "sq ft") }}</span
      >
    </div>
    <div class="card-value">
      <div>
        <small>{{
          item.estimate_channel === "experimental"
            ? item.evidence_quality
              ? "Experimental market value"
              : "Experimental benchmark · " + item.price_basis + " dollars"
            : item.estimate != null
              ? "Estimated market value"
              : "County assessed value"
        }}</small><strong>{{
          item.estimate_channel === "experimental"
            ? item.evidence_quality
              ? money(item.estimate)
              : benchmarkMoney(item.estimate)
            : money(item.estimate ?? item.assessed_value)
        }}</strong>
      </div>
      <span>{{
        readable(item.property_use) ||
        (item.property_id ? "County parcel" : "Parcel match unverified")
      }}</span>
    </div>
    <small v-if="item.lower_bound != null" class="muted"
      >{{
        item.estimate_channel === "experimental"
          ? item.evidence_quality
            ? "Experimental range"
            : "Historical error range"
          : "Estimate range"
      }}
      {{ money(item.lower_bound) }} – {{ money(item.upper_bound) }}</small
    >
    <small v-if="item.estimate_reason || item.range_reason" class="muted">{{
      reason(item.estimate_reason || item.range_reason)
    }}</small><small
      v-if="item.estimate_channel === 'experimental'"
      class="muted"
    >
      ·
      <NuxtLink to="/valuation-methodology"
        >How to interpret this estimate</NuxtLink
      ></small
    >
    <AvmEvidence :item="item" />
    <ResearchMenu :listing-id="item.listing_id" />
  </article>
</template>
