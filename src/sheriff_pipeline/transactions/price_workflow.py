"""Local-only price adjustment of hash-verified frozen market eligibility evidence."""

import csv
import time
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from uuid import uuid4
from zoneinfo import ZoneInfo

from sheriff_pipeline.assessments.csv_layout import file_hash
from sheriff_pipeline.transactions.market_snapshot import write_json
from sheriff_pipeline.transactions.price_adjustment import (
    ADJUSTMENT_VERSION,
    adjust,
    reference_quarter,
)
from sheriff_pipeline.transactions.price_evidence import (
    eligible_events,
    verify_listings,
    verify_market,
)
from sheriff_pipeline.transactions.price_indexes import (
    IndexBundle,
    Quarter,
    SeriesId,
    load_indexes,
    quarterly,
)
from sheriff_pipeline.transactions.price_reports import SERIES_COLUMNS, summarize_prices


def index_coverage(bundle: IndexBundle) -> list[dict[str, object]]:
    """Describe complete and unavailable quarters within each source's own range."""
    result: list[dict[str, object]] = []
    for snapshot in bundle.series:
        values = quarterly(snapshot)
        start = min(p.period for p in snapshot.points)
        end = max(p.period for p in snapshot.points)
        q = Quarter.of(start)
        gaps: list[str] = []
        missing_months: dict[str, list[str]] = {}
        observations = {p.period: p.value for p in snapshot.points}
        while q.start <= end:
            if str(q) not in values:
                gaps.append(str(q))
                if snapshot.series_id != SeriesId.HPI:
                    missing_months[str(q)] = [
                        date(q.year, month, 1).strftime("%Y-%m")
                        for month in range(q.start.month, q.start.month + 3)
                        if observations.get(date(q.year, month, 1)) is None
                    ]
            q = Quarter.of(q.next_start)
        result.append(
            {
                **snapshot.model_dump(mode="json", exclude={"points"}),
                "observations": len(snapshot.points),
                "period_start": start,
                "period_end": end,
                "first_complete_quarter": min(values),
                "last_complete_quarter": max(values),
                "complete_quarters": len(values),
                "unavailable_quarters": gaps,
                "missing_months_in_incomplete_quarters": missing_months,
            }
        )
    return result


def run_adjustment(
    root: Path,
    evidence: Path,
    indexes: Path,
    listings: Path | None,
    reference: str | None = None,
    cutoff: date | None = None,
    today: date | None = None,
) -> Path:
    """Write one row per eligible event; never reconnect or reinterpret production data."""
    started = time.perf_counter()
    evaluation_date = today or datetime.now(ZoneInfo("America/New_York")).date()
    market = verify_market(evidence)
    bundle = load_indexes(indexes)
    listing_manifest = (
        verify_listings(listings, evidence) if listings is not None else None
    )
    selected = reference_quarter(bundle, reference, evaluation_date)
    snapshots = {s.series_id: s for s in bundle.series}
    values = {s.series_id: quarterly(s) for s in bundle.series}
    folder = (
        root
        / "reports/transactions/price-adjustments"
        / (datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid4().hex[:8])
    )
    (folder / "private").mkdir(parents=True)
    header = [
        "event_id",
        "parcel_id",
        "property_id",
        "source_id",
        "source_hash",
        "sale_date",
        "sale_quarter",
        "reference_quarter",
        "nominal",
    ]
    for prefix in SERIES_COLUMNS:
        header.extend(
            f"{prefix}_{field}"
            for field in ("sale_index", "reference_index", "factor", "price", "reason")
        )
    factor_ranges: dict[str, list[Decimal]] = {key: [] for key in SERIES_COLUMNS}
    with (folder / "private/adjusted-sales.csv").open(
        "w", newline="", encoding="utf-8"
    ) as output:
        writer = csv.writer(output)
        writer.writerow(header)
        for event in eligible_events(evidence, market):
            if event.sold is None or event.parcel_amount is None:
                raise ValueError("Eligible sale date or attributable price is missing.")
            row: list[object] = [
                event.id,
                event.parcel_ids[0],
                event.property_ids[0],
                event.source_id,
                event.source_hash,
                event.sold,
                str(Quarter.of(event.sold)),
                str(selected),
                event.parcel_amount,
            ]
            for prefix, series_name in SERIES_COLUMNS.items():
                series = SeriesId(series_name)
                result = adjust(
                    event.parcel_amount,
                    event.sold,
                    selected,
                    snapshots[series],
                    values[series],
                    evaluation_date,
                    cutoff,
                )
                row.extend(
                    (
                        result.sale_index,
                        result.reference_index,
                        result.factor,
                        result.price,
                        result.reason,
                    )
                )
                if result.factor is not None:
                    bounds = factor_ranges[prefix]
                    factor_ranges[prefix] = (
                        [min(bounds[0], result.factor), max(bounds[1], result.factor)]
                        if bounds
                        else [result.factor, result.factor]
                    )
            writer.writerow(row)
    summary = summarize_prices(folder, evidence, listings)
    totals = summary["totals"]
    if (
        not isinstance(totals, dict)
        or totals.get("events") != market.totals.eligible
        or totals.get("unique_events") != market.totals.eligible
    ):
        raise ValueError("Price output does not reconcile with input eligibility.")
    metadata = index_coverage(bundle)
    flags = []
    if selected.next_start > evaluation_date:
        flags.append(
            "Reference quarter is future or not yet complete; adjustments withheld."
        )
    if cutoff:
        flags.extend(
            f"{s.series_id}: vintage availability unverified by cutoff"
            for s in bundle.series
            if s.available_by.astimezone(ZoneInfo("America/New_York")).date() > cutoff
        )
        if selected.end > cutoff:
            flags.append(
                "Reference quarter is future relative to the historical cutoff."
            )
    summary.update(
        {
            "version": ADJUSTMENT_VERSION,
            "created_at": datetime.now(UTC),
            "reference_quarter": str(selected),
            "configuration": {
                "cutoff": cutoff,
                "evaluation_date": evaluation_date,
                "decimal_precision": 50,
                "price_rounding": "ROUND_HALF_UP to cents",
                "cpi_quarter": "arithmetic mean of exactly three monthly values",
                "default_reference": "latest complete FHFA/Northeast CPI common quarter",
            },
            "flags": flags,
            "market_manifest_sha256": file_hash(evidence / "summary.json"),
            "market_rule_version": market.rule_version,
            "market_snapshot": market.snapshot.model_dump(mode="json"),
            "transaction_sources": [s.model_dump() for s in market.source_rules],
            "market_evidence_sha256": market.evidence_sha256,
            "index_manifest_sha256": file_hash(indexes / "manifest.json"),
            "indexes": metadata,
            "listing_supplement": listing_manifest.model_dump(mode="json")
            if listing_manifest
            else None,
            "input_paths": {
                "market": str(evidence.resolve()),
                "indexes": str(indexes.resolve()),
                "listings": str(listings.resolve()) if listings else None,
            },
            "factor_ranges": {
                SERIES_COLUMNS[k]: {
                    "min": v[0] if v else None,
                    "max": v[1] if v else None,
                }
                for k, v in factor_ranges.items()
            },
            "limitations": "Regional housing-index adjustment is exploratory, not individual-property appreciation or a valuation. The eligible cohort does not establish single-family property or Enterprise mortgage coverage; the Pittsburgh MSA extends beyond Allegheny County. CPI measures consumer purchasing power separately. No extrapolation, price allocation, comparables, backfill, model training or hypothesis testing. Dated area readiness is independent; later observations are proxies only. Retrospective current-vintage results are not historical forecasts.",
            "elapsed_seconds": round(time.perf_counter() - started, 3),
            "output_sha256": {
                p.name: file_hash(p)
                for p in (folder / "private").iterdir()
                if p.is_file()
            },
        }
    )
    write_json(folder / "manifest.json", summary)
    write_json(folder / "summary.json", summary)
    return folder / "summary.json"
