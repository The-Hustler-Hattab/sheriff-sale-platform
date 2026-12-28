"""Reconcile the local releases with a single, explicitly read-only snapshot."""

from pathlib import Path

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from sheriff_pipeline.postgres import (
    application_relation,
    create_database_engine,
    database_error,
)
from sheriff_pipeline.settings import load_settings
from sheriff_pipeline.transactions.market_snapshot import export_csv, write_json
from sheriff_pipeline.transactions.snapshot import enforce_read_only
from sheriff_pipeline.valuations.estimator import digest


def capture(folder: Path) -> None:
    """Export minimal approved IDs and occurrence membership, never auction amounts."""
    settings = load_settings()
    engine = create_database_engine(settings.database_url(), settings.database_schema())
    folder.mkdir(parents=True, exist_ok=False)
    try:
        with engine.connect() as c, c.begin():
            enforce_read_only(c)
            info = dict(
                c.execute(
                    text("""SELECT current_database() db, current_timestamp captured,
             pg_current_snapshot()::text snapshot,current_setting('transaction_read_only') read_only""")
                )
                .mappings()
                .one()
            )
            if info["read_only"] != "on":
                raise ValueError("Expected read-only snapshot")
            for name in (
                "properties",
                "transaction_source_rows",
                "property_transactions",
            ):
                info[name] = c.scalar(
                    text(f"SELECT count(*) FROM {application_relation(c, name)}")
                )
            for name in ("assessment_source_documents", "transaction_sources"):
                predicate = (
                    "is_current"
                    if name == "assessment_source_documents"
                    else "published_at IS NOT NULL ORDER BY published_at DESC LIMIT 1"
                )
                info[name] = c.scalar(
                    text(
                        f"SELECT content_hash FROM {application_relation(c, name)} WHERE {predicate}"
                    )
                )
            print("Verified source counts", flush=True)
            h = application_relation(c, "historical_enriched_sale_properties")
            export_csv(
                c,
                f"SELECT DISTINCT property_id,county_parid parcel_id FROM {h} WHERE property_id IS NOT NULL ORDER BY 1,2",
                folder / "reserved.csv",
            )
            export_csv(
                c,
                """SELECT listing_id,property_id,county_parid parcel_id,jsonb_array_length(parcel_ids) parcels,
            auction_date,document_type,assessed_on,living_area FROM sheriff_sale_public.occurrences ORDER BY listing_id""",
                folder / "occurrences.csv",
            )
            info["files"] = {p.name: digest(p) for p in folder.glob("*.csv")}
            write_json(folder / "snapshot.json", info)
    except SQLAlchemyError as e:
        raise database_error("Read-only AVM reconciliation failed", e) from None
    finally:
        engine.dispose()
