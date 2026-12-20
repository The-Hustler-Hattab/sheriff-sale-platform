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

export interface Card {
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
  estimate: string | null;
  lower_bound: string | null;
  upper_bound: string | null;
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

export interface Detail {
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
  estimate: string | null;
  lower_bound: string | null;
  upper_bound: string | null;
  property_use: string | null;
  property_type: string | null;
  latitude: number | null;
  longitude: number | null;
  county_parid: string | null;
  parcel_ids: string[];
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

export interface Marker {
  listing_id: number;
  property_id: number | null;
  address: string | null;
  longitude: number;
  latitude: number;
  estimate: string | null;
}

export interface Page {
  items: Card[];
  total: number;
  page: number;
  limit: number;
}

export interface Place {
  name: string;
  count: number;
}

export interface Valuation {
  estimate: string | null;
  lower_bound: string | null;
  upper_bound: string | null;
  valued_at: string | null;
  model_version: string | null;
  coverage: string | null;
  quality: string | null;
  data_quality: string | null;
  methodology: string | null;
}
