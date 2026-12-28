import type { Card } from "./types";
export const readable = (s: string | null | undefined) =>
  s
    ?.trim()
    .toLowerCase()
    .replace(/\b[a-z]/g, (c) => c.toUpperCase()) || "";
export const prettyDate = (s: string | null | undefined, monthOnly = false) =>
  s
    ? new Intl.DateTimeFormat("en-US", {
        month: monthOnly ? "long" : "short",
        ...(monthOnly ? {} : { day: "numeric" as const }),
        year: "numeric",
        timeZone: "UTC",
      }).format(new Date(s.slice(0, 10) + "T12:00:00Z"))
    : "Unknown";
export const caseMoney = (amount: string) =>
  new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" }).format(
    Number(amount),
  );
export const money = (s: string | number | null | undefined) =>
  s == null
    ? "Unavailable"
    : new Intl.NumberFormat("en-US", {
        style: "currency",
        currency: "USD",
        maximumFractionDigits: 0,
      }).format(Number(s));
export const slug = (s: string) =>
  s
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-|-$/g, "");
export const propertyPath = (
  p: Pick<Card, "address" | "property_id" | "listing_id">,
) =>
  p.property_id
    ? "/property/" + (slug(p.address || "") || "parcel") + "-" + p.property_id
    : "/listing/" + p.listing_id;
export const archivePath = (d: string) =>
  "/sheriff-sales/" +
  d.slice(0, 4) +
  "/" +
  new Intl.DateTimeFormat("en-US", { month: "long", timeZone: "UTC" })
    .format(new Date(d + "T12:00:00Z"))
    .toLowerCase();
export const publicStatus = (p: Pick<Card, "status" | "document_type">) =>
  p.status === "ACTIVE"
    ? p.document_type === "LISTINGS"
      ? "Advertised"
      : "Reported active"
    : readable(p.status) || "Outcome unknown";
export const number = (s: string | number | null) =>
  s == null ? "Unknown" : Number(s).toLocaleString("en-US");

export const benchmarkMoney = (value: number | null) =>
  value == null ? "Unavailable" : money(Math.round(value / 1000) * 1000);
export function reason(code: string | null | undefined) {
  const reasons: Record<string, string> = {
    unsupported_class: "This property is outside the residential model.",
    invalid_area: "No usable finished living area was reported.",
    pending_parcel_verification: "A verified county parcel link is required.",
    multiparcel_bundle:
      "This record covers multiple parcels. A combined estimate is unavailable.",
    unsupported_property_type:
      "The county class is outside the residential model.",
    missing_living_area: "The latest assessment has no finished living area.",
    outside_training_support: "Area falls outside observed training sizes.",
    stale_assessment: "The assessment exceeds the freshness policy.",
    no_eligible_published_model: "No eligible published model is enabled.",
    pending_computation: "An applicable result has yet to be computed.",
    missing_reference_evidence:
      "The verified historical error data is unavailable.",
    invalid_historical_bounds:
      "The observed error limits do not support an interval around this point.",
    unverified_reference_crosswalk:
      "Subject-parcel exclusion could not be verified.",
    insufficient_reference_parcels: "Too few eligible reference parcels.",
  };
  return (
    reasons[code || ""] ||
    code?.replaceAll("_", " ") ||
    "No eligible estimate is available."
  );
}
