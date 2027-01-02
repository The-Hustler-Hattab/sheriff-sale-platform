"""Parameterized, bounded reads from the publication schema."""

import os
from datetime import date
from decimal import Decimal

from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.engine import Connection

from .models import FACETS, RANGES, Search, Sort

type Param = str | int | float | Decimal | bool | date
type Params = dict[str, Param]
LISTINGS = "sheriff_sale_public.rolling_market_listings"
LOCAL_AVM = os.getenv("PUBLIC_AVM_LOCAL") == "1"
RELEASE_AVM = os.getenv("PUBLIC_AVM_RELEASE") == "1"
if LOCAL_AVM and RELEASE_AVM:
    raise RuntimeError("Choose one AVM source")
AVM = LOCAL_AVM or RELEASE_AVM
if LOCAL_AVM:
    LISTINGS = "sheriff_sale_public.avm_listings"
elif RELEASE_AVM:
    LISTINGS = "sheriff_sale_public.avm_release_listings"
RESEARCH_LISTINGS = LISTINGS
CALENDAR = "sheriff_sale_public.calendar"
STATUS_CODE = "coalesce(nullif(upper(trim(status)), ''), 'UNKNOWN')"
DEEDS = "sheriff_sale_public.deeds"
ASSESSMENTS = "sheriff_sale_public.assessments"
ORDER = {
    Sort.ESTIMATE: "estimate DESC NULLS LAST",
    Sort.RECENT: "auction_date DESC",
    Sort.ADDRESS: "lower(address) ASC NULLS LAST",
    Sort.ASSESSMENT: "assessed_value DESC NULLS LAST",
    Sort.AREA: "living_area DESC NULLS LAST",
}


def columns(model: type[BaseModel]) -> str:
    """Build a select list solely from the static response contract."""
    return ", ".join(
        k
        for k in model.model_fields
        if AVM or k not in {"comp_count", "evidence_quality"}
    )


def rows[T: BaseModel](
    connection: Connection, model: type[T], query: str, params: Params | None = None
) -> list[T]:
    """Validate selected public rows before they reach the HTTP boundary."""
    return [
        model.model_validate(row)
        for row in connection.execute(text(query), params or {}).mappings()
    ]


def filters(search: Search) -> tuple[str, Params]:
    """Produce conjunctions only from static fields and parameterized values."""
    clauses: list[str] = []
    args: Params = {}
    if not any([search.month, search.year, search.date]):
        clauses.append(
            f"auction_date >= date_trunc('month',(SELECT max(auction_date) FROM {CALENDAR} WHERE advertised))::date AND auction_date < (date_trunc('month',(SELECT max(auction_date) FROM {CALENDAR} WHERE advertised))+interval '1 month')::date"
        )
    if search.month and search.month != "all":
        clauses.append(
            "auction_date >= :start AND auction_date < CAST(:start AS date)+interval '1 month'"
        )
        args["start"] = date.fromisoformat(search.month + "-01")
    if search.year:
        clauses.append("auction_date BETWEEN :jan AND :dec")
        args.update(jan=date(search.year, 1, 1), dec=date(search.year, 12, 31))
    if search.date:
        clauses.append("auction_date=:auction")
        args["auction"] = search.date
    if search.q:
        clauses.append(
            "strpos(lower(concat_ws(' ',address,municipality,zip_code,county_parid,parcel_ids::text)),lower(:q))>0"
        )
        args["q"] = search.q.strip()
    for key, expression in {
        "saleType": "concat_ws(' ',sale_type_original,replace(sale_type,'_',' '))",
        "category": "foreclosure_category",
        "caseNumber": "case_number",
        "plaintiff": "plaintiffs::text",
        "defendant": "defendants::text",
        "attorney": "concat_ws(' ',attorneys::text,law_firm)",
    }.items():
        if term := getattr(search, key):
            partial_match = f"strpos(lower({expression}),lower(:{key}))>0"
            if key == "saleType":
                # Published labels match exactly. Older shared links may contain a partial term.
                clauses.append(
                    f"(lower(sale_type_original)=lower(:saleType) OR ({partial_match} "
                    f"AND NOT EXISTS (SELECT 1 FROM {LISTINGS} choices "
                    "WHERE lower(choices.sale_type_original)=lower(:saleType))))"
                )
            else:
                clauses.append(partial_match)
            args[key] = term.strip()
    for name, column in FACETS.items():
        value = getattr(search, name)
        if name == "status":
            if search.status and search.status.upper() != "ALL":
                clauses.append(f"{STATUS_CODE}=:status")
                args[name] = search.status.upper()
        elif value is not None:
            clauses.append(f"lower({column})=lower(:{name})")
            args[name] = value
    for name, column in RANGES.items():
        for suffix, operator in (("Min", ">="), ("Max", "<=")):
            key = name + suffix
            value = getattr(search, key)
            if value is not None:
                clauses.append(f"{column}{operator}:{key}")
                args[key] = value
    if search.areaLevel and search.areaCode:
        areas = LISTINGS.rsplit(".", 1)[0] + ".listing_market_areas"
        clauses.append(
            f"listing_id IN (SELECT listing_id FROM {areas} WHERE {search.areaLevel}=:area_code)"
        )
        args["area_code"] = search.areaCode
    if search.scored is not None:
        clauses.append(
            "activity_score IS NOT NULL" if search.scored else "activity_score IS NULL"
        )
    if search.marketAvailable is not None:
        clauses.append(
            "market_period IS NOT NULL"
            if search.marketAvailable
            else "market_period IS NULL"
        )
    if search.ranged is not None:
        clauses.append(
            "lower_bound IS NOT NULL" if search.ranged else "lower_bound IS NULL"
        )
    if search.valued is not None:
        clauses.append("estimate IS NOT NULL" if search.valued else "estimate IS NULL")
    if search.garage is not None:
        clauses.append("garage_spaces>0" if search.garage else "garage_spaces=0")
    for key, expression in (
        ("stories", "stories="),
        ("previousFrom", "previous_date>="),
        ("previousTo", "previous_date<="),
    ):
        value = getattr(search, key)
        if value is not None:
            clauses.append(expression + ":" + key)
            args[key] = value
    if search.bbox:
        args.update(
            zip(
                ("west", "south", "east", "north"),
                map(float, search.bbox.split(",")),
                strict=True,
            )
        )
        clauses.append(
            "longitude BETWEEN :west AND :east AND latitude BETWEEN :south AND :north"
        )
    return " AND ".join(clauses) or "true", args
