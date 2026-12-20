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
export const money = (s: string | null) =>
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
