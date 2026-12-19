"""Frozen-cohort D610 backfill comparisons, temporal features and sample funnels."""

import csv
import hashlib
import hmac
import json
import secrets
import time
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import duckdb
from duckdb import DuckDBPyConnection
from pydantic import BaseModel

from sheriff_pipeline.assessments.analysis import rows
from sheriff_pipeline.assessments.csv_layout import file_hash
from sheriff_pipeline.transactions.market_snapshot import write_json
from sheriff_pipeline.transactions.price_evidence import verify_listings, verify_market

VERSION = "d610-frozen-backfill-v1"
SCENARIOS = ("baseline", "trial_2017", "assessment_only", "listing_only", "both")


class PriceBaseline(BaseModel):
    """Frozen price report identity and consumed local evidence locations."""

    version: str
    market_rule_version: str
    market_manifest_sha256: str
    output_sha256: dict[str, str]
    input_paths: dict[str, str | None]
    d610: dict[str, object]


def _load(c: DuckDBPyConnection, name: str, path: Path) -> None:
    c.execute(
        f"CREATE TABLE {name} AS SELECT * FROM read_csv(?,header=true,all_varchar=true)",
        [str(path)],
    )


def _verify_manifest(folder: Path, fields: dict[str, str]) -> dict[str, object]:
    manifest: dict[str, object] = json.loads((folder / "manifest.json").read_bytes())
    for name, field in fields.items():
        if file_hash(folder / name) != manifest.get(field):
            raise ValueError("Capstone supplement hash mismatch")
    return manifest


def prepare(
    c: DuckDBPyConnection,
    prices: Path,
    inventory: Path,
    assessments: Path,
    listings: Path,
) -> PriceBaseline:
    """Verify lineage and load frozen prices without dropping null index results."""
    baseline = PriceBaseline.model_validate_json((prices / "summary.json").read_bytes())
    if baseline.market_rule_version != "transaction-market-preview-v2":
        raise ValueError("Require frozen v2 market cohort")
    market_path = baseline.input_paths.get("market")
    listing_path = baseline.input_paths.get("listings")
    if not market_path or not listing_path:
        raise ValueError("Baseline needs market and listing-date evidence")
    market = Path(market_path)
    verified = verify_market(market)
    verify_listings(Path(listing_path), market)
    if file_hash(market / "summary.json") != baseline.market_manifest_sha256:
        raise ValueError("Price and market manifests disagree")
    for name, digest in baseline.output_sha256.items():
        if file_hash(prices / "private" / name) != digest:
            raise ValueError("Frozen price output hash mismatch")
    inventory_manifest = json.loads((inventory / "manifest.json").read_bytes())
    if inventory_manifest["snapshot"]["read_only"] != "on":
        raise ValueError("Inventory must be read-only")
    for name, digest in inventory_manifest["sha256"].items():
        if file_hash(inventory / name) != digest:
            raise ValueError("Inventory hash mismatch")
    for folder, fields in (
        (assessments, {"features.csv": "features_sha256"}),
        (listings, {"listings.csv": "listings_sha256"}),
    ):
        manifest = _verify_manifest(folder, fields)
        if manifest["inventory_sha256"] != file_hash(inventory / "manifest.json"):
            raise ValueError("Supplement inventory lineage mismatch")
    for name, path in {
        "prices": prices / "private/adjusted-sales.csv",
        "base_links": Path(listing_path) / "listings.csv",
        "base_members": market / "private/listed.csv",
        "base_features": market / "private/features.csv",
        "approved": inventory / "approved.csv",
        "documents": inventory / "documents.csv",
        "archive_features": assessments / "features.csv",
        "new_links": listings / "listings.csv",
    }.items():
        _load(c, name, path)
    totals = rows(
        c, "SELECT count(*) n,count(distinct event_id) unique_events FROM prices"
    )[0]
    if (
        totals["n"] != verified.totals.eligible
        or totals["n"] != totals["unique_events"]
    ):
        raise ValueError("Frozen price cohort count or canonical identity mismatch")
    c.execute("""CREATE TABLE geography AS SELECT property_id,
        CASE WHEN count(distinct coalesce(current_municipality,municipality))=1 THEN min(coalesce(current_municipality,municipality)) ELSE 'Unknown or conflicting' END municipality
        FROM approved GROUP BY property_id""")
    c.execute("""CREATE TABLE original_features AS SELECT DISTINCT p.parcel_id,f.observed::date observed,
      f.class_code,try_cast(f.area AS BIGINT) area,f.observed_until::date observed_until,
      'frozen-assessment-source-'||f.source_id source_hash FROM base_features f JOIN prices p USING(property_id)""")
    return baseline


def scenario(c: DuckDBPyConnection, name: str) -> None:
    """Select events before features, keeping auction-date proxies outside primary."""
    c.execute("""CREATE OR REPLACE TABLE links AS SELECT DISTINCT b.property_id,b.auction::date auction,
        b.publication::date AS "publication",b.document_hash source_hash FROM base_links b
        WHERE EXISTS(SELECT 1 FROM base_members m WHERE m.property_id=b.property_id)""")
    if name in ("listing_only", "both"):
        c.execute(
            "INSERT INTO links SELECT DISTINCT property_id,auction::date,publication::date,source_hash FROM new_links"
        )
    c.execute("""CREATE OR REPLACE TABLE cutoffs AS SELECT property_id,
      min(CASE WHEN publication<=auction THEN publication ELSE auction END) cutoff,
      min(auction) auction_proxy,
      bool_or(publication IS NOT NULL AND publication<=auction) has_publication
      FROM links GROUP BY property_id""")
    c.execute("""CREATE OR REPLACE TABLE candidates AS SELECT p.*,coalesce(g.municipality,'Unknown') municipality,
      k.cutoff,k.auction_proxy,
      EXISTS(SELECT 1 FROM links l WHERE l.property_id=p.property_id AND l.publication=k.cutoff AND l.publication<=l.auction) documented_cutoff
      FROM prices p JOIN cutoffs k USING(property_id) LEFT JOIN geography g USING(property_id)""")
    c.execute("""CREATE OR REPLACE TABLE prelisting AS SELECT *,max(sale_date::date) OVER(PARTITION BY parcel_id) latest_sale,
      count(*) OVER(PARTITION BY parcel_id,sale_date) same_day_events
      FROM candidates WHERE documented_cutoff AND sale_date::date<cutoff""")
    c.execute("CREATE OR REPLACE TABLE features AS SELECT * FROM original_features")
    if name in ("trial_2017", "assessment_only", "both"):
        restriction = (
            "WHERE source_hash='8d2f4ef9dcfbb3ff845f4f9ba457230185117a165be19e7c4638aba78216e69e'"
            if name == "trial_2017"
            else ""
        )
        c.execute(
            f"INSERT INTO features SELECT parcel_id,observed::date,class_code,area::bigint,NULL,source_hash FROM archive_features {restriction}"
        )
    c.execute("""CREATE OR REPLACE TABLE dated AS WITH joined AS (
      SELECT p.event_id,f.*,max(f.observed) OVER(PARTITION BY p.event_id) latest_observed
      FROM prelisting p JOIN features f USING(parcel_id) WHERE f.observed<=p.sale_date::date
    ) SELECT j.event_id,observed,
      count(distinct (class_code,area))=1 AND bool_and(class_code='R' AND area>0 AND (observed_until IS NULL OR observed_until>p.sale_date::date)) usable,
      min(area) area,string_agg(distinct j.source_hash,';' ORDER BY j.source_hash) source_hash
      FROM joined j JOIN prelisting p USING(event_id) WHERE observed=latest_observed GROUP BY j.event_id,observed""")
    c.execute("""CREATE OR REPLACE TABLE evaluated AS SELECT p.*,d.observed,d.area,d.source_hash assessment_sources,
      coalesce(d.usable,false) usable,datediff('day',d.observed,p.sale_date::date) assessment_age_days,
      EXISTS(SELECT 1 FROM features f WHERE f.parcel_id=p.parcel_id AND f.observed>p.sale_date::date AND f.class_code='R' AND f.area>0) later_proxy
      FROM prelisting p LEFT JOIN dated d USING(event_id)""")


def count(
    c: DuckDBPyConnection, table: str, condition: str = "true"
) -> dict[str, object]:
    """Count both event and parcel grains explicitly."""
    return rows(
        c,
        f"SELECT count(*) events,count(distinct parcel_id) parcels FROM {table} WHERE {condition}",
    )[0]


def analyze(
    prices: Path, inventory: Path, assessments: Path, listings: Path, root: Path
) -> Path:
    """Write baseline, separate backfill comparisons, age sensitivities and pseudonymous rows."""
    started = time.perf_counter()
    folder = (
        root
        / "reports/transactions/capstone-backfill"
        / (datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid4().hex[:8])
    )
    (folder / "private").mkdir(parents=True)
    key_path = listings / "pseudonym.key"
    if not key_path.exists():
        key_path.write_bytes(secrets.token_bytes(32))
    key = key_path.read_bytes()

    def pseudonym(value: str) -> str:
        return hmac.new(key, value.encode(), hashlib.sha256).hexdigest()[:24]

    funnels: list[dict[str, object]] = []
    coverage: list[dict[str, object]] = []
    join_coverage: list[dict[str, object]] = []
    comparisons: list[dict[str, object]] = []
    with (
        TemporaryDirectory(dir=folder) as work,
        duckdb.connect(str(Path(work) / "capstone.duckdb")) as c,
    ):
        c.execute("SET threads=1")
        c.execute("SET memory_limit='512MB'")
        c.create_function("pseudonym", pseudonym, ["VARCHAR"], "VARCHAR")
        baseline = prepare(c, prices, inventory, assessments, listings)
        inventory_rows = rows(
            c,
            """SELECT strftime(sale_date::date,'%Y-%m') auction_month,
          count(*) FILTER(WHERE document_type='RESULTS') result_documents,
          count(*) FILTER(WHERE document_type='LISTINGS') listing_documents
          FROM documents GROUP BY ALL HAVING result_documents>0 AND listing_documents=0 ORDER BY ALL""",
        )
        results_only = count(
            c,
            "prices",
            "property_id IN (SELECT property_id FROM approved WHERE document_type='RESULTS') AND property_id NOT IN (SELECT property_id FROM base_links)",
        )
        results_months = rows(
            c,
            """SELECT strftime(a.auction::date,'%Y-%m') auction_month,count(distinct p.event_id) eligible_events,count(distinct p.parcel_id) eligible_parcels
          FROM approved a JOIN prices p USING(property_id) WHERE a.document_type='RESULTS'
          AND NOT EXISTS(SELECT 1 FROM base_links b WHERE b.property_id=p.property_id)
          AND NOT EXISTS(SELECT 1 FROM new_links n WHERE n.property_id=p.property_id)
          GROUP BY ALL ORDER BY eligible_parcels DESC,auction_month""",
        )
        baseline_check: dict[str, object] = {}
        for name in SCENARIOS:
            scenario(c, name)
            for stage, table, condition in (
                ("frozen_eligible", "prices", "true"),
                (
                    "approved_sheriff_link",
                    "prices",
                    "property_id IN (SELECT property_id FROM approved)",
                ),
                ("documented_membership", "candidates", "true"),
                ("auction_date_proxy_only", "candidates", "NOT documented_cutoff"),
                ("on_listing_date", "candidates", "sale_date::date=cutoff"),
                ("after_listing_date", "candidates", "sale_date::date>cutoff"),
                ("eligible_prelisting", "prelisting", "true"),
                (
                    "latest_date_ties",
                    "prelisting",
                    "sale_date::date=latest_sale AND same_day_events>1",
                ),
                (
                    "latest_eligible_per_parcel",
                    "evaluated",
                    "sale_date::date=latest_sale AND same_day_events=1",
                ),
                ("historical_area_all_events", "evaluated", "usable"),
                ("later_only_all_events", "evaluated", "NOT usable AND later_proxy"),
            ):
                funnels.append(
                    {"scenario": name, "stage": stage, **count(c, table, condition)}
                )
            if name == "baseline":
                baseline_check = {
                    "prelisting": count(c, "prelisting"),
                    "strict": count(c, "evaluated", "usable"),
                }
                expected = baseline.d610.get("pre_listing")
                if (
                    not isinstance(expected, dict)
                    or baseline_check["prelisting"]
                    != {
                        "events": expected["eligible_events"],
                        "parcels": expected["distinct_parcels"],
                    }
                    or count(c, "evaluated", "usable")["events"]
                    != expected["historical_area_events"]
                ):
                    raise ValueError("Phase 3.5 baseline failed to reproduce")
            for years in (None, 1, 3, 5):
                age = "unrestricted" if years is None else f"{years}y"
                valid = "usable" + (
                    f" AND observed>=sale_date::date-INTERVAL '{years} years'"
                    if years
                    else ""
                )
                funnels.append(
                    {
                        "scenario": name,
                        "stage": f"historical_area_all_events_{age}",
                        **count(c, "evaluated", valid),
                    }
                )
                for selection in ("latest_eligible", "latest_usable"):
                    if selection == "latest_eligible":
                        c.execute(
                            f"CREATE OR REPLACE TABLE selected AS SELECT *,({valid}) accepted FROM evaluated WHERE sale_date::date=latest_sale AND same_day_events=1"
                        )
                    else:
                        c.execute(f"""CREATE OR REPLACE TABLE selected AS SELECT * EXCLUDE(chosen_date),true accepted FROM
                          (SELECT *,max(sale_date::date) OVER(PARTITION BY parcel_id) chosen_date FROM evaluated WHERE {valid})
                          WHERE sale_date::date=chosen_date AND same_day_events=1""")
                    totals = count(c, "selected")
                    accepted = count(c, "selected", "accepted")
                    comparisons.append(
                        {
                            "scenario": name,
                            "selection": selection,
                            "maximum_age": age,
                            "selected": totals,
                            "accepted": accepted,
                            "lost_events": int(str(totals["events"]))
                            - int(str(accepted["events"])),
                            "median_assessment_age_days": rows(
                                c,
                                "SELECT median(assessment_age_days) age_median FROM selected WHERE accepted",
                            )[0]["age_median"],
                        }
                    )
                    for dimension, expression in (
                        ("sale_year", "year(sale_date::date)::varchar"),
                        ("municipality", "municipality"),
                    ):
                        coverage.extend(
                            {
                                "scenario": name,
                                "selection": selection,
                                "maximum_age": age,
                                "dimension": dimension,
                                **row,
                            }
                            for row in rows(
                                c,
                                f"SELECT {expression} AS group_value,count(*) selected_events,count(distinct parcel_id) selected_parcels,count(*) FILTER(WHERE accepted) accepted_events,count(distinct parcel_id) FILTER(WHERE accepted) accepted_parcels FROM selected GROUP BY ALL ORDER BY ALL",
                            )
                        )
                    c.execute(
                        """COPY (SELECT pseudonym('event:'||event_id) observation_id,pseudonym('parcel:'||parcel_id) parcel_key,
                      sale_date,sale_quarter,municipality,cutoff listing_cutoff,nominal,hpi_price,cpi_price,sensitivity_price,
                      hpi_reason,cpi_reason,sensitivity_reason,reference_quarter,observed assessment_date,assessment_age_days,
                      CASE WHEN usable THEN area ELSE NULL END historical_finished_area,usable historical_area_usable,later_proxy,accepted,assessment_sources
                      FROM selected ORDER BY event_id::bigint) TO ? (HEADER,FORMAT CSV)""",
                        [str(folder / f"analysis-{name}-{selection}-{age}.csv")],
                    )
            c.execute(
                "COPY (SELECT * FROM evaluated ORDER BY event_id::bigint) TO ? (HEADER,FORMAT CSV)",
                [str(folder / "private" / f"{name}-events.csv")],
            )
            for dimension, expression in (
                ("sale_year", "year(p.sale_date::date)::varchar"),
                ("municipality", "coalesce(g.municipality,'Unknown')"),
            ):
                join_coverage.extend(
                    {"scenario": name, "dimension": dimension, **row}
                    for row in rows(
                        c,
                        f"""SELECT {expression} AS group_value,
                  count(*) approved_eligible_events,count(distinct p.parcel_id) approved_eligible_parcels,
                  count(k.property_id) listing_events,count(distinct p.parcel_id) FILTER(WHERE k.property_id IS NOT NULL) listing_parcels,
                  count(e.event_id) prelisting_events,count(distinct p.parcel_id) FILTER(WHERE e.event_id IS NOT NULL) prelisting_parcels,
                  count(*) FILTER(WHERE e.usable) historical_area_events,count(distinct p.parcel_id) FILTER(WHERE e.usable) historical_area_parcels
                  FROM prices p LEFT JOIN cutoffs k USING(property_id) LEFT JOIN evaluated e USING(event_id)
                  LEFT JOIN geography g ON g.property_id=p.property_id
                  WHERE p.property_id IN (SELECT property_id FROM approved) GROUP BY ALL ORDER BY ALL""",
                    )
                )
        gains = rows(
            c,
            """SELECT count(distinct n.parcel_id) linked_parcels,count(distinct n.parcel_id) FILTER(WHERE NOT EXISTS(SELECT 1 FROM base_links b WHERE b.property_id=n.property_id)) newly_documented_parcels FROM new_links n""",
        )[0]
        remaining_results_only = count(
            c,
            "prices",
            "property_id IN (SELECT property_id FROM approved WHERE document_type='RESULTS') AND property_id NOT IN (SELECT property_id FROM base_links) AND property_id NOT IN (SELECT property_id FROM new_links)",
        )
        c.execute("""CREATE TABLE results_proxy AS SELECT p.*,r.auction_proxy FROM prices p JOIN
          (SELECT property_id,min(auction::date) auction_proxy FROM approved WHERE document_type='RESULTS' GROUP BY property_id) r USING(property_id)
          WHERE NOT EXISTS(SELECT 1 FROM base_links b WHERE b.property_id=p.property_id)
          AND NOT EXISTS(SELECT 1 FROM new_links n WHERE n.property_id=p.property_id)""")
        results_proxy = {
            "definition": "Results-only auction dates are proxies, not documented listing dates; excluded from primary sample.",
            "eligible": count(c, "results_proxy"),
            "before_auction_proxy": count(
                c, "results_proxy", "sale_date::date<auction_proxy"
            ),
            "on_auction_proxy": count(
                c, "results_proxy", "sale_date::date=auction_proxy"
            ),
            "after_auction_proxy": count(
                c, "results_proxy", "sale_date::date>auction_proxy"
            ),
        }
        priorities = rows(
            c,
            """SELECT year(sale_date::date) sale_year,municipality,count(*) latest_events,
          count(*) FILTER(WHERE NOT usable) no_prior_usable_area,
          count(*) FILTER(WHERE NOT usable OR observed<sale_date::date-INTERVAL '1 year') fails_one_year,
          min(sale_date) earliest_sale,max(sale_date) latest_sale
          FROM evaluated WHERE sale_date::date=latest_sale AND same_day_events=1 GROUP BY ALL ORDER BY fails_one_year DESC,sale_year,municipality""",
        )
    for name, value in {
        "funnel": funnels,
        "comparisons": comparisons,
        "coverage": coverage,
        "join_coverage": join_coverage,
        "results_only_months": inventory_rows,
        "listing_priorities": results_months,
        "assessment_priorities": priorities,
        "results_only_proxy": results_proxy,
    }.items():
        write_json(folder / f"{name}.json", value)
    with (
        (folder / "analysis-both-latest_eligible-unrestricted.csv").open(
            newline="", encoding="utf-8"
        ) as source,
        (folder / "primary-sample.csv").open(
            "w", newline="", encoding="utf-8"
        ) as target,
    ):
        reader = csv.DictReader(source)
        writer = csv.DictWriter(target, fieldnames=reader.fieldnames or [])
        writer.writeheader()
        writer.writerows(row for row in reader if row["accepted"] == "true")
    summary = {
        "version": VERSION,
        "created_at": datetime.now(UTC),
        "baseline": baseline_check,
        "listing_gains": gains,
        "results_only_eligible": results_only,
        "remaining_results_only_eligible": remaining_results_only,
        "results_only_proxy": results_proxy,
        "comparisons": comparisons,
        "elapsed_seconds": round(time.perf_counter() - started, 3),
        "inputs": {
            label: {"path": str(path.resolve()), "sha256": file_hash(path)}
            for label, path in {
                "prices": prices / "summary.json",
                "inventory": inventory / "manifest.json",
                "assessments": assessments / "manifest.json",
                "listings": listings / "manifest.json",
            }.items()
        },
        "limitations": "Retrospective association sample; observation dates are not proof of historical publication availability. Current approved geography is descriptive only. Pseudonymous rows retain dates and prices and are not anonymous; keep local. Latest-sale ties excluded rather than broken arbitrarily. Missing adjusted prices never filter sample membership. No regression or model training.",
        "output_sha256": {p.name: file_hash(p) for p in folder.glob("*.csv")},
    }
    write_json(
        folder / "source-manifest.json",
        {
            "inputs": summary["inputs"],
            "assessments": json.loads((assessments / "manifest.json").read_bytes()),
            "listings": json.loads((listings / "manifest.json").read_bytes()),
            "pseudonym_key_sha256": file_hash(key_path),
        },
    )
    write_json(folder / "summary.json", summary)
    return folder / "summary.json"
