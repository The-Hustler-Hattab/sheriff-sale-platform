"""Offline research-cohort audit; results-based auction dates remain explicit proxies."""

import hashlib
import hmac
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb

from sheriff_pipeline.assessments.analysis import rows
from sheriff_pipeline.assessments.csv_layout import file_hash
from sheriff_pipeline.transactions.capstone import count, prepare, scenario
from sheriff_pipeline.transactions.market_snapshot import write_json

VERSION = "d610-expansion-evidence-v1"


def analyze(
    prices: Path,
    inventory: Path,
    assessments: Path,
    listings: Path,
    baseline: Path,
    output: Path,
) -> Path:
    """Compare frozen documented and results-supported samples without changing either."""
    output.mkdir(parents=True, exist_ok=False)
    key = (listings / "pseudonym.key").read_bytes()

    def pseudonym(value: str) -> str:
        return hmac.new(key, value.encode(), hashlib.sha256).hexdigest()[:24]

    with (
        TemporaryDirectory(dir=output) as work,
        duckdb.connect(str(Path(work) / "analysis.duckdb")) as c,
    ):
        c.execute("SET threads=1")
        c.execute("SET memory_limit='512MB'")
        c.create_function("pseudonym", pseudonym, ["VARCHAR"], "VARCHAR")
        prepare(c, prices, inventory, assessments, listings)
        scenario(c, "both")
        strict_events = count(c, "evaluated")
        strict = count(
            c,
            "evaluated",
            "sale_date::date=latest_sale AND same_day_events=1 AND usable AND observed>=sale_date::date-INTERVAL '5 years'",
        )
        if strict != {"events": 59, "parcels": 59} or strict_events != {
            "events": 85,
            "parcels": 77,
        }:
            raise ValueError("Frozen five-year baseline failed reconciliation")
        c.execute(
            "CREATE TABLE strict_selected AS SELECT * FROM evaluated WHERE sale_date::date=latest_sale AND same_day_events=1"
        )
        prior_manifest = json.loads((baseline / "manifest.json").read_bytes())
        prior_data = baseline / "research-data.csv"
        if file_hash(prior_data) != prior_manifest["outputs"]["research-data.csv"]:
            raise ValueError("Prior research dataset hash mismatch")
        c.execute(
            "CREATE TABLE prior_research AS SELECT * FROM read_csv(?,header=true,all_varchar=true)",
            [str(prior_data)],
        )
        difference = rows(
            c,
            """SELECT count(*) n FROM (
          (SELECT pseudonym('parcel:'||parcel_id) parcel_key,pseudonym('event:'||event_id) observation_id
           FROM strict_selected WHERE usable AND observed>=sale_date::date-INTERVAL '5 years'
           EXCEPT SELECT parcel_key,observation_id FROM prior_research)
          UNION ALL
          (SELECT parcel_key,observation_id FROM prior_research EXCEPT
           SELECT pseudonym('parcel:'||parcel_id),pseudonym('event:'||event_id)
           FROM strict_selected WHERE usable AND observed>=sale_date::date-INTERVAL '5 years'))""",
        )[0]["n"]
        if difference or len(rows(c, "SELECT parcel_key FROM prior_research")) != 59:
            raise ValueError("Strict cohort does not match frozen research membership")
        # Only properties with no documented listing are admitted into the proxy cohort.
        # The temporary date column is interpreted solely as an auction-date bound,
        # not a publication or evidence of when the listing became available.
        c.execute("""CREATE TABLE proxy_links AS SELECT property_id,min(auction::date) cutoff
          FROM approved a WHERE document_type='RESULTS' AND auction IS NOT NULL
          AND NOT EXISTS(SELECT 1 FROM base_links b WHERE b.property_id=a.property_id)
          AND NOT EXISTS(SELECT 1 FROM new_links n WHERE n.property_id=a.property_id)
          GROUP BY property_id""")
        c.execute("""INSERT INTO new_links SELECT property_id,NULL,cutoff::varchar,cutoff::varchar,'RESULT_AUCTION_PROXY'
          FROM proxy_links""")
        scenario(c, "both")
        c.execute(
            "CREATE TABLE proxy_events AS SELECT e.* FROM evaluated e JOIN proxy_links p USING(property_id)"
        )
        c.execute(
            "CREATE TABLE proxy_selected AS SELECT * FROM proxy_events WHERE sale_date::date=latest_sale AND same_day_events=1"
        )
        five = "usable AND observed>=sale_date::date-INTERVAL '5 years'"
        proxy_events = count(c, "proxy_events")
        proxy_selected = count(c, "proxy_selected")
        proxy_qualified = count(c, "proxy_selected", five)
        proxy_later = count(c, "proxy_selected", "NOT usable AND later_proxy")
        proxy_missing = count(c, "proxy_selected", "NOT usable AND NOT later_proxy")
        age_excluded = count(
            c,
            "proxy_selected",
            "usable AND observed<sale_date::date-INTERVAL '5 years'",
        )
        overlap = rows(
            c,
            "SELECT count(*) n FROM strict_selected s JOIN proxy_selected p USING(parcel_id)",
        )[0]["n"]
        if overlap:
            raise ValueError("Strict and results-only proxy parcels must be disjoint")
        c.execute(
            """COPY (SELECT pseudonym('event:'||event_id) observation_id,pseudonym('parcel:'||parcel_id) parcel_key,
          year(sale_date::date) sale_year,municipality,nominal,hpi_price,cpi_price,sensitivity_price,
          area historical_finished_area,assessment_age_days,usable,later_proxy,
          CASE WHEN usable AND observed>=sale_date::date-INTERVAL '5 years' THEN true ELSE false END regression_ready,
          'official_results_auction_date_proxy_not_documented_listing_date' evidence_type
          FROM proxy_selected ORDER BY event_id::bigint) TO ? (HEADER,FORMAT CSV)""",
            [str(output / "results-auction-proxy-candidates.csv")],
        )
        c.execute(
            """COPY (SELECT pseudonym('event:'||event_id) observation_id,pseudonym('parcel:'||parcel_id) parcel_key,
          year(sale_date::date) sale_year,municipality,nominal,hpi_price,cpi_price,sensitivity_price,
          area historical_finished_area,assessment_age_days,
          'documented_listing' evidence_type FROM strict_selected
          WHERE usable AND observed>=sale_date::date-INTERVAL '5 years' ORDER BY event_id::bigint) TO ? (HEADER,FORMAT CSV)""",
            [str(output / "documented-strict-cohort.csv")],
        )
        c.execute(
            """COPY (SELECT pseudonym('event:'||event_id) observation_id,pseudonym('parcel:'||parcel_id) parcel_key,
          year(sale_date::date) sale_year,municipality,nominal,hpi_price,cpi_price,sensitivity_price,
          area historical_finished_area,assessment_age_days,'documented_listing' evidence_type
          FROM strict_selected WHERE usable AND observed>=sale_date::date-INTERVAL '5 years'
          UNION ALL
          SELECT pseudonym('event:'||event_id),pseudonym('parcel:'||parcel_id),
          year(sale_date::date),municipality,nominal,hpi_price,cpi_price,sensitivity_price,
          area,assessment_age_days,'official_results_auction_date_proxy_not_documented_listing_date'
          FROM proxy_selected WHERE usable AND observed>=sale_date::date-INTERVAL '5 years'
          ORDER BY parcel_key) TO ? (HEADER,FORMAT CSV)""",
            [str(output / "combined-candidates-including-auction-proxies.csv")],
        )
        coverage = rows(
            c,
            """SELECT 'results_auction_proxy' cohort,year(sale_date::date) sale_year,municipality,
          count(*) selected_parcels,count(*) FILTER(WHERE usable AND observed>=sale_date::date-INTERVAL '5 years') ready,
          count(*) FILTER(WHERE NOT usable AND later_proxy) later_only FROM proxy_selected GROUP BY ALL ORDER BY ALL""",
        )
        coverage += rows(
            c,
            """SELECT 'documented_listing' cohort,year(sale_date::date) sale_year,municipality,
          count(*) selected_parcels,count(*) FILTER(WHERE usable AND observed>=sale_date::date-INTERVAL '5 years') ready,
          count(*) FILTER(WHERE NOT usable AND later_proxy) later_only FROM strict_selected GROUP BY ALL ORDER BY ALL""",
        )
        quality = {
            "proxy_preauction_events": proxy_events,
            "proxy_selected_latest": proxy_selected,
            "proxy_prior_residential_area": count(c, "proxy_selected", "usable"),
            "proxy_within_five_years": proxy_qualified,
            "proxy_later_only": proxy_later,
            "proxy_no_usable_area": proxy_missing,
            "proxy_prior_area_older_than_five_years": age_excluded,
            "same_day_latest_events_excluded": count(
                c, "proxy_events", "sale_date::date=latest_sale AND same_day_events>1"
            ),
            "strict_proxy_overlap_parcels": overlap,
        }
        write_json(output / "coverage.json", coverage)
        write_json(output / "data-quality.json", quality)
        write_json(
            output / "sample-funnel.json",
            [
                {
                    "cohort": "documented_listing",
                    "stage": "eligible_before_documented_listing",
                    "events": 85,
                    "parcels": 77,
                },
                {
                    "cohort": "documented_listing",
                    "stage": "latest_eligible_per_parcel",
                    "events": 77,
                    "parcels": 77,
                },
                {
                    "cohort": "documented_listing",
                    "stage": "prior_residential_area",
                    "events": 61,
                    "parcels": 61,
                },
                {
                    "cohort": "documented_listing",
                    "stage": "five_year_ready",
                    "events": 59,
                    "parcels": 59,
                },
                {
                    "cohort": "results_auction_proxy",
                    "stage": "eligible_before_auction",
                    **proxy_events,
                },
                {
                    "cohort": "results_auction_proxy",
                    "stage": "latest_eligible_per_parcel",
                    **proxy_selected,
                },
                {
                    "cohort": "results_auction_proxy",
                    "stage": "prior_residential_area",
                    **count(c, "proxy_selected", "usable"),
                },
                {
                    "cohort": "results_auction_proxy",
                    "stage": "five_year_ready",
                    **proxy_qualified,
                },
                {
                    "cohort": "results_auction_proxy",
                    "stage": "later_only_excluded",
                    **proxy_later,
                },
            ],
        )
        summary = {
            "version": VERSION,
            "documented_strict": strict,
            "documented_prelisting_events": strict_events,
            "results_supported_auction_proxy": quality,
            "combined_documented_and_results_proxy_ready": 59
            + int(str(proxy_qualified["parcels"])),
            "interpretation": "Results establish documented sheriff sale exposure; auction dates do not establish first listing dates. Proxy results are sensitivity candidates, not additions to the strict pre-listing cohort.",
            "inputs": {
                "prices": file_hash(prices / "summary.json"),
                "inventory": file_hash(inventory / "manifest.json"),
                "assessments": file_hash(assessments / "manifest.json"),
                "listings": file_hash(listings / "manifest.json"),
                "prior_research": file_hash(baseline / "manifest.json"),
            },
            "output_hashes": {
                p.name: file_hash(p) for p in output.iterdir() if p.is_file()
            },
        }
        write_json(output / "summary.json", summary)
    return output / "summary.json"
