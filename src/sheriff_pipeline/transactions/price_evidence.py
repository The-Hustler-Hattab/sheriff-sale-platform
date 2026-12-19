"""Frozen market provenance and separately dated read-only listing evidence."""

import csv
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError

from sheriff_pipeline.assessments.csv_layout import file_hash
from sheriff_pipeline.postgres import application_relation, database_error
from sheriff_pipeline.transactions.market_report import ReplayManifest, SnapshotMetadata
from sheriff_pipeline.transactions.market_rules import RULE_VERSION, PreviewEvent
from sheriff_pipeline.transactions.market_snapshot import export_csv
from sheriff_pipeline.transactions.snapshot import enforce_read_only


class SourceRule(BaseModel):
    """The transaction publication selected by the frozen audit."""

    source_id: int
    source_hash: str
    old_rule: str | None


class MarketCounts(BaseModel):
    """Selected audit denominators, including noneligible canonical events."""

    events: int
    eligible: int


class FrozenMarket(ReplayManifest):
    """Validated Phase 3.4 manifest; counts are input-specific, not hardcoded."""

    rule_version: str
    source_rules: list[SourceRule]
    totals: MarketCounts


def verify_market(folder: Path) -> FrozenMarket:
    """Verify every consumed Phase 3.4 input before accepting eligibility."""
    manifest = FrozenMarket.model_validate_json((folder / "summary.json").read_bytes())
    if manifest.rule_version != RULE_VERSION or manifest.snapshot.read_only != "on":
        raise ValueError(
            "Require frozen transaction-market-preview-v2 read-only evidence."
        )
    for name in ("events.jsonl", "sources.csv", "features.csv", "listed.csv"):
        if file_hash(folder / "private" / name) != manifest.evidence_sha256.get(name):
            raise ValueError("Market evidence hash mismatch.")
    with (folder / "private/sources.csv").open(encoding="utf-8", newline="") as source:
        registered = {
            int(row["id"]): row["content_hash"] for row in csv.DictReader(source)
        }
    if any(registered.get(s.source_id) != s.source_hash for s in manifest.source_rules):
        raise ValueError("Transaction source hash differs from the audit publication.")
    return manifest


def eligible_events(folder: Path, manifest: FrozenMarket) -> Iterator[PreviewEvent]:
    """Preserve canonical repeat sales and reject bundle or provenance contamination."""
    sources = {s.source_id: s.source_hash for s in manifest.source_rules}
    seen: set[int] = set()
    count = 0
    with (folder / "private/events.jsonl").open(encoding="utf-8") as stream:
        for line in stream:
            event = PreviewEvent.model_validate_json(line)
            if event.id in seen:
                raise ValueError("Duplicate canonical event in frozen market evidence.")
            seen.add(event.id)
            if (
                event.rule_version != manifest.rule_version
                or sources.get(event.source_id) != event.source_hash
            ):
                raise ValueError("Event source hash or eligibility rule mismatch.")
            if event.after != "ELIGIBLE":
                continue
            if (
                len(event.parcel_ids) != 1
                or len(event.property_ids) != 1
                or event.unresolved_links
                or event.sold is None
                or event.parcel_amount is None
                or event.parcel_amount <= 0
                or event.amount != event.parcel_amount
                or event.deed_amount != event.parcel_amount
                or event.conflicting
                or event.uncertain
                or event.flags
            ):
                raise ValueError(
                    "Eligible event lacks coherent, attributable single-parcel consideration."
                )
            count += 1
            yield event
    if len(seen) != manifest.totals.events or count != manifest.totals.eligible:
        raise ValueError(
            "Frozen event/eligibility counts do not reconcile with the selected manifest."
        )


class ListingManifest(BaseModel):
    """Supplement needed because Phase 3.4 retained membership, not listing dates."""

    snapshot: SnapshotMetadata
    market_manifest_sha256: str
    listings_sha256: str
    definition: str = "Approved historical LISTINGS links; earliest publication date no later than auction, otherwise auction-date proxy. Sales must precede cutoff strictly."


def listing_snapshot(engine: Engine, root: Path, market: Path) -> Path:
    """Freeze approved listing dates without touching the transaction publication."""
    folder = (
        root
        / "derived/transactions/price-listings"
        / (datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid4().hex[:8])
    )
    folder.mkdir(parents=True)
    try:
        with engine.connect() as c, c.begin():
            enforce_read_only(c)
            clock = c.execute(
                text(
                    "SELECT pg_current_snapshot()::text,current_timestamp,current_setting('transaction_read_only')"
                )
            ).one()
            links, docs = (
                application_relation(c, n)
                for n in ("historical_enriched_sale_properties", "source_documents")
            )
            export_csv(
                c,
                f"""SELECT DISTINCT h.property_id,h.sale_property_id,h.source_document_id,
              d.content_hash document_hash,h.sale_date auction,d.published_at::date publication
              FROM {links} h JOIN {docs} d ON d.id=h.source_document_id
              WHERE h.document_type='LISTINGS' AND h.property_id IS NOT NULL
              ORDER BY h.property_id,h.source_document_id,h.sale_property_id""",
                folder / "listings.csv",
            )
            with (folder / "listings.csv").open(encoding="utf-8", newline="") as stream:
                count = sum(1 for _ in csv.DictReader(stream))
            manifest = ListingManifest(
                snapshot=SnapshotMetadata(
                    id=str(clock[0]), at=clock[1], read_only=str(clock[2]), events=count
                ),
                market_manifest_sha256=file_hash(market / "summary.json"),
                listings_sha256=file_hash(folder / "listings.csv"),
            )
            (folder / "manifest.json").write_text(
                manifest.model_dump_json(indent=2), encoding="utf-8"
            )
    except SQLAlchemyError as exc:
        raise database_error("Read-only listing supplement failed", exc) from None
    return folder


def verify_listings(folder: Path, market: Path) -> ListingManifest:
    """Reject mismatched or altered listing-date supplements for offline replay."""
    manifest = ListingManifest.model_validate_json(
        (folder / "manifest.json").read_bytes()
    )
    if (
        manifest.snapshot.read_only != "on"
        or manifest.market_manifest_sha256 != file_hash(market / "summary.json")
        or manifest.listings_sha256 != file_hash(folder / "listings.csv")
    ):
        raise ValueError(
            "Listing evidence hash, market reference or read-only provenance mismatch."
        )
    return manifest
