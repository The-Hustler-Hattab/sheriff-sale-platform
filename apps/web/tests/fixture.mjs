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
  updated_at: "2026-01-01T00:00:00Z",
});
const records = [make(1, "2027-01"), make(2, "2027-01"), make(3, "2026-12")];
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
  const list = records.filter(
    (p) =>
      (q.get("month") === "all" ||
        p.auction_date.startsWith(q.get("month") || "2027-01")) &&
      (!q.has("bedsMin") || Number(p.bedrooms) >= Number(q.get("bedsMin"))) &&
      (!q.has("bathsMin") ||
        Number(p.bathrooms) >= Number(q.get("bathsMin"))) &&
      p.address.toLowerCase().includes((q.get("q") || "").toLowerCase()),
  );
  if (path === "/auctions")
    data = ["2027-01", "2026-12"].map((m) => ({
      auction_date: m + "-04",
      advertised: true,
      count: m === "2027-01" ? 2 : 1,
    }));
  else if (path === "/filters") data = { status: ["ACTIVE"] };
  else if (path === "/listings")
    data = { items: list, total: list.length, page: 1, limit: 24 };
  else if (path === "/map/properties")
    data = { items: list.filter((p) => p.latitude), truncated: false };
  else if (path === "/properties/101") data = records[0];
  else if (path.startsWith("/properties/101/")) data = [];
  else if (path.startsWith("/listings/"))
    data = records.find((p) => p.listing_id === Number(path.split("/").pop()));
  else data = [];
  res.setHeader("Content-Type", "application/json");
  res.end(JSON.stringify(data));
}).listen(8174, "127.0.0.1");
