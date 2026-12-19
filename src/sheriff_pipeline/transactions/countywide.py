"""Reproducible countywide residential datasets with parcel-disjoint holdouts."""

import hashlib
import hmac
import json
from datetime import date, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from zoneinfo import ZoneInfo

import duckdb

from sheriff_pipeline.assessments.analysis import rows
from sheriff_pipeline.assessments.csv_layout import file_hash
from sheriff_pipeline.transactions.market_snapshot import write_json
from sheriff_pipeline.transactions.price_evidence import verify_market

VERSION = "countywide-residential-v1"


def build(
    market: Path,
    prices: Path,
    inventory: Path,
    listings: Path,
    projection: Path,
    key_path: Path,
    output: Path,
    valuation_date: date,
    split_date: date,
) -> Path:
    """Construct event-level data locally; reserve sheriff and future-period parcels."""
    evidence = verify_market(market)
    p = json.loads((prices / "summary.json").read_bytes())
    a = json.loads((projection / "manifest.json").read_bytes())
    inv = json.loads((inventory / "manifest.json").read_bytes())
    listed = json.loads((listings / "manifest.json").read_bytes())
    for expected, actual in (
        (a["market_manifest_sha256"], file_hash(market / "summary.json")),
        (a["price_manifest_sha256"], file_hash(prices / "summary.json")),
        (a["inventory_manifest_sha256"], file_hash(inventory / "manifest.json")),
        (a["features_sha256"], file_hash(projection / "features.parquet")),
        (p["market_manifest_sha256"], file_hash(market / "summary.json")),
        (listed["inventory_sha256"], file_hash(inventory / "manifest.json")),
        (listed["listings_sha256"], file_hash(listings / "listings.csv")),
    ):
        if expected != actual:
            raise ValueError("Frozen input lineage mismatch")
    if inv["snapshot"]["read_only"] != "on":
        raise ValueError("Inventory is not read-only evidence")
    for name, digest in inv["sha256"].items():
        if file_hash(inventory / name) != digest:
            raise ValueError("Inventory evidence hash mismatch")
    sale_file = prices / "private/adjusted-sales.csv"
    if file_hash(sale_file) != p["output_sha256"]["adjusted-sales.csv"]:
        raise ValueError("Sale evidence hash mismatch")
    key = key_path.read_bytes()

    def pseudonym(value: str) -> str:
        return hmac.new(key, value.encode(), hashlib.sha256).hexdigest()[:24]

    output.mkdir(parents=True, exist_ok=False)
    with (
        TemporaryDirectory(dir=output) as temp,
        duckdb.connect(str(Path(temp) / "county.duckdb")) as c,
    ):
        c.execute("SET threads=1")
        c.execute("SET memory_limit='1GB'")
        c.execute("SET preserve_insertion_order=false")
        c.create_function("pseudonym", pseudonym, ["VARCHAR"], "VARCHAR")
        for name, path in {
            "prices": sale_file,
            "approved": inventory / "approved.csv",
            "identities": inventory / "identities.csv",
            "base_listed": market / "private/listed.csv",
            "new_listed": listings / "listings.csv",
            "current_features": market / "private/features.csv",
        }.items():
            c.execute(
                f"CREATE TABLE {name} AS SELECT * FROM read_csv(?,header=true,all_varchar=true)",
                [str(path)],
            )
        baseline = rows(
            c,
            "SELECT count(*) events,count(distinct event_id) unique_events,count(distinct parcel_id) parcels,count(hpi_price) fhfa_adjustable FROM prices",
        )[0]
        if (
            baseline["events"],
            baseline["unique_events"],
            baseline["parcels"],
            baseline["fhfa_adjustable"],
        ) != (
            evidence.totals.eligible,
            evidence.totals.eligible,
            p["totals"]["distinct_parcels"],
            p["coverage"][0]["adjusted"],
        ):
            raise ValueError("Frozen baseline reconciliation failed")
        c.execute(
            "CREATE TABLE historical AS SELECT * FROM read_parquet(?)",
            [str(projection / "features.parquet")],
        )
        c.execute(
            "CREATE TABLE known_availability(source_hash VARCHAR,available_by DATE)"
        )
        for member in a.get("members", []):
            retrieved = datetime.fromisoformat(
                member["retrieved_at"].replace("Z", "+00:00")
            )
            if retrieved.tzinfo is None:
                raise ValueError("Archive retrieval timestamp must have a timezone")
            c.execute(
                "INSERT INTO known_availability VALUES (?,?)",
                [
                    member["sha256"],
                    retrieved.astimezone(ZoneInfo("America/New_York")).date(),
                ],
            )
        c.execute("""INSERT INTO known_availability SELECT DISTINCT 'frozen-assessment-source-'||source_id,
          (downloaded_at::timestamptz AT TIME ZONE 'America/New_York')::date FROM current_features WHERE downloaded_at IS NOT NULL""")
        expired = rows(
            c,
            "SELECT count(*) n FROM current_features WHERE observed_until IS NOT NULL",
        )[0]["n"]
        if expired:
            raise ValueError(
                "Dated assessment intervals require explicit as-of interval handling"
            )
        c.execute("""CREATE TABLE current_observations AS SELECT DISTINCT i.parcel_id, f.observed::date observed,
            f.class_code,try_cast(f.area AS BIGINT) area,NULL::VARCHAR municipality,NULL::INTEGER bedrooms,
            NULL::INTEGER full_baths,NULL::INTEGER half_baths,NULL::INTEGER year_built,NULL::INTEGER assessment_year,
            'frozen-assessment-source-'||f.source_id source_hash FROM current_features f JOIN identities i USING(property_id)
            WHERE f.observed IS NOT NULL AND f.observed_until IS NULL
            AND (EXISTS(SELECT 1 FROM prices p WHERE p.property_id=i.property_id)
                 OR EXISTS(SELECT 1 FROM approved a WHERE a.property_id=i.property_id))""")
        c.execute(
            "CREATE TABLE all_features AS SELECT * FROM historical UNION ALL SELECT * FROM current_observations"
        )
        c.execute("""CREATE TABLE features AS SELECT parcel_id,observed,
          count(distinct (class_code,area,municipality,bedrooms,full_baths,half_baths,year_built,assessment_year))>1 conflicting,
          min(class_code) class_code,min(area) area,min(municipality) municipality,min(bedrooms) bedrooms,
          min(full_baths) full_baths,min(half_baths) half_baths,min(year_built) year_built,min(assessment_year) assessment_year,
          string_agg(distinct f.source_hash,';' ORDER BY f.source_hash) source_hash,min(k.available_by) available_by
          FROM all_features f LEFT JOIN known_availability k ON k.source_hash=f.source_hash GROUP BY parcel_id,observed""")
        c.execute("""CREATE TABLE matched AS SELECT p.*,f.observed,f.conflicting,f.class_code,f.area,f.municipality,
          f.bedrooms,f.full_baths,f.half_baths,f.year_built,f.assessment_year,f.source_hash assessment_sources,f.available_by,
          coalesce(f.available_by<p.sale_date::date,false) feature_vintage_available_by_sale,
          datediff('day',f.observed,p.sale_date::date) assessment_age_days,
          EXISTS(SELECT 1 FROM features later WHERE later.parcel_id=p.parcel_id AND later.observed>p.sale_date::date AND NOT later.conflicting AND later.class_code='R' AND later.area>0) later_residential_proxy,
          EXISTS(SELECT 1 FROM approved s WHERE s.property_id=p.property_id) sheriff_linked
          FROM prices p ASOF LEFT JOIN features f ON p.parcel_id=f.parcel_id AND p.sale_date::date>=f.observed""")
        c.execute("""CREATE TABLE evaluated AS SELECT *,
          CASE WHEN observed IS NULL THEN 'missing_prior_assessment' WHEN conflicting THEN 'conflicting_assessment'
            WHEN class_code IS NULL THEN 'missing_classification' WHEN class_code<>'R' THEN 'nonresidential'
            WHEN area IS NULL THEN 'missing_area' WHEN area<=0 THEN 'nonpositive_area'
            WHEN try_cast(nominal AS DECIMAL(24,2)) IS NULL OR try_cast(nominal AS DECIMAL(24,2))<=0 THEN 'invalid_price' ELSE 'ready' END quality_reason,
          CASE WHEN area>0 THEN try_cast(nominal AS DECIMAL(24,2))/area END price_per_sqft
          FROM matched""")
        cnt = rows(
            c,
            "SELECT count(*) events,count(distinct event_id) unique_events,count(distinct parcel_id) parcels FROM evaluated",
        )[0]
        if (
            cnt["events"] != baseline["events"]
            or cnt["unique_events"] != baseline["events"]
        ):
            raise ValueError("Assessment join multiplied or dropped events")
        c.execute(
            """CREATE TABLE split_parcels AS SELECT parcel_id,
            CASE WHEN bool_or(sheriff_linked) THEN 'external_sheriff_validation'
                 WHEN bool_or(sale_date::date>=?::date) THEN 'chronological_test'
                 ELSE 'chronological_train' END split FROM evaluated WHERE quality_reason='ready' GROUP BY parcel_id""",
            [split_date],
        )
        c.execute(
            """CREATE TABLE final AS SELECT e.*,s.split,
            CASE WHEN e.quality_reason<>'ready' THEN NULL
                 WHEN s.split='chronological_test' AND e.sale_date::date<?::date THEN 'excluded_earlier_sale_of_test_parcel'
                 ELSE s.split END event_partition
            FROM evaluated e LEFT JOIN split_parcels s USING(parcel_id)""",
            [split_date],
        )
        c.execute(
            """CREATE TABLE listing_ids AS SELECT DISTINCT property_id FROM base_listed UNION SELECT DISTINCT property_id FROM new_listed"""
        )
        c.execute(
            """CREATE TABLE targets AS SELECT i.property_id,i.parcel_id,f.observed,f.conflicting,f.class_code,f.area,f.municipality,
          f.bedrooms,f.full_baths,f.half_baths,f.year_built,f.assessment_year,f.source_hash assessment_sources,
          datediff('day',f.observed,i.valuation_date) assessment_age_days,f.available_by FROM (SELECT i.*,?::date valuation_date FROM identities i JOIN listing_ids l USING(property_id)) i
          ASOF LEFT JOIN (SELECT * FROM features WHERE available_by<=?::date) f ON i.parcel_id=f.parcel_id AND i.valuation_date>=f.observed""",
            [valuation_date, valuation_date],
        )
        conditions = {
            "all": "true",
            "prior_assessment": "observed IS NOT NULL",
            "conflicting_assessment": "conflicting",
            "missing_assessment": "observed IS NULL",
            "residential": "NOT conflicting AND class_code='R'",
            "area_missing": "NOT conflicting AND class_code='R' AND area IS NULL",
            "area_nonpositive": "NOT conflicting AND class_code='R' AND area<=0",
            "nonresidential": "NOT conflicting AND class_code IS NOT NULL AND class_code<>'R'",
            "ready": "quality_reason='ready'",
        }
        funnel = [
            {
                "stage": name,
                **rows(
                    c,
                    f"SELECT count(*) events,count(distinct parcel_id) parcels FROM final WHERE {cond}",
                )[0],
            }
            for name, cond in conditions.items()
        ]
        ages = [
            {
                "max_age": label,
                **rows(
                    c,
                    f"SELECT count(*) events,count(distinct parcel_id) parcels FROM final WHERE quality_reason='ready' {condition}",
                )[0],
            }
            for label, condition in [
                ("unrestricted", ""),
                ("1y", "AND observed>=sale_date::date-INTERVAL '1 year'"),
                ("3y", "AND observed>=sale_date::date-INTERVAL '3 years'"),
                ("5y", "AND observed>=sale_date::date-INTERVAL '5 years'"),
            ]
        ]
        quality = rows(
            c,
            """SELECT quality_reason,count(*) events,count(distinct parcel_id) parcels FROM final GROUP BY ALL ORDER BY ALL""",
        )
        statistics = rows(
            c,
            """SELECT count(*) events,count(distinct parcel_id) parcels,count(*)-count(distinct parcel_id) repeat_events,
          count(*) FILTER(WHERE nominal IS NULL OR try_cast(nominal AS DECIMAL(24,2))<=0) bad_price,
          count(*) FILTER(WHERE hpi_price IS NULL) missing_hpi,
          quantile_cont(try_cast(nominal AS DOUBLE),0.25) q1_price,quantile_cont(try_cast(nominal AS DOUBLE),0.75) q3_price,
          quantile_cont(area,0.25) q1_area,quantile_cont(area,0.75) q3_area,
          quantile_cont(price_per_sqft,0.25) q1_ppsf,quantile_cont(price_per_sqft,0.75) q3_ppsf
          FROM final WHERE quality_reason='ready'""",
        )[0]
        outliers = rows(
            c,
            """WITH f AS (SELECT *,quantile_cont(try_cast(nominal AS DOUBLE),0.25) OVER() q1p,quantile_cont(try_cast(nominal AS DOUBLE),0.75) OVER() q3p,
          quantile_cont(area,0.25) OVER() q1a,quantile_cont(area,0.75) OVER() q3a,quantile_cont(price_per_sqft,0.25) OVER() q1s,quantile_cont(price_per_sqft,0.75) OVER() q3s FROM final WHERE quality_reason='ready')
          SELECT count(*) FILTER(WHERE try_cast(nominal AS DOUBLE)<q1p-1.5*(q3p-q1p) OR try_cast(nominal AS DOUBLE)>q3p+1.5*(q3p-q1p)) price_flag,
          count(*) FILTER(WHERE area<q1a-1.5*(q3a-q1a) OR area>q3a+1.5*(q3a-q1a)) area_flag,
          count(*) FILTER(WHERE price_per_sqft<q1s-1.5*(q3s-q1s) OR price_per_sqft>q3s+1.5*(q3s-q1s)) ppsf_flag FROM f""",
        )[0]
        coverage = rows(
            c,
            "SELECT year(sale_date::date) sale_year,coalesce(municipality,'Unknown') municipality,quality_reason,count(*) events,count(distinct parcel_id) parcels FROM final GROUP BY ALL ORDER BY ALL",
        )
        partitions = rows(
            c,
            "SELECT coalesce(event_partition,'not_ready') AS partition_name,count(*) events,count(distinct parcel_id) parcels FROM final GROUP BY ALL ORDER BY ALL",
        )
        target_counts = rows(
            c,
            """SELECT count(*) documented_listed_properties,count(*) FILTER(WHERE observed IS NOT NULL) with_assessment,
          count(*) FILTER(WHERE NOT conflicting AND class_code='R') residential,
          count(*) FILTER(WHERE NOT conflicting AND class_code='R' AND area>0) valuation_ready,
          count(*) FILTER(WHERE conflicting) conflicting FROM targets""",
        )[0]
        details = rows(
            c,
            """SELECT count(*) FILTER(WHERE observed IS NULL AND later_residential_proxy) missing_prior_with_later_residential_proxy,
          count(*) FILTER(WHERE quality_reason='ready' AND bedrooms IS NULL) missing_bedrooms_ready,
          count(*) FILTER(WHERE quality_reason='ready' AND (full_baths IS NULL OR half_baths IS NULL)) missing_bathroom_components_ready,
          count(*) FILTER(WHERE quality_reason='ready' AND year_built IS NULL) missing_year_built_ready,
          count(*) FILTER(WHERE quality_reason='ready' AND assessment_year IS NULL) missing_assessment_year_ready,
          count(*) FILTER(WHERE quality_reason='ready' AND municipality IS NULL) missing_municipality_ready,
          count(*) FILTER(WHERE quality_reason='ready' AND feature_vintage_available_by_sale) vintage_verified_ready,
          count(*) FILTER(WHERE quality_reason='ready' AND NOT feature_vintage_available_by_sale) vintage_unverified_ready,
          count(*) FILTER(WHERE quality_reason='ready' AND feature_vintage_available_by_sale AND event_partition='chronological_train') vintage_verified_train,
          count(*) FILTER(WHERE quality_reason='ready' AND feature_vintage_available_by_sale AND event_partition='chronological_test') vintage_verified_test,
          count(*) FILTER(WHERE quality_reason='ready' AND feature_vintage_available_by_sale AND event_partition='external_sheriff_validation') vintage_verified_external,
          count(*) FILTER(WHERE try_cast(nominal AS DECIMAL(24,2)) IS NULL OR try_cast(nominal AS DECIMAL(24,2))<=0) invalid_prices_all
          FROM final""",
        )[0]
        repeat = rows(
            c,
            "SELECT count(*) repeat_parcels FROM (SELECT parcel_id FROM final WHERE quality_reason='ready' GROUP BY parcel_id HAVING count(*)>1)",
        )[0]
        sheriff_totals = rows(
            c,
            "SELECT count(distinct property_id) properties,count(distinct parcel_id) parcels FROM approved",
        )[0]
        export = """pseudonym('event:'||event_id) transaction_key,pseudonym('parcel:'||parcel_id) parcel_key,
          year(sale_date::date) sale_year,sale_quarter,nominal,hpi_price,cpi_price,sensitivity_price,
          area finished_living_area,class_code,municipality,bedrooms,full_baths,half_baths,year_built,assessment_year,
          observed assessment_date,assessment_age_days,assessment_sources,available_by,feature_vintage_available_by_sale,quality_reason,later_residential_proxy,sheriff_linked,event_partition"""
        safe_export = export.replace(
            "nominal,hpi_price,cpi_price,sensitivity_price,", "nominal,"
        ).replace(",later_residential_proxy", "")
        for label, value, first, third in (
            ("price", "try_cast(nominal AS DOUBLE)", "q1_price", "q3_price"),
            ("area", "area", "q1_area", "q3_area"),
            ("price_per_sqft", "price_per_sqft", "q1_ppsf", "q3_ppsf"),
        ):
            if statistics[first] is None or statistics[third] is None:
                export += f", NULL::BOOLEAN {label}_iqr_outlier"
                continue
            q1 = float(str(statistics[first]))
            q3 = float(str(statistics[third]))
            export += f", CASE WHEN quality_reason='ready' THEN ({value} < {q1 - 1.5 * (q3 - q1)} OR {value} > {q3 + 1.5 * (q3 - q1)}) END {label}_iqr_outlier"
        c.execute(
            f"COPY (SELECT {export} FROM final ORDER BY event_id::bigint) TO ? (HEADER,FORMAT CSV)",
            [str(output / "countywide-events.csv")],
        )
        c.execute(
            f"COPY (SELECT {export} FROM final WHERE quality_reason='ready' ORDER BY event_id::bigint) TO ? (HEADER,FORMAT CSV)",
            [str(output / "countywide-residential-ready.csv")],
        )
        c.execute(
            f"COPY (SELECT {export} FROM final WHERE quality_reason='ready' AND sheriff_linked ORDER BY event_id::bigint) TO ? (HEADER,FORMAT CSV)",
            [str(output / "sheriff-validation.csv")],
        )
        c.execute(
            f"COPY (SELECT {safe_export} FROM final WHERE quality_reason='ready' AND sheriff_linked AND feature_vintage_available_by_sale ORDER BY event_id::bigint) TO ? (HEADER,FORMAT CSV)",
            [str(output / "as-of-vintage-sheriff-validation.csv")],
        )
        c.execute(
            f"COPY (SELECT {export} FROM final WHERE quality_reason='ready' AND event_partition IN ('chronological_train','chronological_test') ORDER BY event_id::bigint) TO ? (HEADER,FORMAT CSV)",
            [str(output / "retrospective-train-test.csv")],
        )
        c.execute(
            f"COPY (SELECT {safe_export} FROM final WHERE quality_reason='ready' AND feature_vintage_available_by_sale AND event_partition IN ('chronological_train','chronological_test') ORDER BY event_id::bigint) TO ? (HEADER,FORMAT CSV)",
            [str(output / "as-of-vintage-train-test.csv")],
        )
        c.execute(
            """COPY (SELECT pseudonym('parcel:'||parcel_id) parcel_key,observed assessment_date,assessment_age_days,
          class_code,area finished_living_area,municipality,bedrooms,full_baths,half_baths,year_built,assessment_year,
          assessment_sources,available_by,conflicting,coalesce(NOT conflicting AND class_code='R' AND area>0,false) valuation_ready FROM targets ORDER BY property_id::bigint) TO ? (HEADER,FORMAT CSV)""",
            [str(output / "sheriff-listing-targets.csv")],
        )
        overlap = rows(
            c,
            "SELECT count(*) n FROM (SELECT DISTINCT parcel_id FROM final WHERE event_partition='chronological_train' INTERSECT SELECT DISTINCT parcel_id FROM final WHERE event_partition='chronological_test')",
        )[0]["n"]
        sheriff_overlap = rows(
            c,
            "SELECT count(*) n FROM (SELECT DISTINCT parcel_id FROM final WHERE event_partition IN ('chronological_train','chronological_test') INTERSECT SELECT DISTINCT parcel_id FROM final WHERE sheriff_linked)",
        )[0]["n"]
        if overlap or sheriff_overlap:
            raise ValueError("Parcel separation invariant failed")
        result = {
            "version": VERSION,
            "reference_quarter": p["reference_quarter"],
            "canonical_events": evidence.totals.events,
            "baseline": baseline,
            "valuation_date": valuation_date,
            "split_date": split_date,
            "funnel": funnel,
            "assessment_age_coverage": ages,
            "quality": quality,
            "ready_statistics": statistics,
            "additional_quality": details,
            "repeat_sales": repeat,
            "iqr_outlier_flags": outliers,
            "partitions": partitions,
            "sheriff_linked": sheriff_totals,
            "sheriff_listing_targets": target_counts,
            "training_test_overlap_parcels": overlap,
            "training_sheriff_overlap_parcels": sheriff_overlap,
            "limitations": "FHFA and CPI adjusted prices use retrospectively retrieved 2026 vintages and cannot support a historical as-of backtest. For chronological modeling use nominal prices until contemporaneous index releases are established. Historic assessment observation dates do not prove publication availability; the as-of-vintage split requires locally observed retrieval by the sale date, and historical availability may be earlier but unproven. Age windows do not establish physical stability. Exact dates and keyed pseudonyms remain potentially identifying; keep local. Current municipality may be missing. No models fitted.",
            "inputs": {
                "market": file_hash(market / "summary.json"),
                "prices": file_hash(prices / "summary.json"),
                "projection": file_hash(projection / "manifest.json"),
                "inventory": file_hash(inventory / "manifest.json"),
                "listings": file_hash(listings / "manifest.json"),
                "pseudonym_key": file_hash(key_path),
            },
        }
        write_json(output / "geographic-temporal.json", coverage)
        write_json(output / "sample-funnel.json", funnel)
        write_json(output / "assessment-age-coverage.json", ages)
        write_json(
            output / "data-quality.json",
            {
                "reasons": quality,
                "additional": details,
                "repeats": repeat,
                "iqr_flags": outliers,
                "ready_statistics": statistics,
            },
        )
        (output / "data-dictionary.md").write_text(
            """# Countywide dataset dictionary\n\nAll files are pseudonymous, not anonymous. Assessment dates and prices may be linkable; keep local.\n\n- `transaction_key`, `parcel_key`: stable keyed pseudonyms, with repeat parcel sales preserved.\n- `sale_year`, `sale_quarter`: market sale period; all prices are recorded market consideration, never auction price.\n- `nominal`, `hpi_price`, `cpi_price`, `sensitivity_price`: nominal and separate FHFA/Northeast/Middle Atlantic adjusted dollars; null means unavailable. Adjusted values use retrospective 2026Q3 reference vintages.\n- `finished_living_area`, `class_code`, `municipality`, `bedrooms`, `full_baths`, `half_baths`, `year_built`, `assessment_year`: most recent prior assessment characteristics, nullable.\n- `assessment_date`, `assessment_age_days`, `assessment_sources`: observation date, days to sale or valuation date, and source hashes. Observation is not proof of publication.\n- `available_by`: earliest demonstrable local retrieval date for this assessment observation.\n- `feature_vintage_available_by_sale`: retrieval was strictly before sale day; false does not prove historical unavailability.\n- `quality_reason`: documented reason or ready; `later_residential_proxy` is never used for readiness.\n- `sheriff_linked`: approved sheriff evidence of any document type; all such parcels are reserved from model train/test. `event_partition` records chronological assignment.\n- `price_iqr_outlier`, `area_iqr_outlier`, `price_per_sqft_iqr_outlier`: 1.5-IQR flags on ready events; flags do not remove records.\n- Targets also report `conflicting` and `valuation_ready` as of the requested valuation date, using only observations demonstrably retrieved by then.\n""",
            encoding="utf-8",
        )
        (output / "training-testing-method.md").write_text(
            f"""# Proposed training and testing method\n\nReserve every parcel with any approved sheriff association for external validation. For remaining ready observations, assign a parcel to test if any eligible ready sale is on/after {split_date.isoformat()}; keep its earlier sales out of training. Remaining parcels are training. Test uses only post-cutoff events. This yields disjoint parcels and chronology. Preserve repeat sales within each partition; account for their dependence when models are eventually evaluated.\n\n`retrospective-train-test.csv` contains the broader prior-observation sample but does not prove assessment-vintage availability on the historical sale date. `as-of-vintage-train-test.csv` requires the source to have been retrieved strictly before the sale day and contains nominal prices only. `as-of-vintage-sheriff-validation.csv` applies that same vintage rule to the external cohort. These conservative files may be empty when old archive release dates are unknown. Reconstruct official contemporaneous releases before claiming an out-of-time forecast.\n\nRetrospective 2026 FHFA/CPI values must not be used as historical inputs or targets in a simulated past backtest. Use nominal target prices or independently documented contemporaneous index vintages. Housing indices measure regional movement; they do not prove individual appreciation. No model has been fitted.\n""",
            encoding="utf-8",
        )
        (output / "screenshot-checklist.md").write_text(
            """# D610 screenshot checklist\n\n1. Capture the frozen v2 source hashes and eligibility funnel, without credentials or identifying rows.\n2. Capture assessment member manifest, observation/availability distinction and age coverage.\n3. Capture quality reasons and geography/year coverage; explain outlier flags are retained.\n4. Capture documented listing target and external sheriff validation counts.\n5. Capture parcel-disjoint split, as-of-vintage availability and the deferred modeling warning.\n6. Capture the command, report manifest and successful checks. Avoid showing direct identifiers, exact addresses or personal data.\n""",
            encoding="utf-8",
        )
        result["outputs"] = {
            p.name: file_hash(p)
            for p in sorted(output.iterdir())
            if p.is_file() and p.name != "summary.json"
        }
        write_json(output / "summary.json", result)
    return output / "summary.json"
