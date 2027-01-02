<script setup lang="ts">
import { auctionStatus } from "~~/shared/auction";
import { benchmarkMoney, reason } from "~~/shared/format";
import { paths } from "~~/shared/research";
import type {
  Detail,
  Deed,
  Assessment,
  Comparable,
  Marker,
} from "~~/shared/types";
import {
  caseMoney,
  prettyDate,
  quantity,
  readable,
  money,
  propertyPath,
  archivePath,
} from "~~/shared/format";
import {
  Bookmark,
  ExternalLink,
  FileText,
  MapPin,
  ArrowLeft,
  CalendarDays,
} from "lucide-vue-next";
const { item } = defineProps<{ item: Detail }>();
const { contains, toggle } = useFavorites();
const api = useRequestFetch();
const lastSearch = useState("last-property-search", () => "/sheriff-sales");
const path = "/api/v1/properties/" + item.property_id;
const { data: history, error: historyError } = await useAsyncData(
  "history-" + item.listing_id,
  async (_app, { signal }) => {
    if (!item.property_id)
      return { deeds: [], assessments: [], auctions: [], comps: [] };
    const [deeds, assessments, auctions, comps] = await Promise.all([
      api<Deed[]>(path + "/transactions", { signal }),
      api<Assessment[]>(path + "/assessments", { signal }),
      api<Detail[]>(path + "/auctions", { signal }),
      api<Comparable[]>(path + "/comparables", { signal }),
    ]);
    return { deeds, assessments, auctions, comps };
  },
);
const legalFacts = computed(() => ({
  "Sale type": readable(item.sale_type?.replaceAll("_", " ")),
  "Published sale type": item.sale_type_original,
  "Original auction date":
    item.original_auction_date && prettyDate(item.original_auction_date),
  "Law firm": item.law_firm,
  "Legal category": item.foreclosure_category,
  "Original notice wording": item.sale_status_original,
  Plaintiffs: item.plaintiffs?.join(" · "),
  Defendants: item.defendants?.join(" · "),
  "Plaintiff attorney or firm": item.attorneys?.join(" · "),
  Tracts: item.number_of_tracts,
  "Auction outcome (source wording)": item.auction_outcome,
  "Winning bidder class": item.bidder_class,
  "Marked boxes": item.official_flags?.join(", "),
  "Source page":
    item.source_end_page_number &&
    item.source_page_number !== item.source_end_page_number
      ? [item.source_page_number, item.source_end_page_number].join("–")
      : item.source_page_number,
  Printed: item.printed_on && prettyDate(item.printed_on),
  ...(item.result_page
    ? {
        "Results page": item.result_page,
        "Result boxes": item.result_flags?.join(", "),
        "Results printed":
          item.result_printed_on && prettyDate(item.result_printed_on),
      }
    : {}),
}));
const characteristics = computed(() =>
  Object.entries({
    "Property class": item.property_type,
    "Property use": item.property_use,
    Bedrooms: item.bedrooms,
    "Full baths": item.full_bathrooms,
    "Half baths": item.half_bathrooms,
    "Living area":
      item.living_area != null ? quantity(item.living_area, "sq ft") : null,
    "Lot area": item.lot_area != null ? quantity(item.lot_area, "sq ft") : null,
    "Year built": item.year_built,
    Stories: item.stories,
    "Building style": item.style,
    Exterior: item.exterior_finish,
    "Heating and cooling": item.hvac,
    Basement: item.basement_type,
    "Basement garage spaces": item.garage_spaces,
    Condition: item.condition,
    "School district": item.school_district,
  }).filter(([, v]) => v != null),
);
const point = computed<Marker[]>(() =>
  item.latitude != null && item.longitude != null
    ? [{ ...item, latitude: item.latitude, longitude: item.longitude }]
    : [],
);
const entries = computed(() =>
  history.value?.auctions.length ? history.value.auctions : [item],
);
</script>
<template>
  <div class="report shell">
    <nav class="crumb" aria-label="Breadcrumb">
      <NuxtLink :to="lastSearch"
        ><ArrowLeft :size="14" />Property search</NuxtLink
      ><span>/</span
      ><NuxtLink :to="archivePath(item.auction_date)">{{
        prettyDate(item.auction_date, true)
      }}</NuxtLink>
    </nav>
    <div class="report-heading">
      <div>
        <p class="location-line">
          <MapPin :size="15" />{{ readable(item.municipality) }} · Allegheny
          County
        </p>
        <h1>{{ readable(item.address) || "Address unavailable" }}</h1>
        <p>
          Pennsylvania {{ item.zip_code }}
          <span v-if="item.county_parid">
            · Parcel {{ item.county_parid }} ·
            <a :href="paths.liens" target="_blank" rel="noopener noreferrer"
              >How to check for liens ↗</a
            ></span
          >
        </p>
      </div>
      <button
        class="filter"
        :aria-pressed="contains(item)"
        @click="toggle(item)"
      >
        <Bookmark :size="16" />{{ contains(item) ? "Saved" : "Save property" }}
      </button>
    </div>
    <div class="report-layout">
      <div>
        <section class="report-section">
          <h2>Sheriff Sale &amp; Legal Information</h2>
          <p class="case-line">
            <strong>{{ item.case_caption || "Caption unavailable" }}</strong>
          </p>
          <p>
            Party roles come from the sheriff’s notice. Defendant status does
            not establish ownership. Bids and prices cover the entire case.
          </p>
          <p class="overline">
            <CalendarDays :size="22" />{{ prettyDate(item.auction_date) }}
          </p>
          <dl class="facts-grid">
            <div
              v-for="(value, label) in legalFacts"
              :key="label"
              class="case-line"
            >
              <dt>{{ label }}</dt>
              <dd>{{ value === 0 ? 0 : value || "Unavailable" }}</dd>
              <dd v-if="label === 'Sale type'">
                <a :href="paths.types" target="_blank" rel="noopener noreferrer"
                  >Understand this foreclosure type ↗</a
                >
              </dd>
            </div>
            <div>
              <dt>Source document</dt>
              <dd>
                {{
                  item.document_type === "LISTINGS"
                    ? "Advertisement"
                    : "Published results"
                }}
              </dd>
            </div>
            <div>
              <dt>Reported status</dt>
              <dd>{{ auctionStatus(item.status).label }}</dd>
              <dd>
                <a
                  :href="paths.start + '#sale-status'"
                  target="_blank"
                  rel="noopener noreferrer"
                  >What does this status mean? ↗</a
                >
              </dd>
            </div>
            <div>
              <dt>Sale number</dt>
              <dd class="official-id">{{ item.sale_number }}</dd>
            </div>
            <div>
              <dt>Court docket</dt>
              <dd class="official-id">{{ item.case_number }}</dd>
              <dd>
                <a :href="paths.court" target="_blank" rel="noopener noreferrer"
                  >How to research this case ↗</a
                >
              </dd>
            </div>
            <div v-if="item.continued_to">
              <dt>Reported continuation</dt>
              <dd>{{ prettyDate(item.continued_to) }}</dd>
            </div>
            <div v-if="item.published_at">
              <dt>Document publication</dt>
              <dd>{{ prettyDate(item.published_at) }}</dd>
            </div>
            <div v-if="item.cost_and_tax_bid != null">
              <dt>Case cost and tax bid</dt>
              <dd>{{ caseMoney(item.cost_and_tax_bid) }}</dd>
              <dd>
                <a :href="paths.bid" target="_blank" rel="noopener noreferrer"
                  >Why the final sale price may be higher ↗</a
                >
              </dd>
            </div>
            <div v-if="item.result_price != null">
              <dt>Reported case sale price</dt>
              <dd>{{ caseMoney(item.result_price) }}</dd>
            </div>
          </dl>
          <h3>Comments and remarks</h3>
          <p class="case-line">{{ item.comments || "Unavailable" }}</p>
          <p v-if="item.result_comments" class="case-line">
            <strong>Subsequent result</strong> · {{ item.result_comments }}
          </p>
          <p v-if="item.parcel_ids.length">
            Reported parcels · {{ item.parcel_ids.join(", ") }}
          </p>
          <p v-if="!item.property_id" class="warning">
            County parcel details could not be verified for this occurrence.
            Assessment and deed information is withheld.
          </p>
          <a v-if="item.source_url" class="source-link" :href="item.source_url"
            ><FileText :size="16" />Official
            {{
              item.document_type === "LISTINGS" ? "advertisement" : "results"
            }}
            <ExternalLink :size="14"
          /></a>
          <a
            v-if="item.outcome_url"
            class="source-link"
            :href="item.outcome_url"
            >Subsequent official result <ExternalLink :size="14"
          /></a>
        </section>
        <section v-if="characteristics.length" class="report-section">
          <h2>Property characteristics</h2>
          <p>County assessment observed {{ prettyDate(item.assessed_on) }}.</p>
          <dl class="facts-grid">
            <div v-for="[label, v] in characteristics" :key="label">
              <dt>{{ label }}</dt>
              <dd>{{ v }}</dd>
            </div>
          </dl>
        </section>
        <PropertyResearch :item="item" />
        <section class="report-section">
          <h2>Auction history</h2>
          <p v-if="historyError" class="warning">
            Linked histories are temporarily unavailable.
          </p>
          <ol class="timeline">
            <li v-for="a in entries" :key="a.listing_id">
              <div>
                <strong>{{ prettyDate(a.auction_date) }}</strong><span
                  >{{
                    a.document_type === "LISTINGS" ? "Advertisement" : "Results"
                  }}
                  · {{ auctionStatus(a.status).label }}</span
                ><span v-if="a.outcome_url"
                  >Originally {{ auctionStatus(a.source_status).label }}</span
                >
              </div>
              <NuxtLink :to="'/listing/' + a.listing_id"
                >View record →</NuxtLink
              >
            </li>
          </ol>
        </section>
        <section v-if="history?.assessments.length" class="report-section">
          <h2>Assessment history</h2>
          <table>
            <thead>
              <tr>
                <th>Observed</th>
                <th>Land</th>
                <th>Building</th>
                <th>Total</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="a in history.assessments" :key="a.observed_on">
                <td>{{ prettyDate(a.observed_on) }}</td>
                <td>{{ money(a.land) }}</td>
                <td>{{ money(a.building) }}</td>
                <td>{{ money(a.total) }}</td>
              </tr>
            </tbody>
          </table>
        </section>
        <section v-if="history?.deeds.length" class="report-section">
          <h2>Recorded transfers</h2>
          <p>
            Nominal deed consideration. Market eligibility follows the
            county-source classification in the pipeline. Shared deed prices are
            withheld.
          </p>
          <LazyPriceHistory :deeds="history.deeds" />
          <table>
            <thead>
              <tr>
                <th>Transfer date</th>
                <th>Price</th>
                <th>Market classification</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="d in history.deeds" :key="d.transaction_id">
                <td>{{ prettyDate(d.sale_date) }}</td>
                <td>{{ money(d.price) }}</td>
                <td>{{ readable(d.eligibility) || "Unclassified" }}</td>
              </tr>
            </tbody>
          </table>
        </section>
        <section v-if="history?.comps.length" class="report-section">
          <h2>Comparable recorded sales</h2>
          <p>
            Other published parcels in the same municipality and property use,
            within 20% of the subject’s current assessed living area. Deeds were
            market-eligible within two years before this property’s latest
            auction. Later assessment changes may affect similarity.
          </p>
          <ul>
            <li v-for="c in history.comps" :key="c.property_id">
              <NuxtLink :to="propertyPath({ ...c, listing_id: 0 })">{{
                readable(c.address)
              }}</NuxtLink>
              · {{ quantity(c.living_area, "sq ft") }} ·
              {{ prettyDate(c.sale_date) }} · {{ money(c.price) }}
            </li>
          </ul>
        </section>
      </div>
      <aside>
        <section class="value-box">
          <p class="overline">
            {{
              item.estimate_channel === "experimental"
                ? "Experimental market price estimate"
                : "Valuation"
            }}
          </p>
          <h2>
            {{
              item.estimate != null
                ? item.estimate_channel === "experimental"
                  ? item.evidence_quality
                    ? money(item.estimate)
                    : benchmarkMoney(item.estimate)
                  : money(item.estimate)
                : "Market value estimate unavailable"
            }}
          </h2>
          <template v-if="item.evidence_quality && item.estimate != null">
            <p>
              Experimental model-derived range {{ money(item.lower_bound) }} –
              {{ money(item.upper_bound) }}
            </p>
            <AvmEvidence :item="item" />
          </template>
          <template v-else-if="item.estimate_channel === 'experimental'">
            <p>
              {{ item.price_basis }} dollars · retrospective ordinary
              residential market sale
            </p>
            <p v-if="item.lower_bound != null">
              Historical error range {{ money(item.lower_bound) }} –
              {{ money(item.upper_bound) }}
            </p>
            <p v-else>{{ reason(item.range_reason) }}</p>
            <p>
              {{
                quantity(item.living_area, "sq ft", "finished") ||
                "Living area unavailable"
              }}
              · assessment {{ prettyDate(item.assessed_on) }} · calculated
              {{ prettyDate(item.valued_at) }} · {{ item.model_version }}
            </p>
            <p v-if="item.model_version === 'countywide_ols_fhfa_2026q3_v1'">
              On 286 sheriff-linked sales the mean overestimate was $82,343 and
              mean absolute error was $122,201. The range uses errors on other
              sheriff-linked parcels. Location, condition, renovations and
              occupancy are absent from the equation.
            </p> </template
          ><template v-else-if="item.estimate != null"
            ><p>
              Prediction interval {{ money(item.lower_bound) }} –
              {{ money(item.upper_bound) }} · {{ Number(item.coverage) * 100 }}%
              coverage
            </p>
            <p>
              {{ item.methodology }} · {{ item.model_version }} ·
              {{ prettyDate(item.valued_at) }}
            </p>
            <p>{{ item.quality }} · {{ item.data_quality }}</p></template
          >
          <p v-else>
            {{ reason(item.estimate_reason) }}
          </p>
          <NuxtLink to="/valuation-methodology"
            >Valuation methodology →</NuxtLink
          >
          <hr />
          <small>County assessed value</small
          ><strong>{{ money(item.assessed_value) }}</strong
          ><small v-if="item.assessed_on"
            >Observed {{ prettyDate(item.assessed_on) }}</small
          >
        </section>
        <NeighborhoodMarket :listing-id="item.listing_id" />
        <section v-if="point.length" class="report-section">
          <h2>Parcel location</h2>
          <div class="detail-map">
            <ClientOnly><LazyCountyMap :points="point" detail /></ClientOnly>
          </div>
          <p>
            {{ item.accuracy }} ·
            {{ prettyDate(item.coordinate_vintage, true) }} ·
            <a :href="item.coordinate_source || undefined">WPRDC source</a>
          </p>
        </section>
        <section class="report-section">
          <h2>Sources and limitations</h2>
          <p>
            Record updated {{ prettyDate(item.updated_at) }}. Auction status
            reflects the cited record. Verify current terms and availability
            with the Sheriff’s Office.
          </p>
          <NuxtLink to="/data-sources">About these records →</NuxtLink>
        </section>
      </aside>
    </div>
    <AdSlot />
  </div>
</template>
