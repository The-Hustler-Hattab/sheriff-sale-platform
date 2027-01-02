"""Validation contracts for public searches and responses."""

from datetime import date, datetime
from datetime import date as CalendarDate
from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Literal, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    PlainSerializer,
    computed_field,
    model_validator,
)

from .research import Link, Research, Site, resolve


class Sort(StrEnum):
    """Stable public sort keys."""

    RECENT = "recent"
    ADDRESS = "address"
    ASSESSMENT = "assessment"
    AREA = "area"
    ESTIMATE = "estimate"


RANGES = {
    "activity": "activity_score",
    "turnover": "residential_turnover",
    "annualChange": "annual_price_change",
    "threeYearChange": "three_year_change",
    "fiveYearChange": "five_year_change",
    "marketPrice": "market_median_price",
    "marketSales": "market_transactions",
    "beds": "bedrooms",
    "baths": "bathrooms",
    "living": "living_area",
    "lot": "lot_area",
    "built": "year_built",
    "value": "estimate",
    "assessed": "assessed_value",
    "caseCost": "cost_and_tax_bid",
    "previousPrice": "previous_price",
}
FACETS = {
    "confidence": "data_confidence",
    "neighborhood": "neighborhood_name",
    "status": "status",
    "municipality": "municipality",
    "zip": "zip_code",
    "district": "school_district",
    "type": "property_type",
    "use": "property_use",
    "condition": "condition",
    "style": "style",
}
type Number = Annotated[Decimal, Field(ge=0, le=10**12, allow_inf_nan=False)]
type Percent = Annotated[Decimal, Field(ge=-100, le=10**12, allow_inf_nan=False)]
type Term = Annotated[str, Field(min_length=1, max_length=120)]


class Search(BaseModel):
    """Bounded, composable filters. An omitted period selects the latest advertisement."""

    model_config = ConfigDict(extra="forbid")
    confidence: Term | None = None
    scored: bool | None = None
    activityMin: Annotated[int, Field(ge=1, le=10)] | None = None
    activityMax: Annotated[int, Field(ge=1, le=10)] | None = None
    turnoverMin: Number | None = None
    turnoverMax: Number | None = None
    annualChangeMin: Percent | None = None
    annualChangeMax: Percent | None = None
    threeYearChangeMin: Percent | None = None
    threeYearChangeMax: Percent | None = None
    fiveYearChangeMin: Percent | None = None
    fiveYearChangeMax: Percent | None = None
    marketAvailable: bool | None = None
    areaLevel: Literal["municipality", "neighborhood", "tract", "zcta"] | None = None
    areaCode: Annotated[str, Field(pattern=r"^[0-9]{1,11}$")] | None = None
    neighborhood: Term | None = None
    marketPriceMin: Number | None = None
    marketPriceMax: Number | None = None
    marketSalesMin: Number | None = None
    marketSalesMax: Number | None = None
    saleType: Term | None = None
    category: Term | None = None
    caseNumber: Term | None = None
    plaintiff: Term | None = None
    defendant: Term | None = None
    attorney: Term | None = None
    q: Term | None = None
    month: (
        Annotated[str, Field(pattern=r"^(all|[12][0-9]{3}-(0[1-9]|1[0-2]))$")] | None
    ) = None
    year: Annotated[int, Field(ge=1900, le=2200)] | None = None
    date: CalendarDate | None = None
    status: Term | None = None
    municipality: Term | None = None
    zip: Term | None = None
    district: Term | None = None
    type: Term | None = None
    use: Term | None = None
    condition: Term | None = None
    style: Term | None = None
    bedsMin: Number | None = None
    bedsMax: Number | None = None
    bathsMin: Number | None = None
    bathsMax: Number | None = None
    livingMin: Number | None = None
    livingMax: Number | None = None
    lotMin: Number | None = None
    lotMax: Number | None = None
    builtMin: Number | None = None
    builtMax: Number | None = None
    valueMin: Number | None = None
    valueMax: Number | None = None
    assessedMin: Number | None = None
    assessedMax: Number | None = None
    caseCostMin: Number | None = None
    caseCostMax: Number | None = None
    previousPriceMin: Number | None = None
    previousPriceMax: Number | None = None
    stories: Number | None = None
    garage: bool | None = None
    valued: bool | None = None
    ranged: bool | None = None
    previousFrom: CalendarDate | None = None
    previousTo: CalendarDate | None = None
    bbox: Annotated[str, Field(max_length=100)] | None = None
    sort: Sort = Sort.RECENT
    page: Annotated[int, Field(ge=1, le=10000)] = 1
    limit: Annotated[int, Field(ge=1, le=60)] = 24

    @model_validator(mode="after")
    def validate_ranges(self) -> Self:
        """Reject inverted numeric intervals and malformed WGS84 viewports."""
        if (self.areaLevel is None) != (self.areaCode is None):
            raise ValueError("Specify both geographic level and identifier")
        for name in RANGES:
            low: Decimal | None = getattr(self, name + "Min")
            high: Decimal | None = getattr(self, name + "Max")
            if low is not None and high is not None and low > high:
                raise ValueError(f"{name} minimum exceeds maximum")
        if (
            self.previousFrom
            and self.previousTo
            and self.previousFrom > self.previousTo
        ):
            raise ValueError("Previous sale dates are reversed")
        if self.bbox is not None:
            west, south, east, north = map(float, self.bbox.split(","))
            if not (-180 <= west < east <= 180 and -90 <= south < north <= 90):
                raise ValueError("Invalid geographic bounds")
        return self


class Auction(BaseModel):
    """Published property occurrences for a Pennsylvania auction date."""

    auction_date: date
    count: int
    advertised: bool


type Dollars = Annotated[
    Decimal, PlainSerializer(float, return_type=float, when_used="json")
]


class BenchmarkFields(BaseModel):
    """Resolution metadata shared by cards, map points, detail and valuation endpoints."""

    estimate: Dollars | None
    lower_bound: Dollars | None

    @computed_field
    def currency(self) -> Literal["USD"] | None:
        """Currency of the resolved public point."""
        return "USD" if self.estimate is not None else None

    @computed_field
    def estimate_status(self) -> Literal["available", "unavailable"]:
        """Availability of the resolved point."""
        return "available" if self.estimate is not None else "unavailable"

    @computed_field
    def range_status(self) -> Literal["available", "unavailable"]:
        """Availability of bounds from the same release as the point."""
        return "available" if self.lower_bound is not None else "unavailable"

    evidence_quality: str | None = None
    comp_count: int | None = None
    estimate_channel: Literal["validated", "experimental"] | None = None
    price_basis: str | None = None
    range_method: str | None = None
    artifact_digest: str | None = None
    range_digest: str | None = None
    historical_coverage: Decimal | None = None
    range_reason: str | None = None
    estimate_reason: str | None = None
    assessed_on: date | None = None
    valued_at: datetime | None = None
    model_version: str | None = None


class Card(BenchmarkFields):
    """Allowlisted discovery record."""

    listing_id: int
    property_id: int | None
    address: str | None
    municipality: str | None
    zip_code: str | None
    auction_date: date
    sale_type: str | None = None
    sale_type_original: str | None = None
    case_number: str
    cost_and_tax_bid: Decimal | None
    status: str | None
    document_type: Literal["LISTINGS", "RESULTS"]
    bedrooms: int | None
    bathrooms: Decimal | None
    living_area: Decimal | None
    assessed_value: Decimal | None
    estimate: Dollars | None
    lower_bound: Dollars | None
    upper_bound: Dollars | None
    property_use: str | None
    property_type: str | None
    latitude: float | None
    longitude: float | None


class Detail(Card):
    """Published occurrence and provenance, with explicitly approved parcel facts."""

    county_parid: str | None
    parcel_ids: list[str]
    law_firm: str | None = None
    original_auction_date: date | None = None
    foreclosure_category: str | None = None
    sale_status_original: str | None = None
    plaintiffs: list[str] | None = None
    defendants: list[str] | None = None
    attorneys: list[str] | None = None
    number_of_tracts: int | None = None
    auction_outcome: str | None = None
    bidder_class: str | None = None
    comments: str | None = None
    official_flags: list[str] | None = None
    source_page_number: int | None = None
    source_end_page_number: int | None = None
    printed_on: date | None = None
    result_comments: str | None = None
    result_page: int | None = None
    result_flags: list[str] | None = None
    result_printed_on: date | None = None

    @computed_field
    def case_caption(self) -> str | None:
        """Keep opposing published roles separate from ownership."""
        if self.plaintiffs and self.defendants:
            return " | ".join(self.plaintiffs) + " vs. " + " | ".join(self.defendants)
        return None

    sale_number: str
    source_status: str | None
    continued_to: date | None
    result_price: Decimal | None
    source_url: str | None
    outcome_url: str | None
    published_at: datetime | None
    updated_at: datetime
    assessed_on: date | None
    school_district: str | None
    year_built: int | None
    full_bathrooms: int | None
    half_bathrooms: int | None
    lot_area: Decimal | None
    condition: str | None
    style: str | None
    exterior_finish: str | None
    hvac: str | None
    stories: Decimal | None
    basement_type: str | None
    garage_spaces: int | None
    coordinate_source: str | None
    coordinate_vintage: date | None
    accuracy: str | None
    valued_at: datetime | None
    model_version: str | None
    methodology: str | None
    quality: str | None
    data_quality: str | None
    coverage: Decimal | None
    previous_price: Decimal | None
    previous_date: date | None


class ResearchRow(Detail):
    """Internal projection of safe situs facts and active direct URLs."""

    postal_city: str | None = None
    situs_state: str | None = None
    verified_urls: dict[str, str] = Field(default_factory=dict)

    def navigation(self) -> Research:
        """Resolve the same actions for HTTP and downloads."""
        return resolve(Site.model_validate(self, from_attributes=True))


class ResearchDetail(Detail):
    """Property detail with safe outbound links and copyable identifiers."""

    research_links: list[Link]
    research_address: str | None
    research_parcel_id: str | None


class StatusGroup(BaseModel):
    """One status across the full filtered publication, before pagination."""

    code: str
    occurrences: int
    updated: datetime | None


class Page(BaseModel):
    """One search page and the full matching count."""

    items: list[Card]
    total: int
    page: int
    limit: int
    status_counts: dict[str, int]
    latest_record_update: datetime | None


class Marker(BenchmarkFields):
    """Minimal clickable map point."""

    listing_id: int
    property_id: int | None
    address: str | None
    status: str | None
    bedrooms: int | None
    bathrooms: Decimal | None
    living_area: Decimal | None
    longitude: float
    latitude: float
    estimate: Dollars | None

    lower_bound: Dollars | None = None
    upper_bound: Dollars | None = None


class MapPage(BaseModel):
    """Bounded marker collection."""

    items: list[Marker]
    truncated: bool


class Deed(BaseModel):
    """Nominal single-parcel consideration and persisted classification."""

    transaction_id: int
    sale_date: date | None
    recording_date: date | None
    price: Decimal | None
    eligibility: str | None
    resolution: str
    rule_version: str | None


class Assessment(BaseModel):
    """County dollar values as observed in one published release."""

    observed_on: date
    land: Decimal | None
    building: Decimal | None
    total: Decimal | None


class Comparable(BaseModel):
    """One eligible historical transaction for a distinct similar parcel."""

    property_id: int
    address: str | None
    living_area: Decimal
    sale_date: date
    price: Decimal


class Valuation(BenchmarkFields):
    """Validated external prediction, or an explicitly unavailable estimate."""

    estimate: Dollars | None
    lower_bound: Dollars | None
    upper_bound: Dollars | None
    valued_at: datetime | None
    model_version: str | None
    coverage: Decimal | None
    quality: str | None
    data_quality: str | None
    methodology: str | None


class Place(BaseModel):
    """Archive location with record count."""

    name: str
    count: int


class SitemapRecord(BaseModel):
    """One canonical property identity for the bounded sitemap."""

    property_id: int
    address: str


class AreaQuarter(BaseModel):
    """Retrospective nominal market statistics for a single geographic area."""

    geography: str
    area_id: str
    area_name: str | None
    sale_quarter: str
    transactions: int
    properties_sold: int
    median_price: Decimal
    average_price: Decimal
    lower_quartile: Decimal
    upper_quartile: Decimal
    area_sample: int
    median_area: Decimal | None
    median_ppsf: Decimal | None
    method: str
    created_at: datetime


class AreaOverlay(AreaQuarter):
    """Same-quarter nominal price comparisons with at least 20 sales per period."""

    change_1y: Decimal | None
    change_3y: Decimal | None
    change_5y: Decimal | None


class RollingMarket(BaseModel):
    """Public rolling-period observations, inventory dates and separate confidence."""

    rolling_level: str | None = None
    rolling_area_id: str | None = None
    reporting_end: date | None = None
    window_months: int | None = None
    refreshed_at: datetime | None = None
    inventory_status: str | None = None
    inventory_source: str | None = None
    inventory_offset_days: int | None = None
    score_version: str | None = None
    residential_inventory: int | None = None
    inventory_observed: date | None = None
    latest_inventory: int | None = None
    latest_inventory_observed: date | None = None
    residential_turnover: Decimal | None = None
    rolling_transactions: int | None = None
    distinct_sold: int | None = None
    ppsf_sample: int | None = None
    rolling_median_price: Decimal | None = None
    rolling_median_ppsf: Decimal | None = None
    annual_price_change: Decimal | None = None
    volume_change: Decimal | None = None
    three_year_change: Decimal | None = None
    five_year_change: Decimal | None = None
    sales_consistency: Decimal | None = None
    activity_score: int | None = None
    activity_class: str | None = None
    data_confidence: str | None = None
    active_listings: int | None = None
