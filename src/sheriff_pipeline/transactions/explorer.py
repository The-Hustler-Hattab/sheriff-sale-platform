"""Bounded event-grain projections with parameterized county source filters."""

from datetime import date
from decimal import Decimal

from pydantic import BaseModel, Field, model_validator
from sqlalchemy import text
from sqlalchemy.engine import Connection

from sheriff_pipeline.postgres import application_relation
from sheriff_pipeline.transactions.models import Eligibility


class TransactionFilters(BaseModel):
    """Validated filter values; blank text means all records."""

    parcel: str = ""
    address: str = ""
    municipality: str = ""
    zip_code: str = ""
    instrument: str = ""
    eligibility: Eligibility | None = None
    start: date | None = None
    end: date | None = None
    minimum: Decimal | None = None
    maximum: Decimal | None = None
    multiparcel: bool = False
    single_parcel: bool = False
    unresolved: bool = False
    page: int = Field(default=1, ge=1, le=100000)

    @model_validator(mode="after")
    def ordered_bounds(self) -> "TransactionFilters":
        """Reject reversed date and exact monetary ranges."""
        if self.start is not None and self.end is not None and self.start > self.end:
            raise ValueError("Sale date bounds must be chronological.")
        if (
            self.minimum is not None
            and self.maximum is not None
            and self.minimum > self.maximum
        ):
            raise ValueError("Minimum consideration exceeds maximum consideration.")
        return self


def browse(c: Connection, filters: TransactionFilters) -> list[dict[str, object]]:
    """Return fifty canonical events; parcel joins never multiply consideration."""
    t, p, r, s = (
        application_relation(c, name)
        for name in (
            "current_property_transactions",
            "transaction_parcels",
            "transaction_source_rows",
            "transaction_sources",
        )
    )
    conditions = ["src.status='PROCESSED'"]
    params: dict[str, object] = {"offset": (filters.page - 1) * 50}
    for key, column in (
        ("start", "sale_date >="),
        ("end", "sale_date <="),
        ("minimum", "consideration >="),
        ("maximum", "consideration <="),
    ):
        value = getattr(filters, key)
        if value is not None:
            conditions.append(f"t.{column} :{key}")
            params[key] = value
    if filters.eligibility:
        conditions.append("t.eligibility=:eligibility")
        params["eligibility"] = filters.eligibility.name
    if filters.instrument:
        conditions.append("t.instrument=:instrument")
        params["instrument"] = filters.instrument
    if filters.parcel:
        conditions.append(
            f"EXISTS(SELECT 1 FROM {p} p WHERE p.transaction_id=t.id AND p.original_parid=:parcel)"
        )
        params["parcel"] = filters.parcel
    for key, field in (
        ("address", "FULL_ADDRESS"),
        ("municipality", "MUNIDESC"),
        ("zip_code", "PROPERTYZIP"),
    ):
        value = getattr(filters, key)
        if value:
            conditions.append(
                f"EXISTS(SELECT 1 FROM {r} r WHERE r.transaction_id=t.id AND r.source_id=t.current_source_id AND r.original_fields->>'{field}' ILIKE :{key})"
            )
            params[key] = f"%{value}%" if key == "address" else value
    if filters.multiparcel:
        conditions.append(f"(SELECT count(*) FROM {p} p WHERE p.transaction_id=t.id)>1")
    if filters.single_parcel:
        conditions.append(f"(SELECT count(*) FROM {p} p WHERE p.transaction_id=t.id)=1")
    if filters.unresolved:
        conditions.append(
            f"(t.resolution IN ('UNRESOLVED','CONFLICTING') OR EXISTS(SELECT 1 FROM {p} p WHERE p.transaction_id=t.id AND p.property_id IS NULL))"
        )
    params["history_parcel"] = filters.parcel
    k = application_relation(c, "transaction_classifications")
    result = c.execute(
        text(f"""SELECT t.*,src.content_hash,src.downloaded_at AS source_observed_at,
      (SELECT count(*) FROM {p} p WHERE p.transaction_id=t.id) parcel_count,
      (SELECT r.validation_code FROM {r} r JOIN {k} k ON k.source_row_id=r.id
       WHERE k.transaction_id=t.id AND r.source_id=t.current_source_id ORDER BY k.decided_at DESC,k.id DESC LIMIT 1) county_validation_code,
      (SELECT p.allocated_consideration FROM {p} p WHERE p.transaction_id=t.id AND p.original_parid=:history_parcel LIMIT 1) parcel_specific_consideration,
      (SELECT r.reported_consideration FROM {r} r WHERE r.transaction_id=t.id AND r.source_id=t.current_source_id
       AND (:history_parcel='' OR r.original_parid=:history_parcel) ORDER BY r.ordinal LIMIT 1) original_reported_consideration
      FROM {t} t JOIN {s} src ON src.id=t.current_source_id
      WHERE {" AND ".join(conditions)} ORDER BY t.id DESC LIMIT 50 OFFSET :offset"""),
        params,
    )
    return [dict(row) for row in result.mappings()]


def property_history(c: Connection, parid: str) -> list[dict[str, object]]:
    """Return at most 100 event rows; parcel prices require independent allocation evidence."""
    return browse(c, TransactionFilters(parcel=parid)) + browse(
        c, TransactionFilters(parcel=parid, page=2)
    )
