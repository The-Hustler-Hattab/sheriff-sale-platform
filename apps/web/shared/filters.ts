import {
  Gavel,
  MapPin,
  House,
  Banknote,
  Scale,
  History,
  ChartNoAxesCombined,
  type LucideIcon,
} from "lucide-vue-next";
import { auctionStatus } from "./auction";
import { prettyDate, readable, number } from "./format";

export type Criteria = Record<string, string>;
type Field = {
  key: string;
  label: string;
  kind: "choice" | "date" | "text" | "number" | "range";
  choices?: Criteria;
};
type Section = { title: string; icon: LucideIcon; fields: Field[] };
function choice(key: string, label: string, choices?: Criteria): Field {
  return { key, label, kind: "choice", choices };
}
function range(key: string, label: string): Field {
  return { key, label, kind: "range" };
}
const availability = { true: "Available", false: "Unavailable" };
export const sections: Section[] = [
  {
    title: "Auction information",
    icon: Gavel,
    fields: [
      { key: "year", label: "Auction year", kind: "number" },
      { key: "date", label: "Auction date", kind: "date" },
      choice("category", "Foreclosure category"),
    ],
  },
  {
    title: "Location",
    icon: MapPin,
    fields: [
      choice("municipality", "Municipality"),
      choice("zip", "ZIP code"),
      choice("district", "School district"),
      choice("neighborhood", "Market neighborhood"),
    ],
  },
  {
    title: "Property characteristics",
    icon: House,
    fields: [
      choice("type", "Property class"),
      choice("style", "Building style"),
      choice("condition", "Building condition"),
      choice("garage", "Basement garage", {
        true: "Has recorded spaces",
        false: "Zero recorded spaces",
      }),
      { key: "stories", label: "Stories", kind: "number" },
      range("beds", "Bedrooms"),
      range("baths", "Bathrooms"),
      range("built", "Year built"),
      range("living", "Living area (sq ft)"),
      range("lot", "Lot area (sq ft)"),
    ],
  },
  {
    title: "Financial information",
    icon: Banknote,
    fields: [
      range("assessed", "County assessed value ($)"),
      range("value", "Estimated market value ($)"),
      range("caseCost", "Case cost and tax bid ($)"),
    ],
  },
  {
    title: "Legal and court information",
    icon: Scale,
    fields: [
      { key: "caseNumber", label: "Court case number", kind: "text" },
      { key: "plaintiff", label: "Plaintiff", kind: "text" },
      { key: "defendant", label: "Defendant", kind: "text" },
      { key: "attorney", label: "Plaintiff attorney or firm", kind: "text" },
    ],
  },
  {
    title: "Historical transactions",
    icon: History,
    fields: [
      {
        key: "previousFrom",
        label: "Previous eligible sale from",
        kind: "date",
      },
      {
        key: "previousTo",
        label: "Previous eligible sale through",
        kind: "date",
      },
      range("previousPrice", "Previous eligible deed price ($)"),
    ],
  },
  {
    title: "Advanced analytics",
    icon: ChartNoAxesCombined,
    fields: [
      choice("scored", "Market Activity Score", {
        true: "Scored areas",
        false: "Insufficient data",
      }),
      choice("confidence", "Annual data confidence"),
      choice("marketAvailable", "Area market data", {
        true: "Published statistics available",
        false: "Insufficient data or unmatched",
      }),
      choice("valued", "Market estimate", availability),
      choice("ranged", "Historical error range", availability),
      range("activity", "Market Activity Score (1–10)"),
      range("turnover", "Annual residential turnover (%)"),
      range("annualChange", "Annual median price change (%)"),
      range("threeYearChange", "Three-year median price change (%)"),
      range("fiveYearChange", "Five-year median price change (%)"),
      range("marketPrice", "Quarterly median area sale price ($)"),
      range("marketSales", "Quarterly residential transactions"),
    ],
  },
];
export const primaryChoices = [
  choice("saleType", "Sale type"),
  choice("use", "Property type"),
];
const fields = [...primaryChoices, ...sections.flatMap((s) => s.fields)];
export const keysFor = (section: Section) =>
  section.fields.flatMap((f) =>
    f.kind === "range" ? [f.key + "Min", f.key + "Max"] : [f.key],
  );
export const advancedKeys = sections
  .flatMap(keysFor)
  .filter((k) => k !== "bedsMin" && k !== "bathsMin");
export function activeCount(keys: string[], criteria: Criteria) {
  return keys.filter((k) => criteria[k] != null && criteria[k] !== "").length;
}
export function optionLabel(value: string) {
  return readable(value.replaceAll("_", " ")).replace(
    /\b(Llc|Hud|Reo|Fha|Va)\b/g,
    (v) => v.toUpperCase(),
  );
}
const labels: Criteria = {
  q: "Search",
  month: "Month",
  bbox: "Map area",
  areaCode: "Market area",
  areaLevel: "Geography",
  sort: "Sort",
};
export function filterLabel(key: string, value: string) {
  if (key === "status") return auctionStatus(value).label;
  if (key === "month")
    return value === "all"
      ? "All auction dates"
      : /^\d{4}-(0[1-9]|1[0-2])$/.test(value)
        ? prettyDate(value + "-01", true)
        : value;
  if (key === "bbox") return labels.bbox;
  const base = key.replace(/(Min|Max)$/, "");
  const field = fields.find((f) => f.key === base);
  const title = field?.label || labels[key] || readable(key);
  if (base !== key)
    return (
      title + " " + (key.endsWith("Min") ? "≥" : "≤") + " " + number(value)
    );
  return (
    title +
    " · " +
    (field?.choices?.[value] ??
      (field?.kind === "choice" || key === "sort" ? optionLabel(value) : value))
  );
}
