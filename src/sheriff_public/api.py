"""Public FastAPI application. Configure only PUBLIC_DATABASE_URL in this process."""

import os
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import SQLAlchemyError

from .exports import ExportRequest, export_response
from .models import (
    FACETS,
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
    Search,
    SitemapRecord,
    Valuation,
)
from .queries import (
    ASSESSMENTS,
    CALENDAR,
    DEEDS,
    LISTINGS,
    ORDER,
    RESEARCH_LISTINGS,
    columns,
    filters,
    rows,
)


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
                    "options": "-c default_transaction_read_only=on -c statement_timeout=4500 -c timezone=America/New_York",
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

    @router.get("/listings")
    def listings(search: Filters, db: DB) -> Page:
        """Search published occurrences with a stable order across pages."""
        where, args = filters(search)
        total = int(
            db.execute(
                text(f"SELECT count(*) FROM {LISTINGS} WHERE {where}"), args
            ).scalar_one()
        )
        args.update(limit=search.limit, offset=(search.page - 1) * search.limit)
        items = rows(
            db,
            Card,
            f"SELECT {columns(Card)} FROM {LISTINGS} WHERE {where} ORDER BY {ORDER[search.sort]},listing_id LIMIT :limit OFFSET :offset",
            args,
        )
        return Page(items=items, total=total, page=search.page, limit=search.limit)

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
        return {
            name: [
                str(v)
                for v in db.execute(
                    text(
                        f"SELECT DISTINCT {col} FROM {LISTINGS} WHERE {col} IS NOT NULL ORDER BY 1 LIMIT 500"
                    )
                ).scalars()
            ]
            for name, col in FACETS.items()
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
