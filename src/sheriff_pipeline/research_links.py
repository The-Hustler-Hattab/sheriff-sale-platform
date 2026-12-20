"""Private operations for attested provider mappings and measured public link coverage."""

import argparse
import csv
import io
import json
import os
from collections import Counter, defaultdict
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Literal, TypedDict

from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Connection, make_url

from sheriff_public.research import PROVIDERS, Site, enabled, resolve, verified_id

PUBLIC = "sheriff_sale_public.research_listings"
PRIVATE = "sheriff_sale_platform"
OCCURRENCES = "sheriff_sale_public.occurrences"


class MappingConflict(ValueError):
    """A proposed mapping disagrees with the current verified identity."""


class Mapping(BaseModel):
    """An operator's attestation that a provider record represents the exact parcel and unit."""

    model_config = ConfigDict(extra="forbid")
    property_id: int = Field(gt=0)
    county_parid: str = Field(pattern=r"^[0-9]{4}[A-Z][0-9]{11}$")
    provider: Literal["zillow", "redfin", "realtor", "homes"]
    url: str = Field(min_length=8, max_length=2048)
    verification_source: str = Field(min_length=3, max_length=300)
    match_method: Literal["manual", "authorized_feed"]
    verified_at: datetime
    is_active: bool = True

    @field_validator("verified_at")
    @classmethod
    def dated(cls, value: datetime) -> datetime:
        """Require a dated attestation."""
        if value.tzinfo is None or value > datetime.now(UTC):
            raise ValueError("Provide a timezone-aware verification date in the past")
        return value


@contextmanager
def database() -> Iterator[Connection]:
    """Use only an explicitly selected local development publisher."""
    url = make_url(os.getenv("RESEARCH_DATABASE_URL", "postgresql://unconfigured"))
    if (
        os.getenv("RESEARCH_ENVIRONMENT") != "development"
        or url.host not in {"127.0.0.1", "::1", "localhost"}
        or not url.drivername.startswith("postgresql")
    ):
        raise ValueError(
            "Set RESEARCH_ENVIRONMENT=development and a loopback RESEARCH_DATABASE_URL"
        )
    engine = create_engine(url)
    try:
        with engine.begin() as c:
            yield c
    finally:
        engine.dispose()


def save(c: Connection, m: Mapping, force: bool = False) -> str:
    """Serialize edits and preserve previous attestations. Reject ambiguous or reused IDs."""
    external = verified_id(m.provider, m.url)
    p = {**m.model_dump(), "external": external}
    c.execute(text("SELECT pg_advisory_xact_lock(918756128)"))
    current = (
        c.execute(
            text(
                f"SELECT * FROM {PRIVATE}.property_external_links WHERE provider=:provider AND property_id=:property_id AND retired_at IS NULL FOR UPDATE"
            ),
            p,
        )
        .mappings()
        .one_or_none()
    )
    if not m.is_active:
        if current is None:
            return "unchanged"
        if current["county_parid"] != m.county_parid or current["url"] != m.url:
            raise ValueError(
                "Disable the current mapping for this exact parcel and URL"
            )
        c.execute(
            text(
                f"UPDATE {PRIVATE}.property_external_links SET retired_at=now() WHERE id=:id"
            ),
            {"id": current["id"]},
        )
        log(
            c,
            "disable",
            "success",
            json.dumps(
                {
                    "mapping_id": current["id"],
                    "verification_source": m.verification_source,
                    "match_method": m.match_method,
                    "verified_at": m.verified_at.isoformat(),
                },
                ensure_ascii=False,
            ),
        )
        return "disabled"
    valid = (
        c.execute(
            text(
                f"SELECT DISTINCT county_parid FROM {OCCURRENCES} WHERE property_id=:property_id"
            ),
            p,
        )
        .scalars()
        .all()
    )
    if valid != [m.county_parid]:
        raise ValueError("No unambiguous published property and parcel match")
    if current and all(
        current[k] == p[k]
        for k in (
            "url",
            "verified_at",
            "county_parid",
            "verification_source",
            "match_method",
        )
    ):
        return "unchanged"
    if current and m.verified_at < current["verified_at"]:
        raise ValueError("Verification predates the current attestation")
    if current and not force:
        raise MappingConflict(
            "Existing verified mapping differs. Review it before using --force"
        )
    if c.execute(
        text(
            f"SELECT 1 FROM {PRIVATE}.property_external_links WHERE provider=:provider AND external_id=:external AND property_id<>:property_id AND retired_at IS NULL"
        ),
        p,
    ).first():
        raise MappingConflict("Provider ID conflicts with another active property")
    if current:
        c.execute(
            text(
                f"UPDATE {PRIVATE}.property_external_links SET retired_at=now() WHERE id=:id"
            ),
            {"id": current["id"]},
        )
    c.execute(
        text(
            f"INSERT INTO {PRIVATE}.research_subjects VALUES (:property_id,:county_parid) ON CONFLICT DO NOTHING"
        ),
        p,
    )
    c.execute(
        text(f"""INSERT INTO {PRIVATE}.property_external_links(property_id,county_parid,provider,external_id,url,verified_at,verification_source,match_method)
    VALUES (:property_id,:county_parid,:provider,:external,:url,:verified_at,:verification_source,:match_method)"""),
        p,
    )
    return "verified"


def import_rows(
    c: Connection,
    contents: str,
    force: bool = False,
    provider: str | None = None,
    property_id: int | None = None,
) -> dict[str, int]:
    """Validate and apply the complete authorized CSV in one transaction."""
    counter: Counter[str] = Counter()
    for line, raw in enumerate(csv.DictReader(io.StringIO(contents)), 2):
        try:
            item = Mapping.model_validate(raw)
            if (not provider or item.provider == provider) and (
                not property_id or item.property_id == property_id
            ):
                counter[save(c, item, force)] += 1
        except MappingConflict as e:
            raise MappingConflict(f"Conflict at CSV row {line}: {e}") from e
        except ValueError as e:
            raise ValueError(f"Rejected mapping at CSV row {line}: {e}") from e
    if not counter:
        raise ValueError("No matching authorized CSV records")
    return dict(counter)


class Coverage(TypedDict):
    """Aggregate occurrence and distinct-property counts with consistent denominators."""

    as_of: str
    latest_advertisement: str
    totals: dict[str, int]
    providers: dict[str, bool]
    scopes: dict[str, dict[str, Counter[str]]]
    months: dict[str, Counter[str]]


def coverage(
    c: Connection,
    month: str | None = None,
    property_id: int | None = None,
    provider: str | None = None,
    limit: int | None = None,
    batch: int = 250,
) -> Coverage:
    """Count distinct linked properties separately from occurrence-based auction scopes."""
    filters = []
    args: dict[str, object] = {}
    if month:
        filters.append("to_char(auction_date,'YYYY-MM')=:month")
        args["month"] = month
    if property_id:
        filters.append("property_id=:pid")
        args["pid"] = property_id
    if limit:
        args["limit"] = limit
    latest, today = c.execute(
        text(
            "SELECT max(auction_date) FILTER (WHERE advertised),current_date FROM sheriff_sale_public.calendar"
        )
    ).one()
    query = (
        f"SELECT {','.join(Site.model_fields)},auction_date FROM {PUBLIC} "
        + ("WHERE " + " AND ".join(filters) if filters else "")
        + " ORDER BY auction_date DESC,listing_id"
        + (" LIMIT :limit" if limit else "")
    )
    groups: dict[str, dict[str, Counter[str]]] = defaultdict(
        lambda: defaultdict(Counter)
    )
    months: dict[str, Counter[str]] = defaultdict(Counter)
    counts: Counter[str] = Counter()
    ids: set[int] = set()
    pins: set[str] = set()
    for row in c.execute(
        text(query).execution_options(yield_per=batch), args
    ).mappings():
        site = Site.model_validate(row)
        nav = resolve(site)
        dt: date = row["auction_date"]
        period = dt.strftime("%Y-%m")
        scopes = ["all_occurrences"]
        if site.document_type == "LISTINGS":
            if latest and period == latest.strftime("%Y-%m"):
                scopes.append("latest_advertisements")
            if dt >= today:
                scopes.append("upcoming_advertisements")
            else:
                scopes.append("historical_advertisements")
        if dt < today:
            scopes.append("historical_occurrences")
        if site.property_id and site.property_id not in ids:
            ids.add(site.property_id)
            scopes.append("distinct_properties")
        pins.update(site.parcel_ids)
        counts["occurrences"] += 1
        counts["usable_addresses"] += int(bool(nav.full_address))
        counts["incomplete_addresses"] += int(not nav.full_address)
        counts["verified_parcels"] += int(bool(nav.parcel_id))
        counts["unresolved_identity"] += int(not nav.parcel_id)
        counts["multiparcel"] += int(len(site.parcel_ids) > 1)
        counts["coordinates"] += int(
            site.latitude is not None and site.longitude is not None
        )
        if "distinct_properties" in scopes:
            for key, flag in [
                ("usable_address", bool(nav.full_address)),
                ("verified_parcel", bool(nav.parcel_id)),
                (
                    "coordinates",
                    site.latitude is not None and site.longitude is not None,
                ),
            ]:
                counts["distinct_" + key] += int(flag)
        for link in nav.links:
            if provider and provider != link.provider:
                continue
            for scope in scopes:
                groups[scope][link.provider][link.link_type.value] += 1
            months[period][link.provider + "/" + link.link_type.value] += 1
    return {
        "as_of": str(today),
        "latest_advertisement": str(latest),
        "totals": {
            **counts,
            "distinct_properties": len(ids),
            "distinct_printed_parcels": len(pins),
        },
        "providers": {k: enabled(k) for k in PROVIDERS},
        "scopes": groups,
        "months": months,
    }


def review(c: Connection) -> dict[str, object]:
    """Inspect private verification history and failures without contacting providers."""
    recent = c.execute(
        text(f"""SELECT property_id,county_parid,provider,url,verification_source,match_method,verified_at,retired_at,
      verified_at < now()-interval '365 days' AS needs_review FROM {PRIVATE}.property_external_links ORDER BY id DESC LIMIT 200""")
    ).mappings()
    operations = c.execute(
        text(
            f"SELECT occurred_at,action,status,message FROM {PRIVATE}.research_operations ORDER BY id DESC LIMIT 30"
        )
    ).mappings()
    invalid = 0
    for provider, url in c.execute(
        text(
            f"SELECT provider,url FROM {PRIVATE}.property_external_links WHERE retired_at IS NULL"
        )
    ):
        try:
            verified_id(provider, url)
        except ValueError:
            invalid += 1
    stale = c.execute(
        text(
            f"SELECT count(*) FROM {PRIVATE}.property_external_links WHERE retired_at IS NULL AND verified_at < now()-interval '365 days'"
        )
    ).scalar_one()
    unresolved = c.execute(
        text(
            f"SELECT listing_id,parcel_ids,address,auction_date FROM {PUBLIC} WHERE property_id IS NULL ORDER BY auction_date DESC,listing_id LIMIT 100"
        )
    ).mappings()
    return {
        "stale_active": stale,
        "rejected_mapping_conflicts": c.execute(
            text(
                f"SELECT count(*) FROM {PRIVATE}.research_operations WHERE status='conflict'"
            )
        ).scalar_one(),
        "unresolved_to_review": [dict(r) for r in unresolved],
        "recent_mappings": [dict(r) for r in recent],
        "recent_operations": [dict(r) for r in operations],
        "invalid_active_urls": invalid,
    }


def log(c: Connection, action: str, status: str, message: str) -> None:
    """Record a private operational result without copying CSV contents."""
    c.execute(
        text(
            f"INSERT INTO {PRIVATE}.research_operations(action,status,message) VALUES(:a,:s,:m)"
        ),
        {"a": action, "s": status, "m": message},
    )


def main(argv: list[str]) -> int:
    """Run a local coverage audit or an explicitly authorized mapping import."""
    parser = argparse.ArgumentParser(prog="sheriff-pipeline research-links")
    parser.add_argument(
        "action",
        choices=[
            "audit",
            "report",
            "prepare",
            "populate",
            "validate",
            "refresh",
            "import",
        ],
    )
    parser.add_argument("--file", type=Path)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--property-id", type=int)
    parser.add_argument("--provider", choices=list(PROVIDERS))
    parser.add_argument("--auction-month")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--batch-size", type=int, default=250)
    args = parser.parse_args(argv)
    if not 1 <= args.batch_size <= 2000 or args.limit is not None and args.limit < 1:
        parser.error("Invalid batch size or limit")
    if args.auction_month:
        date.fromisoformat(args.auction_month + "-01")
    importing = (
        args.action == "import" or args.action == "populate" and args.file is not None
    )
    if importing and (not args.file or args.limit or args.auction_month):
        parser.error(
            "Import requires --file and accepts --provider and --property-id filters"
        )
    try:
        with database() as c:
            result: object
            if importing:
                result = import_rows(
                    c,
                    args.file.read_text(encoding="utf-8-sig"),
                    args.force,
                    args.provider,
                    args.property_id,
                )
                if args.dry_run:
                    c.rollback()
                else:
                    log(c, args.action, "success", "Authorized mappings processed")
            elif args.action == "validate":
                result = review(c)
            else:
                result = coverage(
                    c,
                    args.auction_month,
                    args.property_id,
                    args.provider,
                    args.limit,
                    args.batch_size,
                )
            print(json.dumps(result, default=str, indent=2))
    except ValueError as exc:
        if importing and not args.dry_run:
            with database() as c:
                log(
                    c,
                    args.action,
                    "conflict" if isinstance(exc, MappingConflict) else "failed",
                    "Mapping validation or identity conflict. Review input and retry.",
                )
        raise
    return 0
