"""DuckDB coverage, matched denominators and documented pre-listing capstone counts."""

from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb

from sheriff_pipeline.assessments.analysis import rows
from sheriff_pipeline.transactions.market_snapshot import write_json

SERIES_COLUMNS = {
    "hpi": "ATNHPIUS38300Q",
    "cpi": "CUUR0100SA0",
    "sensitivity": "CUUR0120SA0",
}
SERIES_GEOGRAPHIES = {
    "ATNHPIUS38300Q": "Pittsburgh, PA MSA",
    "CUUR0100SA0": "Northeast urban",
    "CUUR0120SA0": "Middle Atlantic urban",
}


def summarize_prices(
    folder: Path, market: Path, listings: Path | None
) -> dict[str, object]:
    """Count each canonical event once and use identical IDs in median comparisons."""
    with (
        TemporaryDirectory(prefix=".analytics-", dir=folder) as work,
        duckdb.connect(str(Path(work) / "prices.duckdb")) as c,
    ):
        c.execute("SET threads=1")
        c.execute("SET memory_limit='512MB'")
        c.execute(
            "CREATE TABLE prices AS SELECT * FROM read_csv(?,header=true,all_varchar=true)",
            [str(folder / "private/adjusted-sales.csv")],
        )
        totals = rows(
            c,
            "SELECT count(*) events,count(distinct event_id) unique_events,count(distinct parcel_id) distinct_parcels FROM prices",
        )[0]
        if totals["events"] != totals["unique_events"]:
            raise ValueError("Price output contains duplicate canonical events.")
        coverage: list[dict[str, object]] = []
        gaps: list[dict[str, object]] = []
        years: list[dict[str, object]] = []
        for prefix, series in SERIES_COLUMNS.items():
            result = rows(
                c,
                f"""SELECT count(*) events,count({prefix}_price) adjusted,
              count(*)-count({prefix}_price) unavailable,
              median(nominal::decimal(24,2)) FILTER(WHERE {prefix}_price IS NOT NULL) nominal_median_matched,
              median({prefix}_price::decimal(24,2)) adjusted_median_matched,
              count(*) FILTER(WHERE {prefix}_price IS NOT NULL) median_denominator FROM prices""",
            )[0]
            coverage.append(
                {"series_id": series, "geography": SERIES_GEOGRAPHIES[series], **result}
            )
            gaps.extend(
                {"series_id": series, "geography": SERIES_GEOGRAPHIES[series], **r}
                for r in rows(
                    c,
                    f"""SELECT year(sale_date::date) sale_year,sale_quarter,{prefix}_reason reason,count(*) events
              FROM prices WHERE {prefix}_price IS NULL GROUP BY ALL ORDER BY ALL""",
                )
            )
            years.extend(
                {"series_id": series, "geography": SERIES_GEOGRAPHIES[series], **r}
                for r in rows(
                    c,
                    f"""SELECT year(sale_date::date) sale_year,count(*) eligible_events,count({prefix}_price) matched_events,
              median(nominal::decimal(24,2)) FILTER(WHERE {prefix}_price IS NOT NULL) nominal_median_matched,
              median({prefix}_price::decimal(24,2)) adjusted_median_matched FROM prices GROUP BY ALL ORDER BY ALL""",
                )
            )
        sensitivity = rows(
            c,
            """SELECT count(*) matched_events,count(distinct parcel_id) matched_parcels,
          median(nominal::decimal(24,2)) nominal_median,
          median(cpi_price::decimal(24,2)) northeast_median,
          median(sensitivity_price::decimal(24,2)) middle_atlantic_median,
          median(sensitivity_price::decimal(24,2)-cpi_price::decimal(24,2)) median_paired_difference,
          min(sensitivity_price::decimal(24,2)-cpi_price::decimal(24,2)) minimum_paired_difference,
          max(sensitivity_price::decimal(24,2)-cpi_price::decimal(24,2)) maximum_paired_difference
          FROM prices WHERE cpi_price IS NOT NULL AND sensitivity_price IS NOT NULL
          AND sale_date::date>='2018-01-01'""",
        )[0]
        capstone: dict[str, object] = {
            "status": "unavailable: listing dates were not supplied; no pre-listing counts inferred"
        }
        if listings is not None:
            for name, path in {
                "listing_dates": listings / "listings.csv",
                "membership": market / "private/listed.csv",
                "features": market / "private/features.csv",
            }.items():
                c.execute(
                    f"CREATE TABLE {name} AS SELECT * FROM read_csv(?,header=true,all_varchar=true)",
                    [str(path)],
                )
            c.execute("""CREATE TABLE cutoffs AS SELECT property_id,
              min(CASE WHEN publication::date<=auction::date THEN publication::date ELSE auction::date END) cutoff,
              arg_min(CASE WHEN publication::date<=auction::date THEN 'document publication' ELSE 'auction-date proxy' END,
                CASE WHEN publication::date<=auction::date THEN publication::date ELSE auction::date END) cutoff_basis
              FROM listing_dates GROUP BY property_id""")
            c.execute("""CREATE TABLE dated_features AS WITH candidate AS (
              SELECT p.event_id,f.*,max(observed::date) OVER(PARTITION BY event_id) latest
              FROM prices p JOIN features f USING(property_id) WHERE observed::date<=p.sale_date::date
            ) SELECT event_id,count(*)=1 AND bool_and(class_code='R' AND area::int>0
              AND (observed_until IS NULL OR observed_until::date>p.sale_date::date)) historical_area
              FROM candidate f JOIN prices p USING(event_id) WHERE observed::date=latest GROUP BY event_id""")
            c.execute("""CREATE TABLE capstone AS SELECT p.*,k.cutoff,k.cutoff_basis,
              coalesce(f.historical_area,false) historical_area,
              EXISTS(SELECT 1 FROM features a WHERE a.property_id=p.property_id AND a.observed::date>p.sale_date::date
                AND a.class_code='R' AND a.area::int>0) later_area_proxy
              FROM prices p LEFT JOIN cutoffs k USING(property_id) LEFT JOIN dated_features f USING(event_id)
              WHERE EXISTS(SELECT 1 FROM membership m WHERE m.property_id=p.property_id)""")
            if c.execute(
                "SELECT count(*)<>count(distinct event_id) FROM capstone"
            ).fetchone() == (True,):
                raise ValueError("Listing or feature joins multiplied capstone events.")
            capstone = {
                "status": "available",
                "definition": "Phase 3.4 documented LISTINGS membership intersected with separately frozen approved listing dates; strictly sale date < earliest publication/auction cutoff. Historical area and later proxies counted independently.",
                "membership": rows(
                    c,
                    """SELECT count(*) eligible_events,count(distinct parcel_id) distinct_parcels,
                  count(*) FILTER(WHERE cutoff IS NULL) missing_cutoff,
                  count(*) FILTER(WHERE sale_date::date=cutoff) on_cutoff,
                  count(*) FILTER(WHERE sale_date::date>cutoff) after_cutoff FROM capstone""",
                )[0],
                "pre_listing": rows(
                    c,
                    """SELECT count(*) eligible_events,count(distinct parcel_id) distinct_parcels,
                  count(*) FILTER(WHERE historical_area) historical_area_events,
                  count(distinct parcel_id) FILTER(WHERE historical_area) historical_area_parcels,
                  count(*) FILTER(WHERE later_area_proxy) later_proxy_events,
                  count(distinct parcel_id) FILTER(WHERE later_area_proxy) later_proxy_parcels,
                  count(*) FILTER(WHERE NOT historical_area AND NOT later_area_proxy) missing_or_unusable_area_events,
                  count(distinct parcel_id) FILTER(WHERE NOT historical_area AND NOT later_area_proxy) missing_or_unusable_area_parcels,
                  count(*) FILTER(WHERE historical_area AND later_area_proxy) area_overlap_events,
                  count(hpi_price) housing_adjusted_events,count(cpi_price) cpi_adjusted_events
                  FROM capstone WHERE sale_date::date<cutoff""",
                )[0],
                "cutoff_basis": rows(
                    c,
                    "SELECT cutoff_basis,count(*) events FROM capstone WHERE sale_date::date<cutoff GROUP BY ALL ORDER BY ALL",
                ),
            }
            c.execute(
                "COPY (SELECT * FROM capstone ORDER BY event_id::bigint) TO ? (HEADER,FORMAT CSV)",
                [str(folder / "private/d610-events.csv")],
            )
        result = {
            "totals": totals,
            "coverage": coverage,
            "gaps": gaps,
            "year_comparisons": years,
            "cpi_sensitivity": sensitivity,
            "d610": capstone,
        }
        for name, value in result.items():
            write_json(folder / f"{name}.json", value)
        return result
