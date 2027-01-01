"""Public FastAPI application. Configure only PUBLIC_DATABASE_URL in this process."""

import os
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from datetime import date
from decimal import Decimal
from typing import Annotated, Literal

import httpx
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import SQLAlchemyError

from .documents import available_advertisement
from .exports import ExportRequest, export_response
from .models import (
    FACETS,
    AreaOverlay,
    AreaQuarter,
    Assessment,
    Auction,
    Card,
    Comparable,
    Deed,
    Detail,
    MapPage,
    Marker,
    Page,
    Place,
    ResearchDetail,
    ResearchRow,
    RollingMarket,
    Search,
    SitemapRecord,
    StatusGroup,
    Valuation,
)
from .queries import (
    ASSESSMENTS,
    CALENDAR,
    DEEDS,
    LISTINGS,
    ORDER,
    RESEARCH_LISTINGS,
    STATUS_CODE,
    columns,
    filters,
    rows,
)

MARKET_STATISTICS = "sheriff_sale_public.market_quarterly_statistics"
MARKET_AREAS = "sheriff_sale_public.listing_market_areas"


def create_app(engine: Engine | None = None) -> FastAPI:
    """Create an independent read service with an injectable database pool."""

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        configured = engine
        if configured is None and (dsn := os.getenv("PUBLIC_DATABASE_URL")):
            configured = create_engine(
                dsn,
                pool_size=3,
                max_overflow=1,
                pool_timeout=3,
                pool_pre_ping=True,
                isolation_level="REPEATABLE READ",
                connect_args={
                    "connect_timeout": 4,
                    # The publication's expanded joins can trigger seconds of JIT
                    # compilation on bounded searches. Scope this to the API pool.
                    "options": "-c default_transaction_read_only=on -c statement_timeout=4500 -c timezone=America/New_York -c jit=off",
                },
            )
        app.state.engine = configured
        try:
            yield
        finally:
            if configured is not None and engine is None:
                configured.dispose()

    app = FastAPI(
        title="Sheriff sale research API",
        version="1.0",
        lifespan=lifespan,
        docs_url="/api/docs",
        openapi_url="/api/openapi.json",
        redoc_url=None,
    )
    app.add_middleware(GZipMiddleware, minimum_size=1024)

    @app.exception_handler(SQLAlchemyError)
    async def database_failure(request: Request, exc: SQLAlchemyError) -> JSONResponse:
        return JSONResponse(
            {"detail": "Publication temporarily unavailable"},
            503,
            headers={"Retry-After": "30"},
        )

    @app.exception_handler(RequestValidationError)
    async def invalid_request(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        return JSONResponse({"detail": "Invalid request parameters"}, 422)

    def connection(request: Request, response: Response) -> Iterator[Connection]:
        pool: Engine | None = request.app.state.engine
        if pool is None:
            raise HTTPException(503, "Publication is not configured")
        response.headers["Cache-Control"] = "no-store"
        with pool.connect() as db:
            if os.getenv("PUBLIC_EXPERIMENTAL_ESTIMATES") == "1":
                db.exec_driver_sql("SET LOCAL sheriff.experimental='on'")
            yield db

    router = APIRouter(prefix="/api/v1")
    DB = Annotated[Connection, Depends(connection, scope="function")]
    Filters = Annotated[Search, Query()]

    @router.get("/listings/{listing_id}/market")
    def listing_market(db: DB, listing_id: int) -> list[AreaQuarter]:
        """Prefer the neighborhood if the latest quarter meets the public sample threshold."""
        relation = MARKET_STATISTICS
        return rows(
            db,
            AreaQuarter,
            f"""WITH preferred AS (
            SELECT s.geography,s.area_id FROM {MARKET_AREAS} l
            JOIN {relation} s ON ((s.geography='neighborhood' AND s.area_id=l.neighborhood)
                OR (s.geography='municipality' AND s.area_id=l.municipality))
            WHERE l.listing_id=:id AND s.sale_quarter=(SELECT max(sale_quarter) FROM {relation} WHERE geography='county')
            ORDER BY (s.geography='neighborhood') DESC LIMIT 1)
            SELECT {columns(AreaQuarter)} FROM {relation} JOIN preferred USING(geography,area_id)
            ORDER BY sale_quarter DESC LIMIT 24""",
            {"id": listing_id},
        )

    @router.get("/rolling-periods")
    def rolling_periods(db: DB) -> list[date]:
        """Historical annual inventory observations and the latest defensible sales period."""
        relation = LISTINGS.rsplit(".", 1)[0] + ".rolling_market_history"
        return [
            r[0]
            for r in db.execute(
                text(f"SELECT DISTINCT reporting_end FROM {relation} ORDER BY 1 DESC")
            )
        ]

    @router.get("/rolling-market/{geography}")
    def rolling_map(
        db: DB,
        geography: Literal["county", "municipality", "neighborhood", "tract", "zcta"],
        end: date | None = None,
    ) -> list[RollingMarket]:
        """Read annual observations at one geography and reporting date."""
        schema = LISTINGS.rsplit(".", 1)[0]
        source = schema + (
            ".dashboard_market_current" if end is None else ".rolling_market_history"
        )
        where = "geography=:level AND window_months=12"
        params: dict[str, str | int | float | Decimal | bool | date] = {
            "level": geography
        }
        if end is not None:
            where += " AND reporting_end=:end"
            params["end"] = end
        fields = ", ".join(
            (
                {
                    "inventory_status": "CASE WHEN inventory_observed IS NULL THEN 'Unavailable' ELSE 'Strict' END inventory_status",
                    "inventory_offset_days": "inventory_observed-reporting_end inventory_offset_days",
                    "inventory_source": "CASE WHEN inventory_observed IS NOT NULL THEN 'Allegheny County Property Assessments (WPRDC)' END inventory_source",
                }.get(k, k)
                if end is not None
                else k
            )
            for k in RollingMarket.model_fields
            if k not in {"rolling_level", "rolling_area_id", "active_listings"}
        )
        active = "active_listings" if end is None else "NULL::integer active_listings"
        return rows(
            db,
            RollingMarket,
            f"SELECT geography rolling_level,area_id rolling_area_id,{fields},{active} FROM {source} WHERE {where} ORDER BY area_id",
            params,
        )

    @router.get("/listings/{listing_id}/rolling-market")
    def rolling_listing(db: DB, listing_id: int) -> list[RollingMarket]:
        """Return the defensible annual geography or an empty list for an unmatched parcel."""
        return rows(
            db,
            RollingMarket,
            f"SELECT {columns(RollingMarket)} FROM {LISTINGS} WHERE listing_id=:id AND rolling_area_id IS NOT NULL",
            {"id": listing_id},
        )

    @router.get("/market-overlay/{geography}")
    def market_overlay(
        db: DB, geography: Literal["municipality", "neighborhood", "tract", "zcta"]
    ) -> list[AreaOverlay]:
        """Compare the latest common quarter with the same quarter of earlier years."""
        relation = MARKET_STATISTICS
        return rows(
            db,
            AreaOverlay,
            f"""WITH periods AS MATERIALIZED
            (SELECT * FROM {relation} WHERE geography=:level), current_period AS
            (SELECT max(sale_quarter) period FROM {relation} WHERE geography='county')
            SELECT c.*,
            CASE WHEN least(c.transactions,p1.transactions)>=20 THEN 100*(c.median_price/nullif(p1.median_price,0)-1) END change_1y,
            CASE WHEN least(c.transactions,p3.transactions)>=20 THEN 100*(c.median_price/nullif(p3.median_price,0)-1) END change_3y,
            CASE WHEN least(c.transactions,p5.transactions)>=20 THEN 100*(c.median_price/nullif(p5.median_price,0)-1) END change_5y
            FROM periods c CROSS JOIN current_period
            LEFT JOIN periods p1 ON p1.area_id=c.area_id AND p1.sale_quarter=(left(c.sale_quarter,4)::int-1)::text||right(c.sale_quarter,2)
            LEFT JOIN periods p3 ON p3.area_id=c.area_id AND p3.sale_quarter=(left(c.sale_quarter,4)::int-3)::text||right(c.sale_quarter,2)
            LEFT JOIN periods p5 ON p5.area_id=c.area_id AND p5.sale_quarter=(left(c.sale_quarter,4)::int-5)::text||right(c.sale_quarter,2)
            WHERE c.sale_quarter=period ORDER BY c.area_id""",
            {"level": geography},
        )

    @router.get("/market/{geography}/{area_id}")
    def market_history(
        db: DB,
        geography: Literal["county", "municipality", "neighborhood", "tract", "zcta"],
        area_id: str,
    ) -> list[AreaQuarter]:
        """Read precomputed quarterly nominal sales for one identified area."""
        return rows(
            db,
            AreaQuarter,
            f"SELECT {columns(AreaQuarter)} FROM {MARKET_STATISTICS} "
            "WHERE geography=:level AND area_id=:identifier ORDER BY sale_quarter DESC LIMIT 120",
            {"level": geography, "identifier": area_id},
        )

    @router.get("/health")
    def health(db: DB, response: Response) -> dict[str, str]:
        """Check that the publication is readable."""
        db.execute(text(f"SELECT 1 FROM {CALENDAR} LIMIT 1"))
        response.headers["Cache-Control"] = "no-store"
        return {"status": "ok"}

    @router.get("/auctions")
    def auctions(db: DB) -> list[Auction]:
        """Calendar of published dates with property records."""
        return rows(
            db,
            Auction,
            f"SELECT {columns(Auction)} FROM {CALENDAR} ORDER BY auction_date DESC LIMIT 1200",
        )

    @router.get("/auctions/latest")
    def latest(db: DB) -> Auction:
        """Latest available advertisement cycle by printed auction date."""
        result = rows(
            db,
            Auction,
            f"SELECT {columns(Auction)} FROM {CALENDAR} WHERE advertised ORDER BY auction_date DESC LIMIT 1",
        )
        if not result:
            raise HTTPException(404, "No published advertisement")
        return result[0]

    @router.get("/auctions/{auction_date}")
    def auction(auction_date: date, db: DB) -> Auction:
        """Look up one calendar date."""
        result = rows(
            db,
            Auction,
            f"SELECT {columns(Auction)} FROM {CALENDAR} WHERE auction_date=:d",
            {"d": auction_date},
        )
        if not result:
            raise HTTPException(404, "Unknown auction")
        return result[0]

    @router.get("/listings/count")
    def matching_count(search: Filters, db: DB) -> int:
        """Preview a draft search without loading cards or map points."""
        where, args = filters(search)
        return int(
            db.execute(
                text(
                    f"SELECT count(DISTINCT listing_id) FROM {LISTINGS} WHERE {where}"
                ),
                args,
            ).scalar_one()
        )

    @router.get("/listings")
    def listings(search: Filters, db: DB) -> Page:
        """Search published occurrences with a stable order across pages."""
        # One occurrence per listing_id, even for multi-parcel cases. Use the
        # publication's resolved status, never the original notice or outcome text.
        where, args = filters(search.model_copy(update={"status": None}))
        groups = rows(
            db,
            StatusGroup,
            f"""SELECT {STATUS_CODE} AS code, count(DISTINCT listing_id) AS occurrences,
                       max(updated_at) AS updated
                FROM {LISTINGS} WHERE {where} GROUP BY 1""",
            args,
        )
        counts = {group.code: group.occurrences for group in groups}
        code = (search.status or "all").upper()
        total = sum(counts.values()) if code == "ALL" else counts.get(code, 0)
        where, args = filters(search)
        offset = (search.page - 1) * search.limit
        args.update(limit=search.limit, offset=offset)
        items = (
            []
            if offset >= total
            else rows(
                db,
                Card,
                f"SELECT {columns(Card)} FROM {LISTINGS} WHERE {where} ORDER BY {ORDER[search.sort]},listing_id LIMIT :limit OFFSET :offset",
                args,
            )
        )
        return Page(
            items=items,
            total=total,
            page=search.page,
            limit=search.limit,
            status_counts=counts,
            latest_record_update=max(
                (g.updated for g in groups if g.updated), default=None
            ),
        )

    @router.get("/map/properties")
    def markers(search: Filters, db: DB) -> MapPage:
        """Return up to 500 points matching the same filters as the list."""
        where, args = filters(search)
        items = rows(
            db,
            Marker,
            f"SELECT {columns(Marker)} FROM {LISTINGS} WHERE {where} AND longitude IS NOT NULL ORDER BY auction_date DESC,listing_id LIMIT 501",
            args,
        )
        return MapPage(items=items[:500], truncated=len(items) > 500)

    def detail(
        db: Connection, key: Literal["property_id", "listing_id"], identity: int
    ) -> Detail:
        result = rows(
            db,
            Detail,
            f"SELECT {columns(Detail)} FROM {LISTINGS} WHERE {key}=:id ORDER BY auction_date DESC,listing_id LIMIT 1",
            {"id": identity},
        )
        if not result:
            raise HTTPException(404, "Property record unavailable")
        return result[0]

    @router.post("/listings/export")
    def download(request: ExportRequest, db: DB) -> StreamingResponse:
        """Download the intersection of current search, selected scope and public fields."""
        return export_response(db, request)

    def research_detail(
        db: Connection, key: Literal["listing_id", "property_id"], identity: int
    ) -> ResearchDetail:
        records = rows(
            db,
            ResearchRow,
            f"SELECT {columns(ResearchRow)} FROM {RESEARCH_LISTINGS} WHERE {key}=:id ORDER BY auction_date DESC, listing_id LIMIT 1",
            {"id": identity},
        )
        if not records:
            raise HTTPException(404, "Property record unavailable")
        row = records[0]
        if row.document_type == "LISTINGS" and row.source_url:
            with httpx.Client(timeout=3.0) as client:
                row.source_url = available_advertisement(row.source_url, client)
        navigation = row.navigation()
        return ResearchDetail(
            **row.model_dump(),
            research_links=navigation.links,
            research_address=navigation.full_address,
            research_parcel_id=navigation.parcel_id,
        )

    @router.get("/listings/{listing_id}")
    def listing(listing_id: int, db: DB) -> ResearchDetail:
        """Original occurrence, current evidence and separately reported outcome."""
        return research_detail(db, "listing_id", listing_id)

    @router.get("/properties/{property_id}")
    def property_detail(property_id: int, db: DB) -> ResearchDetail:
        """Most recent appearance for a verified county property."""
        return research_detail(db, "property_id", property_id)

    @router.get("/properties/{property_id}/valuation")
    def valuation(property_id: int, db: DB) -> Valuation:
        """Return stored prediction metadata, including explicit nulls."""
        return Valuation.model_validate(
            detail(db, "property_id", property_id), from_attributes=True
        )

    Offset = Annotated[int, Query(ge=0, le=10000)]

    @router.get("/properties/{property_id}/transactions")
    def transactions(property_id: int, db: DB, offset: Offset = 0) -> list[Deed]:
        """Page through released deed observations by recency."""
        detail(db, "property_id", property_id)
        return rows(
            db,
            Deed,
            f"SELECT {columns(Deed)} FROM {DEEDS} WHERE property_id=:id ORDER BY sale_date DESC NULLS LAST,transaction_id LIMIT 50 OFFSET :offset",
            {"id": property_id, "offset": offset},
        )

    @router.get("/properties/{property_id}/assessments")
    def assessments(property_id: int, db: DB, offset: Offset = 0) -> list[Assessment]:
        """Page through assessment releases and observed county values."""
        detail(db, "property_id", property_id)
        return rows(
            db,
            Assessment,
            f"SELECT DISTINCT {columns(Assessment)} FROM {ASSESSMENTS} WHERE property_id=:id ORDER BY observed_on DESC LIMIT 50 OFFSET :offset",
            {"id": property_id, "offset": offset},
        )

    @router.get("/properties/{property_id}/auctions")
    def history(property_id: int, db: DB, offset: Offset = 0) -> list[Detail]:
        """Historical appearances of this verified parcel."""
        detail(db, "property_id", property_id)
        return rows(
            db,
            Detail,
            f"SELECT {columns(Detail)} FROM {LISTINGS} WHERE property_id=:id ORDER BY auction_date DESC,listing_id LIMIT 50 OFFSET :offset",
            {"id": property_id, "offset": offset},
        )

    @router.get("/properties/{property_id}/comparables")
    def comparables(property_id: int, db: DB) -> list[Comparable]:
        """Up to five similar distinct parcels with eligible single-parcel deeds."""
        subject = detail(db, "property_id", property_id)
        if (
            not subject.living_area
            or not subject.municipality
            or not subject.property_use
        ):
            return []
        return rows(
            db,
            Comparable,
            f"""SELECT * FROM (SELECT DISTINCT ON (l.property_id)
            l.property_id,l.address,l.living_area,t.sale_date,t.price FROM {LISTINGS} l
            JOIN {DEEDS} t ON t.property_id=l.property_id AND t.eligibility='ELIGIBLE' AND t.price>0
            WHERE l.property_id<>:id AND lower(l.municipality)=lower(:muni) AND l.property_use=:use
              AND l.living_area BETWEEN :area*0.8 AND :area*1.2
              AND t.sale_date BETWEEN CAST(:auction AS date)-interval '2 years' AND CAST(:auction AS date)-1
            ORDER BY l.property_id,t.sale_date DESC,t.transaction_id DESC,l.auction_date DESC,l.listing_id) c
            ORDER BY abs(living_area-:area),sale_date DESC,property_id LIMIT 5""",
            {
                "id": property_id,
                "muni": subject.municipality,
                "use": subject.property_use,
                "area": subject.living_area,
                "auction": subject.auction_date,
            },
        )

    @router.get("/filters")
    def facets(db: DB) -> dict[str, list[str]]:
        """Return categorical choices actually present in the publication."""
        choices = {
            **FACETS,
            "saleType": "sale_type_original",
            "category": "foreclosure_category",
        }
        # Scan the joined publication once on a metadata cache miss. Only the
        # static allowlist above contributes identifiers to this projection.
        projection = ", ".join(
            f"(array_agg(DISTINCT {column} ORDER BY {column}) "
            f"FILTER (WHERE {column} IS NOT NULL))[1:500]"
            for column in choices.values()
        )
        values = db.execute(text(f"SELECT {projection} FROM {LISTINGS}")).one()
        return {
            name: [str(v) for v in options or ()]
            for name, options in zip(choices, values, strict=True)
        }

    @router.get("/municipalities")
    def places(
        db: DB, kind: Literal["municipality", "zip_code"] = "municipality"
    ) -> list[Place]:
        """Publish geography counts for archive navigation."""
        return rows(
            db,
            Place,
            f"SELECT lower({kind}) AS name,count(*) AS count FROM {LISTINGS} WHERE {kind} IS NOT NULL GROUP BY 1 ORDER BY 1 LIMIT 1000",
        )

    @router.get("/search/suggestions")
    def suggestions(
        db: DB, q: Annotated[str, Query(min_length=2, max_length=120)]
    ) -> list[str]:
        """Suggest published addresses within a fixed result budget."""
        return [
            str(v)
            for v in db.execute(
                text(
                    f"SELECT DISTINCT address FROM {LISTINGS} WHERE strpos(lower(address),lower(:q))>0 ORDER BY 1 LIMIT 8"
                ),
                {"q": q},
            ).scalars()
        ]

    @router.get("/sitemap/count")
    def sitemap_count(db: DB) -> int:
        """Count canonical IDs with public address content."""
        return int(
            db.execute(
                text(
                    f"SELECT count(DISTINCT property_id) FROM {LISTINGS} WHERE address IS NOT NULL"
                )
            ).scalar_one()
        )

    @router.get("/sitemap/properties")
    def sitemap_records(
        db: DB, page: Annotated[int, Query(ge=1, le=10000)] = 1
    ) -> list[SitemapRecord]:
        """Fetch a shard of up to 1,000 canonical property records."""
        return rows(
            db,
            SitemapRecord,
            f"""SELECT DISTINCT ON (property_id) property_id,address FROM {LISTINGS}
            WHERE property_id IS NOT NULL AND address IS NOT NULL
            ORDER BY property_id,auction_date DESC,listing_id LIMIT 1000 OFFSET :offset""",
            {"offset": (page - 1) * 1000},
        )

    app.include_router(router)
    return app


app = create_app()
