"""Server-side filtered occurrence exports, with typed cells and bounded spooling."""

import csv
import io
import os
import re
from collections import Counter, defaultdict
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from statistics import mean, median
from tempfile import SpooledTemporaryFile
from threading import Lock
from time import monotonic
from typing import Literal
from urllib.parse import urlsplit

from fastapi import HTTPException
from fastapi.responses import StreamingResponse
from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import text
from sqlalchemy.engine import Connection
from starlette.background import BackgroundTask

from .models import ResearchRow, RollingMarket, Search
from .queries import (
    ASSESSMENTS,
    CALENDAR,
    DEEDS,
    LISTINGS,
    ORDER,
    RESEARCH_LISTINGS,
    filters,
)
from .research import PROVIDERS


class ExportRequest(BaseModel):
    """Server validates all filters, page coordinates and selected occurrence IDs."""

    model_config = ConfigDict(extra="forbid")
    format: Literal["xlsx", "csv"] = "xlsx"
    scope: Literal["all", "selected", "page"] = "all"
    search: Search = Field(default_factory=Search)
    selected: list[int] = Field(default_factory=list, max_length=10000)

    @model_validator(mode="after")
    def check_selection(self) -> "ExportRequest":
        if self.scope == "selected" and not self.selected:
            raise ValueError("Select at least one occurrence")
        if any(i < 1 for i in self.selected):
            raise ValueError("Invalid listing ID")
        return self


class ExportRow(ResearchRow, RollingMarket):
    """Additional allowed observations at the publication and auction dates."""

    land: Decimal | None
    building: Decimal | None
    neighborhood_name: str | None = None
    census_tract: str | None = None
    market_level: str | None = None
    market_area_id: str | None = None
    market_area_name: str | None = None
    market_period: str | None = None
    market_transactions: int | None = None
    market_median_price: Decimal | None = None
    market_median_ppsf: Decimal | None = None
    market_method: str | None = None
    qualified_count: int | None

    @property
    def annual_geographic_basis(self) -> str | None:
        """Identify the approved geographic assignment supplying annual statistics."""
        if self.rolling_level == "municipality":
            return "Municipality fallback"
        if self.rolling_level == "neighborhood":
            return "Pittsburgh neighborhood"
        return None


@dataclass(frozen=True, slots=True)
class PropertySummary:
    """Compact observations required for exact distinct-property statistics."""

    estimate: Decimal | None
    estimate_channel: str | None
    price_basis: str | None
    model_version: str | None
    assessed_value: Decimal | None
    living_area: Decimal | None


type Value = str | int | float | Decimal | date | None

# Each entry identifies a public source field, a reader-facing label and a unit/type.
FIELDS = [
    ("listing_id", "Listing ID", "id"),
    ("property_id", "County property ID", "id"),
    ("county_parid", "Verified county PARID", "id"),
    ("parcels", "Reported parcel identifiers", "text"),
    ("parcel_count", "Associated parcels", "count"),
    ("full_address", "Full address", "text"),
    ("address", "Street address", "text"),
    ("municipality", "Municipality", "text"),
    ("zip_code", "ZIP code", "id"),
    ("school_district", "School district", "text"),
    ("auction_date", "Auction date", "date"),
    ("auction_month", "Auction month", "text"),
    ("published_at", "Source publication date", "timestamp"),
    ("document_type", "Source type", "text"),
    ("status", "Reported auction status", "text"),
    ("case_number", "Case number", "id"),
    ("sale_number", "Sale number", "id"),
    ("cost_and_tax_bid", "Case cost and tax bid (whole case)", "USD"),
    ("result_price", "Reported auction result (whole case)", "USD"),
    ("property_type", "Property class", "text"),
    ("property_use", "Property use", "text"),
    ("bedrooms", "Bedrooms", "count"),
    ("full_bathrooms", "Full baths", "count"),
    ("half_bathrooms", "Half baths", "count"),
    ("bathrooms", "Total baths", "count"),
    ("living_area", "Finished living area", "sq ft"),
    ("lot_area", "Lot area", "sq ft"),
    ("year_built", "Year built", "year"),
    ("stories", "Stories", "count"),
    ("condition", "Condition", "text"),
    ("style", "Building style", "text"),
    ("exterior_finish", "Exterior finish", "text"),
    ("basement_type", "Basement", "text"),
    ("garage_spaces", "Basement garage spaces", "count"),
    ("hvac", "Reported heating and cooling", "text"),
    ("validated_point", "Validated market estimate", "USD"),
    ("validated_lo", "Validated lower bound", "USD"),
    ("validated_hi", "Validated upper bound", "USD"),
    ("experimental_point", "Experimental market benchmark", "USD"),
    ("experimental_lo", "Experimental range lower bound", "USD"),
    ("experimental_hi", "Experimental range upper bound", "USD"),
    ("per_foot", "Displayed estimate per finished sq ft", "USD/sq ft"),
    ("estimate_channel", "Estimate channel", "text"),
    ("experimental", "Experimental flag", "text"),
    ("price_basis", "Price reference basis", "text"),
    ("currency", "Currency", "text"),
    ("evidence_quality", "Experimental evidence quality", "text"),
    ("comp_count", "Nearby candidate sales", "count"),
    ("model_version", "Model version", "text"),
    ("artifact_digest", "Model artifact SHA-256", "text"),
    ("range_method", "Range method version", "text"),
    ("range_digest", "Range evidence digest", "text"),
    ("historical_coverage", "Observed historical coverage", "fraction"),
    ("valued_at", "Calculated at (UTC)", "timestamp"),
    ("estimate_status", "Estimate status", "text"),
    ("estimate_reason", "Estimate unavailable reason", "text"),
    ("range_status", "Range status", "text"),
    ("range_reason", "Range unavailable reason", "text"),
    ("limitations", "Estimate limitations", "text"),
    ("method_url", "Methodology URL", "url"),
    ("land", "County assessed land", "USD"),
    ("building", "County assessed building", "USD"),
    ("assessed_value", "Total assessed value", "USD"),
    ("assessed_on", "Assessment observation date", "date"),
    ("previous_date", "Previous eligible market sale date", "date"),
    ("previous_price", "Previous eligible market sale price", "USD"),
    ("qualified_count", "Eligible prior priced single-parcel sales", "count"),
    ("latitude", "Latitude", "degrees"),
    ("longitude", "Longitude", "degrees"),
    ("accuracy", "Coordinate accuracy", "text"),
    ("property_url", "Property page URL", "url"),
    ("ad_url", "Official advertisement URL", "url"),
    ("result_url", "Official results URL", "url"),
    ("updated_at", "Sheriff record updated (UTC)", "timestamp"),
    ("generated", "Export generated (UTC)", "timestamp"),
    ("state", "State", "text"),
    ("original_auction_date", "Original auction date", "date"),
    ("sale_type", "Sale type", "text"),
    ("sale_type_original", "Original sale type", "text"),
    ("foreclosure_category", "Foreclosure category", "text"),
    ("listing_url", "Auction occurrence URL", "url"),
    ("source_status", "Normalized source status", "text"),
    ("sale_status_original", "Original status", "text"),
    ("continued_to", "Postponement date", "date"),
    ("plaintiffs", "Plaintiff names", "text"),
    ("defendants", "Defendant names", "text"),
    ("case_caption", "Case caption", "text"),
    ("attorneys", "Plaintiff attorney or firm", "text"),
    ("law_firm", "Law firm (separately identified)", "text"),
    ("number_of_tracts", "Number of tracts", "count"),
    ("auction_outcome", "Auction outcome", "text"),
    ("bidder_class", "Winning bidder class", "text"),
    ("comments", "Comments", "text"),
    ("official_flags", "Official document flags", "text"),
    ("source_url", "Source document URL", "url"),
    ("source_page_number", "Source page", "count"),
    ("source_end_page_number", "Source end page", "count"),
    ("printed_on", "Printed date", "date"),
    ("result_comments", "Subsequent result comments", "text"),
    ("result_page", "Subsequent result page", "count"),
    ("result_flags", "Subsequent result flags", "text"),
    ("result_printed_on", "Subsequent result printed date", "date"),
    ("ad_published", "Advertisement publication date", "date"),
]


# Existing official document columns retain their original headers.
RESEARCH_KEYS = {
    key: spec for key, spec in PROVIDERS.items() if not key.startswith("sheriff_")
}
for provider_key, provider_spec in PROVIDERS.items():
    if provider_key in RESEARCH_KEYS:
        FIELDS.append((provider_key + "_url", provider_spec.label + " URL", "url"))
    FIELDS.append(
        (provider_key + "_link_type", provider_spec.label + " link type", "text")
    )


MARKET_FIELDS = [
    ("neighborhood_name", "Neighborhood", "text"),
    ("census_tract", "Census tract", "id"),
    ("market_level", "Market geography used", "text"),
    ("market_area_id", "Market area identifier", "id"),
    ("market_area_name", "Market area", "text"),
    ("market_period", "Market reporting quarter", "text"),
    ("market_transactions", "Quarterly residential transactions", "count"),
    ("market_median_price", "Median area sale price", "USD"),
    ("market_median_ppsf", "Median area price per square foot", "USD/sq ft"),
    ("market_method", "Market statistics methodology", "text"),
]
ROLLING_FIELDS = [
    ("inventory_status", "Inventory basis (strict or estimated)", "text"),
    ("inventory_source", "Inventory source", "text"),
    ("inventory_offset_days", "Inventory days after period end (signed)", "count"),
    ("rolling_level", "Annual market geography", "text"),
    ("rolling_area_id", "Annual area identifier", "id"),
    ("annual_geographic_basis", "Annual geographic selection", "text"),
    ("reporting_end", "Annual reporting period end", "date"),
    ("window_months", "Calculation window (months)", "count"),
    ("refreshed_at", "Market refresh (UTC)", "timestamp"),
    ("score_version", "Score methodology version", "text"),
    ("residential_inventory", "Applicable residential inventory", "count"),
    ("inventory_observed", "Applicable inventory observed", "date"),
    ("latest_inventory", "Latest residential inventory", "count"),
    ("latest_inventory_observed", "Latest inventory observed", "date"),
    ("residential_turnover", "Annual residential turnover (%)", "percent"),
    ("rolling_transactions", "Rolling eligible sales", "count"),
    ("distinct_sold", "Distinct residential parcels sold", "count"),
    ("ppsf_sample", "Sales with historical living area", "count"),
    ("rolling_median_price", "Rolling median price", "USD"),
    ("rolling_median_ppsf", "Rolling median price per square foot", "USD/sq ft"),
    ("annual_price_change", "Annual median price change (%)", "percent"),
    ("volume_change", "Annual volume change (%)", "percent"),
    ("three_year_change", "Three-year median price change (%)", "percent"),
    ("five_year_change", "Five-year median price change (%)", "percent"),
    ("sales_consistency", "Monthly sales consistency (0 to 1)", "fraction"),
    ("activity_score", "Market Activity Score", "score"),
    ("activity_class", "Market activity classification", "text"),
    ("data_confidence", "Data confidence", "text"),
    ("active_listings", "Upcoming active listings at refresh", "count"),
]
MARKET_FIELDS.extend(ROLLING_FIELDS)
FIELDS.extend(MARKET_FIELDS)


def safe_text(s: str) -> str:
    """Escape formula prefixes even after leading whitespace in CSV."""
    return (
        "'" + s
        if s.lstrip().startswith(("=", "+", "-", "@"))
        or s.startswith(("\t", "\r", "\n"))
        else s
    )


def export_values(r: ExportRow, stamp: datetime, origin: str) -> list[Value]:
    """Map one occurrence to approved values with explicit financial semantics."""
    exp = r.estimate_channel == "experimental"
    path = (
        "/property/"
        + (re.sub("[^a-z0-9]+", "-", (r.address or "").lower()).strip("-") or "parcel")
        + f"-{r.property_id}"
        if r.property_id
        else f"/listing/{r.listing_id}"
    )
    extras: dict[str, Value] = {
        "state": r.situs_state or "PA",
        "ad_published": r.published_at.date()
        if r.document_type == "LISTINGS" and r.published_at
        else None,
        "full_address": ", ".join(
            x
            for x in [
                r.address,
                r.postal_city or r.municipality,
                r.situs_state or "PA",
                r.zip_code,
            ]
            if x
        ),
        "parcels": " | ".join(r.parcel_ids),
        "parcel_count": len(r.parcel_ids),
        "auction_month": r.auction_date.strftime("%Y-%m"),
        "per_foot": round(r.estimate / r.living_area, 2)
        if r.estimate is not None and r.living_area
        else None,
        "experimental": "Yes" if exp else "No",
        "currency": "USD" if r.estimate is not None else None,
        "estimate_status": "available" if r.estimate is not None else "unavailable",
        "range_status": "available" if r.lower_bound is not None else "unavailable",
        "limitations": f"Retrospective market benchmark in {r.price_basis} dollars. See model-specific methodology before interpreting the point or historical error range."
        if exp
        else None,
        "generated": stamp,
        "method_url": origin + "/valuation-methodology",
        "listing_url": origin + f"/listing/{r.listing_id}",
        "property_url": origin + path,
        "ad_url": r.source_url if r.document_type == "LISTINGS" else None,
        "result_url": r.outcome_url
        or (r.source_url if r.document_type == "RESULTS" else None),
    }
    for role in [
        "plaintiffs",
        "defendants",
        "attorneys",
        "official_flags",
        "result_flags",
    ]:
        extras[role] = " | ".join(getattr(r, role) or []) or None
    for link in r.navigation().links:
        key = {"sheriff_ad": "ad_url", "sheriff_result": "result_url"}.get(
            link.provider, link.provider + "_url"
        )
        extras[key] = link.url
        extras[link.provider + "_link_type"] = link.link_type.value
    for channel in ("validated", "experimental"):
        for suffix, value in (
            ("point", r.estimate),
            ("lo", r.lower_bound),
            ("hi", r.upper_bound),
        ):
            extras[channel + "_" + suffix] = (
                value if r.estimate_channel == channel else None
            )
    result: list[Value] = []
    for key, _, unit in FIELDS:
        v: Value = extras[key] if key in extras else getattr(r, key)
        if unit == "id" and v is not None:
            v = str(v)
        result.append(v)
    return result


class Limit:
    """One process-wide configurable concurrency and sliding-minute request budget."""

    def __init__(self) -> None:
        self.lock = Lock()
        self.active = 0
        self.starts: list[float] = []

    def acquire(self) -> None:
        with self.lock:
            now = monotonic()
            self.starts = [i for i in self.starts if now - i < 60]
            if self.active >= int(os.getenv("PUBLIC_EXPORT_CONCURRENCY", "2")) or len(
                self.starts
            ) >= int(os.getenv("PUBLIC_EXPORTS_PER_MINUTE", "20")):
                raise HTTPException(
                    429,
                    "Export capacity reached. Retry in a minute.",
                    headers={"Retry-After": "60"},
                )
            self.starts.append(now)
            self.active += 1

    def release(self) -> None:
        with self.lock:
            self.active -= 1


LIMIT = Limit()


def export_response(db: Connection, req: ExportRequest) -> StreamingResponse:
    """Prepare using a repeatable-read cursor, then stream the completed bounded file."""
    LIMIT.acquire()
    file = SpooledTemporaryFile(max_size=1024 * 1024, mode="w+b")
    try:
        stamp = datetime.now(UTC)
        origin = os.getenv("PUBLIC_SITE_ORIGIN", "http://localhost:3000").rstrip("/")
        if urlsplit(origin).scheme not in {"http", "https"}:
            raise HTTPException(503, "Export origin is invalid")
        where, args = filters(req.search)
        matching_where = where
        if req.scope == "selected":
            where += " AND listing_id=ANY(:selected)"
        parameters: dict[str, object] = dict(args)
        parameters["selected"] = req.selected
        page_sql = ""
        if req.scope == "page":
            page_sql = " LIMIT :limit OFFSET :offset"
            parameters.update(
                limit=req.search.limit, offset=(req.search.page - 1) * req.search.limit
            )
        subset = f"SELECT * FROM {RESEARCH_LISTINGS} WHERE {where} ORDER BY {ORDER[req.search.sort]},listing_id{page_sql}"
        db.exec_driver_sql("SET LOCAL statement_timeout='30s'")
        count = db.execute(
            text(f"SELECT count(*) FROM ({subset}) selected"), parameters
        ).scalar_one()
        if count > int(os.getenv("PUBLIC_EXPORT_MAX_ROWS", "25000")):
            raise HTTPException(
                413, "Too many results. Narrow the month, filters or selection."
            )
        month = req.search.month or (
            str(
                db.exec_driver_sql(
                    f"SELECT max(auction_date) FROM {CALENDAR} WHERE advertised"
                ).scalar_one()
            )[:7]
            if not req.search.year and not req.search.date
            else str(req.search.date or req.search.year)
        )
        query = f"""SELECT s.*,a.land,a.building,CASE WHEN s.property_id IS NOT NULL THEN
          (SELECT count(*) FROM {DEEDS} t WHERE t.property_id=s.property_id AND t.eligibility='ELIGIBLE' AND t.price>0 AND t.sale_date<s.auction_date) END qualified_count
          FROM ({subset}) s LEFT JOIN LATERAL (SELECT land,building FROM {ASSESSMENTS} a WHERE a.property_id=s.property_id AND a.observed_on=s.assessed_on LIMIT 1) a ON true
          ORDER BY {ORDER[req.search.sort]},listing_id"""
        records = (
            ExportRow.model_validate(row)
            for row in db.execute(
                text(query).execution_options(yield_per=200), parameters
            ).mappings()
        )
        if req.format == "csv":
            stream = io.TextIOWrapper(
                file, encoding="utf-8-sig", newline="", write_through=True
            )
            try:
                writer = csv.writer(stream)
                writer.writerow([h for _, h, _ in FIELDS])
                for row in records:
                    writer.writerow(
                        [
                            safe_text(v)
                            if isinstance(v, str)
                            else v.astimezone(UTC).isoformat()
                            if isinstance(v, datetime)
                            else v.isoformat()
                            if isinstance(v, date)
                            else v
                            for v in export_values(row, stamp, origin)
                        ]
                    )
                stream.flush()
            finally:
                stream.detach()
        else:
            matching_count = (
                count
                if req.scope == "all"
                else db.execute(
                    text(f"SELECT count(*) FROM {LISTINGS} WHERE {matching_where}"),
                    args,
                ).scalar_one()
            )
            write_workbook(
                file, records, stamp, origin, req, month, count, matching_count
            )
        file.seek(0)
    except BaseException:
        file.close()
        raise
    finally:
        LIMIT.release()

    def chunks() -> Iterator[bytes]:
        try:
            while chunk := file.read(65536):
                yield chunk
        finally:
            file.close()

    name = (
        f"allegheny-sheriff-sales-{month}"
        + (
            "-filtered"
            if req.search.model_fields_set - {"month", "limit", "page"}
            else ""
        )
        + "."
        + req.format
    )
    return StreamingResponse(
        chunks(),
        media_type="text/csv; charset=utf-8"
        if req.format == "csv"
        else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f'attachment; filename="{name}"',
            "Cache-Control": "no-store",
        },
        background=BackgroundTask(file.close),
    )


def write_workbook(
    file: SpooledTemporaryFile[bytes],
    records: Iterator[ExportRow],
    stamp: datetime,
    origin: str,
    req: ExportRequest,
    month: str,
    count: int,
    matching_count: int,
) -> None:
    """Stream typed worksheets, collecting only bounded per-property summaries."""
    book = Workbook(write_only=True)
    props = book.create_sheet("Properties")
    summary = book.create_sheet("Summary")
    dictionary = book.create_sheet("Data Dictionary")
    method = book.create_sheet("Methodology")
    parties = book.create_sheet("Legal Parties")
    for sheet in (props, summary, dictionary, method, parties):
        sheet.freeze_panes = "A2"

    def heading(sheet_name: str, labels: list[str]) -> None:
        sheet = book[sheet_name]
        cells = []
        widths = {
            "Summary": [32, 55, 65],
            "Methodology": [30, 100],
            "Data Dictionary": [52, 72, 18, 18, 52, 52],
        }
        for i, label in enumerate(labels, 1):
            sheet.column_dimensions[get_column_letter(i)].width = min(
                80, max(16, len(label) + 5)
            )
            if sheet_name in widths:
                sheet.column_dimensions[get_column_letter(i)].width = widths[
                    sheet_name
                ][i - 1]
            cell = WriteOnlyCell(sheet, value=label)
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="24496B")
            cells.append(cell)
        sheet.append(cells)

    heading(
        "Legal Parties",
        [
            "Listing ID",
            "Sale number",
            "Case number",
            "Published role",
            "Published name or group",
        ],
    )
    parties.column_dimensions["E"].width = 64
    party_count = 0
    heading("Properties", [h for _, h, _ in FIELDS])
    # Bound native hyperlinks per worksheet, including future added URL columns.
    sheet_rows = 65000 // sum(unit == "url" for _, _, unit in FIELDS)
    last_col = get_column_letter(len(FIELDS))
    props.auto_filter.ref = f"A1:{last_col}{min(count, sheet_rows) + 1}"
    heading("Summary", ["Metric or group", "Value", "Population / definition"])
    heading(
        "Data Dictionary",
        ["Column", "Description", "Data type", "Unit", "Source", "Missing value"],
    )
    heading("Methodology", ["Subject", "Interpretation"])
    definitions = {
        "residential_turnover": "Distinct residential parcels sold in twelve months divided by dated residential inventory, times 100.",
        "activity_score": "Turnover decile among qualified geographic peers. Requires dated inventory and at least 20 sold parcels.",
        "data_confidence": "Evidence category based on sale samples, dated inventory and the share of active months.",
        "latest_inventory": "Most recent residential count. Applicable residential inventory supplies the period denominator.",
        "listing_id": "One public identifier for each advertised occurrence.",
        "property_id": "County property identity behind an approved single-parcel match.",
        "parcel_count": "Number of identifiers printed on the sheriff record.",
        "experimental_point": "Retrospective market-sale benchmark for the recorded model version and price basis.",
        "experimental_lo": "Lower historical error bound from the same version and calculation as the experimental point.",
        "experimental_hi": "Upper historical error bound from the same version and calculation as the experimental point.",
        "per_foot": "Displayed point divided by the dated finished living area.",
        "historical_coverage": "Share of inspected historical sales within parcel-held-out error bounds.",
        "cost_and_tax_bid": "Published costs and taxes for the entire case. Do not sum repeated parcel rows.",
        "assessed_value": "County assessment at the observation date, independent of auction and market sales.",
        "law_firm": "Only separately labelled firms qualify. Combined attorney entries remain intact in the attorney column.",
        "defendants": "Published role groups separated by |. No ownership inference.",
        "result_price": "Reported case-level outcome, which can cover multiple properties.",
        "assessed_on": "Date of the county observation used to select property features.",
        "previous_price": "Most recent eligible priced single-parcel sale before this auction.",
    }
    for key, spec in PROVIDERS.items():
        definitions[key + "_link_type"] = (
            "Resolution class: direct property, coordinates, address search, parcel search, provider homepage, official document or unavailable."
        )
        definitions[key + "_url"] = (
            f"Outbound {spec.label} destination. See its link type to identify generic search portals."
        )
    for key, label, unit in FIELDS:
        source = (
            "Valuation publication"
            if key in {k for k, _, _ in FIELDS[35:58]}
            else "Public occurrence projection and linked county records"
        )
        dictionary.append(
            [
                label,
                definitions.get(key, f"{label} as published for this occurrence."),
                "Text"
                if unit in {"id", "url", "text"}
                else "Date"
                if unit in {"date", "timestamp"}
                else "Number",
                unit,
                source,
                "Unreported, unverified or inapplicable",
            ]
        )
    unique: dict[int, PropertySummary] = {}
    towns: Counter[str] = Counter()
    statuses: Counter[str] = Counter()
    parcels = None
    area_sheet = book.create_sheet("Neighborhood Statistics")
    area_sheet.freeze_panes = "A2"
    heading("Neighborhood Statistics", [label for _, label, _ in MARKET_FIELDS[2:]])
    seen_areas: set[tuple[str | None, str | None, str | None, str | None]] = set()
    method.append(
        [
            "Neighborhood statistics",
            "Nominal recorded residential sale prices grouped by quarter. Municipality fallback applies when the neighborhood lacks five reported sales. Price per square foot requires positive assessed finished living area.",
        ]
    )
    for position, r in enumerate(records):
        if (r.rolling_area_id or r.market_area_id) and (
            r.market_level,
            r.market_area_id,
            r.rolling_level,
            r.rolling_area_id,
        ) not in seen_areas:
            seen_areas.add(
                (r.market_level, r.market_area_id, r.rolling_level, r.rolling_area_id)
            )
            area_sheet.append(
                [
                    v.astimezone(UTC).replace(tzinfo=None)
                    if isinstance(v, datetime)
                    else safe_text(v)
                    if isinstance(v, str)
                    else v
                    for v in (getattr(r, field) for field, _, _ in MARKET_FIELDS[2:])
                ]
            )
        for role_label, names in (
            ("Plaintiff", r.plaintiffs),
            ("Defendant", r.defendants),
            ("Attorney for the Plaintiff", r.attorneys),
            ("Law firm", [r.law_firm] if r.law_firm else None),
        ):
            for name in names or []:
                party_cells = []
                for party_value in (
                    str(r.listing_id),
                    r.sale_number,
                    r.case_number,
                    role_label,
                    name,
                ):
                    party_cell = WriteOnlyCell(parties, value=party_value)
                    party_cell.data_type = "s"
                    party_cell.alignment = Alignment(wrap_text=True)
                    party_cells.append(party_cell)
                parties.append(party_cells)
                party_count += 1
        if position and position % sheet_rows == 0:
            props.close()
            props = book.create_sheet(f"Properties {position // sheet_rows + 1}")
            props.freeze_panes = "A2"
            heading(props.title, [h for _, h, _ in FIELDS])
            props.auto_filter.ref = (
                f"A1:{last_col}{min(count - position, sheet_rows) + 1}"
            )
        cells = []
        for (field, _, unit), v in zip(
            FIELDS, export_values(r, stamp, origin), strict=True
        ):
            if isinstance(v, datetime):
                v = v.astimezone(UTC).replace(tzinfo=None)
            cell = WriteOnlyCell(
                props,
                value=float(v)
                if isinstance(v, Decimal)
                else datetime.combine(v, datetime.min.time())
                if isinstance(v, date) and not isinstance(v, datetime)
                else v,
            )
            if isinstance(v, str):
                if field in {
                    "comments",
                    "result_comments",
                    "plaintiffs",
                    "defendants",
                    "attorneys",
                    "case_caption",
                }:
                    cell.alignment = Alignment(wrap_text=True, vertical="top")
                cell.data_type = "s"
                provider = (
                    RESEARCH_KEYS.get(field.removesuffix("_url"))
                    if field.endswith("_url")
                    else None
                )
                if provider is not None:
                    cell.hyperlink = v
                    cell.value = provider.label
                    cell.style = "Hyperlink"
                elif unit == "url" and (
                    v.startswith(origin + "/")
                    or urlsplit(v).hostname
                    in {"sheriffalleghenycounty.com", "www.sheriffalleghenycounty.com"}
                    and urlsplit(v).scheme == "https"
                ):
                    cell.hyperlink = v
            if unit.startswith("USD"):
                cell.number_format = '"$"#,##0.00'
            if unit == "date":
                cell.number_format = "yyyy-mm-dd"
            if unit == "fraction":
                cell.number_format = "0.0%"
            cells.append(cell)
        props.append(cells)
        if r.property_id:
            unique[r.property_id] = PropertySummary(
                r.estimate,
                r.estimate_channel,
                r.price_basis,
                r.model_version,
                r.assessed_value,
                r.living_area,
            )
        towns[r.municipality or "Unknown"] += 1
        # Keep the original machine codes in the CSV and workbook data columns.
        statuses[
            "Advertised" if r.status == "ACTIVE" else (r.status or "Unknown").title()
        ] += 1
        if len(r.parcel_ids) > 1:
            if parcels is None:
                parcels = book.create_sheet("Associated Parcels")
                heading("Associated Parcels", ["Listing ID", "Reported parcel ID"])
            for pin in r.parcel_ids:
                cell = WriteOnlyCell(parcels, value=pin)
                cell.data_type = "s"
                parcels.append([str(r.listing_id), cell])
    parties.auto_filter.ref = f"A1:E{party_count + 1}"
    valued = [r for r in unique.values() if r.estimate is not None]
    for label, value, meaning in [
        ("Generated UTC", stamp.isoformat(), "Export snapshot"),
        ("Auction period", month, "Selected search period"),
        ("Scope", req.scope, "Exported population"),
        (
            "Filters",
            req.search.model_dump_json(exclude_none=True),
            "Includes ordering and pagination",
        ),
        (
            "All matching listings",
            matching_count,
            "Public search before the page or selection constraint",
        ),
        (
            "Listings",
            count,
            "Occurrences across the numbered Properties sheets in search order",
        ),
        ("Unique properties", len(unique), "Distinct verified property IDs"),
        ("With estimate", len(valued), "Distinct verified properties"),
        ("Without estimate", len(unique) - len(valued), "Distinct verified properties"),
        (
            "Coverage",
            len(valued) / len(unique) if unique else None,
            "With estimate / unique verified properties",
        ),
    ]:
        if label == "Coverage":
            pct = WriteOnlyCell(
                summary, value=len(valued) / len(unique) if unique else None
            )
            pct.number_format = "0.0%"
            summary.append([label, pct, meaning])
        else:
            summary.append([label, value, meaning])
    groups: dict[tuple[str | None, str | None, str | None], list[Decimal]] = (
        defaultdict(list)
    )
    for record in valued:
        if record.estimate is not None:
            groups[
                (record.estimate_channel, record.price_basis, record.model_version)
            ].append(record.estimate)
    for group, prices in groups.items():
        for label, metric in [
            ("Mean estimate", mean(prices)),
            ("Median estimate", median(prices)),
        ]:
            summary.append(
                [
                    label,
                    metric,
                    "Distinct properties · "
                    + " / ".join(v or "unspecified" for v in group),
                ]
            )
    for attr, label in [
        ("living_area", "Median finished sq ft"),
        ("assessed_value", "Median assessed USD"),
    ]:
        vals = [
            getattr(r, attr) for r in unique.values() if getattr(r, attr) is not None
        ]
        summary.append(
            [
                label,
                median(vals) if vals else None,
                "Distinct properties with observations",
            ]
        )
    for label, counts in [("Municipality", towns), ("Auction status", statuses)]:
        for name, n in sorted(counts.items()):
            summary.append([label + ": " + name, n, "Listing occurrences"])
    for name, v in [
        (
            "Sources",
            "Published sheriff advertisements/results, county assessments and classified deed observations.",
        ),
        (
            "Auction status",
            "The printed status describes the reported case. Verify current terms with the official source.",
        ),
        (
            "Experimental benchmark",
            "Compare only within the same version and price basis. Experimental quantile80 bounds are model-derived and do not guarantee coverage. Nearby sales count candidates, with up to 20 selected for local summaries.",
        ),
        (
            "Historical range",
            "For parcel_weighted_log_errors_v1: signed 10th/90th percentile historical errors, equal weights per eligible sheriff-linked parcel, excluding the subject. Future coverage is uncertain.",
        ),
        (
            "Limitations",
            "For the countywide size model, overestimation was observed on sheriff-linked properties. Location, renovations, condition and occupancy are omitted.",
        ),
        (
            "Independent research",
            "Check original sources before making financial decisions. Case amounts may cover multiple parcels.",
        ),
        ("Methodology", origin + "/valuation-methodology"),
    ]:
        method.append([name, v])
    book.save(file)
