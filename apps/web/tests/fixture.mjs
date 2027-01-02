// Synthetic publication, bound to localhost only for the Playwright suite.
import { createServer } from "node:http";
const make = (id, month) => ({
  listing_id: id,
  property_id: id === 1 ? 101 : null,
  address: "Synthetic " + id + " Lane",
  municipality: "Fixture Borough",
  zip_code: "15201",
  auction_date: month + "-04",
  status: "ACTIVE",
  document_type: "LISTINGS",
  bedrooms: id === 1 ? 3 : null,
  bathrooms: id === 1 ? "2" : null,
  living_area: null,
  assessed_value: null,
  estimate: null,
  lower_bound: null,
  upper_bound: null,
  property_use: null,
  property_type: null,
  latitude: id === 1 ? 40.444 : null,
  longitude: id === 1 ? -79.999 : null,
  research_address: "1 Synthetic Lane, PA 15201",
  research_parcel_id: "0000A00000000001",
  research_links: [
    {
      provider: "google_maps",
      category: "Maps and imagery",
      label: "View on Google Maps",
      url: "https://www.google.com/maps/search/?api=1&query=40.444%2C-79.999",
      link_type: "coordinate",
      available: true,
      verified: false,
      note: "Parcel centroid.",
    },
  ],
  parcel_ids: [],
  sale_number: "TEST",
  case_number: "TEST",
  case_caption: "Example Bank vs. Example Trust",
  sale_type: "TAX_LIEN",
  plaintiffs: ["Example Bank"],
  defendants: ["Example Trust"],
  attorneys: ["Legal Partners"],
  comments: "Published remarks",

  updated_at: "2026-01-01T00:00:00Z",
});
const records = [
  {
    ...make(1, "2097-01"),
    property_use: "SINGLE FAMILY",
    sale_type_original: "TAX LIEN",
  },
  {
    ...make(2, "2097-01"),
    bedrooms: 1,
    bathrooms: "1",
    living_area: "1436",
    municipality: "Other Borough",
  },
  { ...make(3, "2001-12"), status: "COMPLETED" },
  {
    ...make(4, "2097-01"),
    status: "POSTPONED",
    bedrooms: 4,
    bathrooms: "1.5",
    latitude: 40.444,
    longitude: -79.999,
  },
];
createServer((req, res) => {
  const { pathname, searchParams: q } = new URL(req.url, "http://localhost");
  const path = pathname.replace("/api/v1", "");
  if (path === "/listings/901") {
    res.setHeader("Content-Type", "application/json");
    res.end(
      JSON.stringify({
        ...make(901, "2026-12"),
        estimate: 200000,
        estimate_channel: "experimental",
        model_version: "fixture-two",
        price_basis: "fixture-two basis",
        range_reason: "insufficient_reference_parcels",
        assessed_on: "2026-11-30",
        valued_at: "2026-12-19T12:00:00Z",
        living_area: "1500",
      }),
    );
    return;
  }
  if (q.get("q") === "fixture-service-error") {
    res.writeHead(503, { "Content-Type": "application/json" });
    res.end(JSON.stringify({ detail: "Synthetic outage" }));
    return;
  }
  let data;
  const matches = records.filter(
    (p) =>
      (q.get("month") === "all" ||
        p.auction_date.startsWith(q.get("month") || "2097-01")) &&
      (!q.has("municipality") || p.municipality === q.get("municipality")) &&
      (!q.has("use") || p.property_use === q.get("use")) &&
      (!q.has("saleType") || p.sale_type_original === q.get("saleType")) &&
      (!q.has("bedsMax") || Number(p.bedrooms) <= Number(q.get("bedsMax"))) &&
      (!q.has("bedsMin") || Number(p.bedrooms) >= Number(q.get("bedsMin"))) &&
      (!q.has("bathsMin") ||
        Number(p.bathrooms) >= Number(q.get("bathsMin"))) &&
      p.address.toLowerCase().includes((q.get("q") || "").toLowerCase()),
  );
  const list = matches.filter(
    (p) =>
      !q.has("status") ||
      q.get("status") === "all" ||
      p.status === q.get("status"),
  );
  const limit = Number(q.get("limit") || 24),
    page = Number(q.get("page") || 1);
  if (path === "/auctions")
    data = ["2097-01", "2001-12"].map((m) => ({
      auction_date: m + "-04",
      advertised: true,
      count: m === "2097-01" ? 3 : 1,
    }));
  else if (path === "/municipalities")
    data = [
      {
        name: q.get("kind") === "zip_code" ? "15201" : "Fixture Borough",
        count: 3,
      },
    ];
  else if (path === "/rolling-periods") data = ["2026-09-30", "2020-12-31"];
  else if (
    path.startsWith("/rolling-market/") ||
    path.endsWith("/rolling-market")
  ) {
    const historical = q.get("end") === "2020-12-31";
    data = [
      {
        rolling_area_id: "68",
        rolling_level: "neighborhood",
        reporting_end: historical ? "2020-12-31" : "2026-09-30",
        refreshed_at: "2026-12-21T00:00:00Z",
        window_months: 12,
        rolling_transactions: 28,
        inventory_status: "Observed",
        score_version: "v1",
        inventory_source: "Synthetic inventory",
        latest_inventory: 1250,
        latest_inventory_observed: "2026-09-30",
        active_listings: 2,
        rolling_median_price: "215000",
        activity_score: historical ? 6 : null,
        residential_turnover: historical ? 2.5 : null,
        data_confidence: historical ? "Moderate" : "Limited",
        activity_class: historical ? "Moderate Activity" : "Insufficient Data",
      },
    ];
  } else if (path === "/market-overlay/municipality")
    data = [
      "4200361000",
      "4200345900",
      "4200350784",
      "4200359032",
      "4200361536",
    ].map((area_id, i) => ({
      area_id,
      sale_quarter: "2025Q4",
      median_price: String([215000, 110000, 430000, 65000, 310000][i]),
      transactions: 10 * (i + 1),
      median_ppsf: "170",
      change_1y: String(i * 12 - 16),
      change_3y: "14",
      change_5y: "20",
    }));
  else if (path.endsWith("/market") || path.startsWith("/market-overlay/"))
    data = [215000, 184000, 200000, 180000, 160000].map((price, i) => ({
      area_name: "Fixture neighborhood",
      geography: "neighborhood",
      area_id: "68",
      sale_quarter: i === 4 ? "2024Q4" : "2025Q" + (4 - i),
      transactions: 28,
      properties_sold: 27,
      area_sample: 23,
      median_price: String(price),
      median_ppsf: "180",
    }));
  else if (path === "/filters")
    data = {
      status: ["ACTIVE", "POSTPONED", "COMPLETED"],
      municipality: ["Fixture Borough", "Other Borough"],
      use: ["SINGLE FAMILY"],
      saleType: ["TAX LIEN"],
    };
  else if (path === "/listings/count") data = list.length;
  else if (path === "/listings")
    data = {
      items: list.slice((page - 1) * limit, page * limit),
      total: list.length,
      page,
      limit,
      latest_record_update: matches[0]?.updated_at ?? null,
      status_counts: Object.fromEntries(
        Object.entries(Object.groupBy(matches, (p) => p.status)).map(
          ([key, values]) => [key, values.length],
        ),
      ),
    };
  else if (path === "/map/properties")
    data = { items: list.filter((p) => p.latitude), truncated: false };
  else if (path === "/properties/101") data = records[0];
  else if (path === "/properties/101/transactions")
    data = [215000, 181500, 154000].map((price, index) => ({
      transaction_id: index + 1,
      sale_date: 2025 - index * 4 + "-05-14",
      eligibility: "ELIGIBLE",
      price,
    }));
  else if (path.startsWith("/properties/101/")) data = [];
  else if (path.startsWith("/listings/"))
    data = records.find((p) => p.listing_id === Number(path.split("/").pop()));
  else data = [];
  res.setHeader("Content-Type", "application/json");
  res.end(JSON.stringify(data));
}).listen(Number(process.env.MARKET_TEST_API_PORT || 8174), "127.0.0.1");
