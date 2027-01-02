export interface BenchmarkMetadata {
  evidence_quality?: string | null;
  comp_count?: number | null;
  valued_at?: string | null;
  estimate_channel?: "validated" | "experimental" | null;
  price_basis?: string | null;
  estimate_reason?: string | null;
  range_reason?: string | null;
  range_method?: string | null;
  historical_coverage?: string | null;
  model_version?: string | null;
  lower_bound?: number | null;
  upper_bound?: number | null;
}
// Response contracts from the public OpenAPI schema.

export interface Assessment {
  observed_on: string;
  land: string | null;
  building: string | null;
  total: string | null;
}

export interface Auction {
  auction_date: string;
  count: number;
  advertised: boolean;
}

export interface Card extends BenchmarkMetadata {
  listing_id: number;
  property_id: number | null;
  address: string | null;
  municipality: string | null;
  zip_code: string | null;
  auction_date: string;
  sale_type: string | null;
  sale_type_original: string | null;
  case_number: string;
  cost_and_tax_bid: string | null;
  status: string | null;
  document_type: "LISTINGS" | "RESULTS";
  bedrooms: number | null;
  bathrooms: string | null;
  living_area: string | null;
  assessed_value: string | null;
  estimate: number | null;
  lower_bound: number | null;
  upper_bound: number | null;
  property_use: string | null;
  property_type: string | null;
  latitude: number | null;
  longitude: number | null;
}

export interface Comparable {
  property_id: number;
  address: string | null;
  living_area: string;
  sale_date: string;
  price: string;
}

export interface Deed {
  transaction_id: number;
  sale_date: string | null;
  recording_date: string | null;
  price: string | null;
  eligibility: string | null;
  resolution: string;
  rule_version: string | null;
}

export interface ResearchLink {
  provider: string;
  label: string;
  category: string;
  url: string | null;
  link_type: string;
  available: boolean;
  verified: boolean;
  note: string;
}
export interface Detail extends BenchmarkMetadata {
  research_links?: ResearchLink[];
  research_address?: string | null;
  research_parcel_id?: string | null;
  listing_id: number;
  property_id: number | null;
  address: string | null;
  municipality: string | null;
  zip_code: string | null;
  auction_date: string;
  status: string | null;
  document_type: "LISTINGS" | "RESULTS";
  bedrooms: number | null;
  bathrooms: string | null;
  living_area: string | null;
  assessed_value: string | null;
  estimate: number | null;
  lower_bound: number | null;
  upper_bound: number | null;
  property_use: string | null;
  property_type: string | null;
  latitude: number | null;
  longitude: number | null;
  county_parid: string | null;
  parcel_ids: string[];
  sale_type: string | null;
  sale_type_original: string | null;
  law_firm: string | null;
  original_auction_date: string | null;
  foreclosure_category: string | null;
  sale_status_original: string | null;
  plaintiffs: string[] | null;
  defendants: string[] | null;
  attorneys: string[] | null;
  number_of_tracts: number | null;
  auction_outcome: string | null;
  bidder_class: string | null;
  comments: string | null;
  official_flags: string[] | null;
  source_page_number: number | null;
  source_end_page_number: number | null;
  printed_on: string | null;
  result_comments: string | null;
  result_page: number | null;
  result_flags: string[] | null;
  result_printed_on: string | null;
  case_caption: string | null;
  sale_number: string;
  case_number: string;
  source_status: string | null;
  continued_to: string | null;
  cost_and_tax_bid: string | null;
  result_price: string | null;
  source_url: string | null;
  outcome_url: string | null;
  published_at: string | null;
  updated_at: string;
  assessed_on: string | null;
  school_district: string | null;
  year_built: number | null;
  full_bathrooms: number | null;
  half_bathrooms: number | null;
  lot_area: string | null;
  condition: string | null;
  style: string | null;
  exterior_finish: string | null;
  hvac: string | null;
  stories: string | null;
  basement_type: string | null;
  garage_spaces: number | null;
  coordinate_source: string | null;
  coordinate_vintage: string | null;
  accuracy: string | null;
  valued_at: string | null;
  model_version: string | null;
  methodology: string | null;
  quality: string | null;
  data_quality: string | null;
  coverage: string | null;
  previous_price: string | null;
  previous_date: string | null;
}

export interface MapPage {
  items: Marker[];
  truncated: boolean;
}

export interface Marker
  extends
    BenchmarkMetadata,
    Pick<Card, "status" | "bedrooms" | "bathrooms" | "living_area"> {
  listing_id: number;
  property_id: number | null;
  address: string | null;
  longitude: number;
  latitude: number;
  estimate: number | null;
}

export interface Page {
  status_counts: Record<string, number>;
  latest_record_update: string | null;
  items: Card[];
  total: number;
  page: number;
  limit: number;
}

export interface Place {
  name: string;
  count: number;
}

export interface Valuation extends BenchmarkMetadata {
  estimate: number | null;
  lower_bound: number | null;
  upper_bound: number | null;
  valued_at: string | null;
  model_version: string | null;
  coverage: string | null;
  quality: string | null;
  data_quality: string | null;
  methodology: string | null;
}
export interface RollingMarket {
  rolling_level: string;
  rolling_area_id: string;
  reporting_end: string;
  window_months: number;
  refreshed_at: string;
  inventory_status: string | null;
  inventory_offset_days: number | null;
  inventory_source: string | null;
  score_version: string;
  residential_inventory: number | null;
  inventory_observed: string | null;
  latest_inventory: number | null;
  latest_inventory_observed: string | null;
  residential_turnover: string | null;
  rolling_transactions: number;
  rolling_median_price: string | null;
  rolling_median_ppsf: string | null;
  annual_price_change: string | null;
  three_year_change: string | null;
  five_year_change: string | null;
  volume_change: string | null;
  sales_consistency: string | null;
  activity_score: number | null;
  activity_class: string;
  data_confidence: string;
  active_listings: number | null;
}
