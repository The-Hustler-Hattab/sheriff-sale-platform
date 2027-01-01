<script setup lang="ts">
import {
  ExternalLink,
  Copy,
  Share2,
  Clipboard,
  MapPin,
  Landmark,
  House,
  Search,
} from "lucide-vue-next";
import type { Detail } from "~~/shared/types";
import { paths, resources } from "~~/shared/research";
const props = defineProps<{ item: Detail; compact?: boolean }>();
const parcels = computed(() =>
  props.item.parcel_ids.length
    ? props.item.parcel_ids
    : [props.item.research_parcel_id || props.item.county_parid].filter(
        (v): v is string => !!v,
      ),
);
const scope = computed(() =>
  props.item.property_id
    ? "property-" + props.item.property_id
    : "listing-" + props.item.listing_id,
);
const groups = computed(() =>
  Array.from(
    new Set(
      props.item.research_links
        ?.filter((link) => !props.compact || link.available)
        .map((link) => link.category),
    ),
  ),
);
const icons: Record<string, typeof House> = {
  "Real estate websites": House,
  "Maps and imagery": MapPin,
  "Official records": Landmark,
  "Additional tools": Search,
};
const status = ref(""),
  manual = ref(""),
  field = ref<HTMLInputElement>();
const kindNames: Record<string, string> = {
  direct_property: "Verified record",
  provider_homepage: "Homepage search",
  coordinate: "Parcel centroid",
  address_search: "Address search",
  parcel_search: "Parcel search",
  source_document: "Official PDF",
};
function pageUrl() {
  return props.compact
    ? new URL("/listing/" + props.item.listing_id, window.location.origin).href
    : window.location.origin + window.location.pathname;
}
async function copy(text: string | null | undefined, message: string) {
  if (!text) return;
  manual.value = "";
  try {
    await navigator.clipboard.writeText(text);
    status.value = message;
  } catch {
    manual.value = text;
    status.value = "Select and copy the text below.";
    await nextTick();
    field.value?.focus();
    field.value?.select();
  }
}
async function share() {
  if (navigator.share) {
    try {
      await navigator.share({
        title: props.item.address || "Sheriff sale property",
        url: pageUrl(),
      });
      status.value = "Shared";
      return;
    } catch (e) {
      if (e instanceof Error && e.name === "AbortError") return;
    }
  }
  await copy(pageUrl(), "Property link copied");
}
</script>
<template>
  <section
    :class="['research-panel', compact ? 'compact-research' : 'report-section']"
    aria-label="Property research"
  >
    <template v-if="!compact"
      ><h2>Research This Property</h2>
      <p>
        Use the address or parcel ID to compare independent records. External
        sites may show different or outdated information.
      </p></template
    >
    <div class="research-tools">
      <button
        v-if="item.research_address"
        type="button"
        @click="copy(item.research_address, 'Address copied')"
      >
        <Copy :size="15" />Copy address
      </button>
      <button
        v-if="item.case_number"
        type="button"
        @click="copy(item.case_number, 'Case number copied')"
      >
        <Copy :size="15" />Copy case number
      </button>
      <button
        v-for="parcel in parcels"
        :key="parcel"
        type="button"
        @click="copy(parcel, 'Parcel ID copied')"
      >
        <Clipboard :size="15" />Copy parcel ID
        {{ parcels.length > 1 ? parcel : "" }}
      </button>
      <button
        v-if="!compact"
        type="button"
        @click="copy(pageUrl(), 'Property link copied')"
      >
        <Copy :size="15" />Copy property link
      </button>
      <button v-if="!compact" type="button" @click="share">
        <Share2 :size="15" />Share property
      </button>
    </div>
    <p v-if="!compact && item.research_address" class="research-address">
      {{ item.research_address
      }}<span v-if="item.research_parcel_id">
        · {{ item.research_parcel_id }}</span
      >
    </p>
    <span aria-live="polite">{{ status }}</span><input
      v-if="manual"
      ref="field"
      readonly
      :value="manual"
      aria-label="Text to copy"
    />
    <div class="research-group">
      <h3><Landmark :size="16" />Records and guides</h3>
      <p>Open a new tab and enter the copied number manually.</p>
      <div class="research-grid">
        <a
          v-for="[url, label] in [
            [resources.court[2], 'Search court records'],
            [resources.property[2], 'County parcel search'],
            [paths.court, 'How to research this case'],
            [paths.liens, 'How to check for liens'],
            [
              paths.checklist + '?scope=' + scope + '#property-checklist',
              'Due diligence checklist',
            ],
            [paths.bid + '#maximum-bid-calculator', 'Maximum bid calculator'],
          ]"
          :key="url"
          :href="url"
          target="_blank"
          rel="noopener noreferrer"
          >{{ label }}<ExternalLink :size="15"
        /></a>
      </div>
    </div>
    <div v-for="group in groups" :key="group" class="research-group">
      <h3><component :is="icons[group]" :size="16" />{{ group }}</h3>
      <div class="research-grid">
        <template
          v-for="link in item.research_links?.filter(
            (l) => l.category === group,
          )"
          :key="link.provider"
        >
          <a
            v-if="link.url"
            :href="link.url"
            target="_blank"
            rel="noopener noreferrer external"
            :title="link.note"
          >
            <span
              >{{ link.label
              }}<small
                >{{ kindNames[link.link_type]
                }}{{
                  group === "Real estate websites" && !link.verified
                    ? " via Google"
                    : ""
                }}</small
              ></span
            ><ExternalLink :size="15" aria-hidden="true" />
          </a>
          <div v-else-if="!compact" class="research-unavailable">
            <span
              >{{ link.label }}<small>{{ link.note }}</small></span
            >
          </div>
        </template>
      </div>
    </div>
    <p v-if="!compact" class="research-footnote">
      Street View and satellite imagery may show a neighboring building. A
      centroid marks an approximate location. Use the county layer for parcel
      boundaries and FEMA for flood maps.
    </p>
  </section>
</template>
