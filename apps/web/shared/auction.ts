import type { Auction } from "./types";
import { readable } from "./format";

const statuses = {
  ALL: [
    "All properties",
    "Every matching property record, including those with no reported status.",
  ],
  ACTIVE: [
    "Advertised",
    "Listed for auction. Availability may change before the sale.",
  ],
  POSTPONED: [
    "Postponed",
    "The sheriff reports a postponement. Check the notice for a new date.",
  ],
  STAYED: [
    "Stayed",
    "The sheriff reports a stay. Check the current case record.",
  ],
  COMPLETED: [
    "Completed",
    "Reported as completed. See the published result for the outcome.",
  ],
  UNSOLD: ["Unsold", "Reported as unsold in the auction record."],
  CANCELED: ["Canceled", "The sale is reported as canceled."],
  FORFEITED: [
    "Forfeited",
    "The sheriff reports a forfeiture. See the original result for details.",
  ],
  WITHDRAWN: ["Withdrawn", "The record is marked withdrawn from the sale."],
  UNKNOWN: ["Unknown", "No recognized auction status was reported."],
} as const;
export const statusCodes = Object.keys(statuses).filter(
  (code) => code !== "UNKNOWN",
);
export function auctionStatus(value?: string | null) {
  const code = value?.trim().toUpperCase() || "UNKNOWN";
  if (Object.hasOwn(statuses, code)) {
    const [label, description] = statuses[code as keyof typeof statuses];
    return { label, description, tone: code.toLowerCase() };
  }
  return {
    label: readable(code.replaceAll("_", " ")),
    description:
      "Additional status from the publication. Check the original record.",
    tone: "unknown",
  };
}

export function auctionToday(now = new Date()) {
  return new Intl.DateTimeFormat("en-CA", {
    timeZone: "America/New_York",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(now);
}

// Include the entire local sale day. A mixed historical/upcoming period,
// an unbounded search or a missing calendar must not hide past results.
export function effectiveSearch(
  criteria: Record<string, string>,
  calendar: Auction[],
  today: string,
) {
  if (criteria.status)
    return {
      ...criteria,
      status:
        criteria.status.toUpperCase() === "ALL"
          ? "all"
          : criteria.status.toUpperCase(),
    };
  const { date, year, month } = criteria;
  if (!date && !year && month === "all") return criteria;
  const cycle =
    month ||
    (!date && !year
      ? calendar.find((a) => a.advertised)?.auction_date.slice(0, 7)
      : undefined);
  const dates = calendar.filter(
    ({ auction_date: d }) =>
      (!date || d === date) &&
      (!year || d.startsWith(year + "-")) &&
      (!cycle || cycle === "all" || d.startsWith(cycle + "-")),
  );
  return dates.length && dates.every((a) => a.auction_date >= today)
    ? { ...criteria, status: "ACTIVE" }
    : criteria;
}
