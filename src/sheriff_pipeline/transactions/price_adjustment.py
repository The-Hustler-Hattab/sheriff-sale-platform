"""Independent decimal index ratios, with explicit coverage and vintage safeguards."""

from datetime import date
from decimal import ROUND_HALF_UP, Decimal, localcontext
from enum import StrEnum
from zoneinfo import ZoneInfo

from pydantic import BaseModel

from sheriff_pipeline.transactions.price_indexes import (
    IndexBundle,
    IndexSnapshot,
    Quarter,
    SeriesId,
    quarterly,
)

ADJUSTMENT_VERSION = "historical-price-adjustment-v1"


class Unavailable(StrEnum):
    """Series-specific reasons; null never implies a zero sale price."""

    SALE_GAP = "missing or incomplete sale quarter"
    REFERENCE_GAP = "missing or incomplete reference quarter"
    FUTURE_REFERENCE = "future or incomplete reference quarter"
    VINTAGE = "index vintage availability unverified by cutoff"
    SALE_AFTER_CUTOFF = "sale after historical cutoff"


class Adjustment(BaseModel):
    """Preserve index values and a 50-digit unquantized decimal factor."""

    sale_index: Decimal | None = None
    reference_index: Decimal | None = None
    factor: Decimal | None = None
    price: Decimal | None = None
    reason: Unavailable | None = None


def reference_quarter(
    bundle: IndexBundle, explicit: str | None, today: date
) -> Quarter:
    """Default to the latest complete quarter shared by FHFA and primary CPI."""
    if explicit:
        return Quarter.parse(explicit)
    data = {s.series_id: quarterly(s) for s in bundle.series}
    common = set(data[SeriesId.HPI]) & set(data[SeriesId.CPI])
    complete = [
        Quarter.parse(q) for q in common if Quarter.parse(q).next_start <= today
    ]
    if not complete:
        raise ValueError("FHFA and Northeast CPI have no shared complete quarter.")
    return max(complete, key=lambda q: q.start)


def adjust(
    nominal: Decimal,
    sold: date,
    reference: Quarter,
    snapshot: IndexSnapshot,
    values: dict[str, Decimal],
    today: date,
    cutoff: date | None = None,
) -> Adjustment:
    """Compute each measure independently; retain the event when coverage is absent."""
    sale = values.get(str(Quarter.of(sold)))
    ref = values.get(str(reference))
    reason: Unavailable | None = None
    if not nominal.is_finite() or nominal <= 0:
        raise ValueError("Nominal consideration must be finite and positive.")
    if reference.next_start > today or (cutoff is not None and reference.end > cutoff):
        reason = Unavailable.FUTURE_REFERENCE
    elif (
        cutoff
        and snapshot.available_by.astimezone(ZoneInfo("America/New_York")).date()
        > cutoff
    ):
        reason = Unavailable.VINTAGE
    elif cutoff and sold > cutoff:
        reason = Unavailable.SALE_AFTER_CUTOFF
    elif ref is None:
        reason = Unavailable.REFERENCE_GAP
    elif sale is None:
        reason = Unavailable.SALE_GAP
    if reason is not None:
        return Adjustment(sale_index=sale, reference_index=ref, reason=reason)
    if (
        sale is None
        or ref is None
        or not all(n.is_finite() for n in (sale, ref, nominal))
        or min(sale, ref, nominal) <= 0
    ):
        raise ValueError(
            "Adjustment requires finite positive nominal and index values."
        )
    with localcontext() as context:
        context.prec = 50
        factor = ref / sale
        price = (nominal * factor).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return Adjustment(sale_index=sale, reference_index=ref, factor=factor, price=price)
