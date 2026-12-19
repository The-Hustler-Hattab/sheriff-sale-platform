"""Link verified listing evidence only through existing approved case/parcel links."""

import csv
from collections import defaultdict
from datetime import date
from pathlib import Path

from pydantic import BaseModel

from sheriff_pipeline.assessments.csv_layout import file_hash
from sheriff_pipeline.assessments.identifiers import extended_identifier, parcel_key
from sheriff_pipeline.transactions.market_snapshot import write_json


class ListingProperty(BaseModel):
    """Private printed identifiers; no party names are retained."""

    case_number: str
    sale_number: str
    municipality: str | None = None
    parcel_ids: list[str]


class VerifiedListing(BaseModel):
    """Document review decision separate from the parser's coarse classification."""

    path: Path
    sha256: str
    url: str
    sale_date: date
    publication: date | None
    verified_listing: bool
    verification: str
    properties: list[ListingProperty]


def printed_key(value: str) -> str:
    """Reuse reversible parcel normalization without inventing missing suffixes."""
    key = parcel_key(value)
    extended = extended_identifier(value)
    return (
        f"{key.form}:{key.key}"
        if key.key
        else (f"full:{extended.parid}" if extended else f"raw:{value.strip().upper()}")
    )


def link_listings(
    inventory: Path, documents: list[VerifiedListing], destination: Path
) -> Path:
    """Deduplicate revisions and reject competing approved links; never auto-approve a new match."""
    destination.mkdir(parents=True, exist_ok=False)
    approved: dict[tuple[str, str], set[tuple[str, str]]] = defaultdict(set)
    with (inventory / "approved.csv").open(newline="", encoding="utf-8") as stream:
        for row in csv.DictReader(stream):
            approved[
                (row["case_number"].strip().upper(), printed_key(row["raw_parcel_id"]))
            ].add((row["property_id"], row["parcel_id"]))
    seen: set[tuple[str, str, str]] = set()
    counts = {
        "printed_occurrences": 0,
        "approved": 0,
        "unresolved": 0,
        "conflicting": 0,
        "duplicate_occurrences": 0,
        "rejected_documents": 0,
    }
    with (destination / "listings.csv").open(
        "w", newline="", encoding="utf-8"
    ) as output:
        writer = csv.writer(output)
        writer.writerow(
            ["property_id", "parcel_id", "auction", "publication", "source_hash"]
        )
        for doc in documents:
            if file_hash(doc.path) != doc.sha256:
                raise ValueError("Listing PDF hash mismatch")
            if not doc.verified_listing:
                counts["rejected_documents"] += 1
                continue
            for prop in doc.properties:
                for raw in prop.parcel_ids:
                    counts["printed_occurrences"] += 1
                    key = (prop.case_number.strip().upper(), printed_key(raw))
                    identity = (*key, str(doc.sale_date))
                    # Keep earlier publication evidence even across revised documents;
                    # identical occurrences deduplicate downstream at parcel/cutoff grain.
                    if identity in seen:
                        counts["duplicate_occurrences"] += 1
                    seen.add(identity)
                    matches = approved.get(key, set())
                    if len(matches) != 1:
                        counts["conflicting" if matches else "unresolved"] += 1
                        continue
                    property_id, parcel_id = next(iter(matches))
                    writer.writerow(
                        [
                            property_id,
                            parcel_id,
                            doc.sale_date,
                            doc.publication,
                            doc.sha256,
                        ]
                    )
                    counts["approved"] += 1
    write_json(
        destination / "manifest.json",
        {
            "version": "capstone-listing-links-v1",
            "inventory_sha256": file_hash(inventory / "manifest.json"),
            "listings_sha256": file_hash(destination / "listings.csv"),
            "counts": counts,
            "documents": [
                d.model_dump(mode="json", exclude={"properties"}) for d in documents
            ],
            "rule": "Exact case plus reversible printed-parcel key must identify one existing approved property. Revisions collapse to earliest cutoff in analysis; no new production approvals.",
        },
    )
    return destination
