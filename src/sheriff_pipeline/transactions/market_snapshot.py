"""Read-only projections at canonical-event grain from one repeatable-read snapshot."""

import csv
import json
from datetime import datetime
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.engine import Connection

from sheriff_pipeline.postgres import application_relation
from sheriff_pipeline.transactions.market_rules import MarketEvent, classify


def event_query(c: Connection) -> str:
    """Reconstruct independent ingestion flags before collapsing identity states."""
    events, rows, sources, parcels, properties = (
        application_relation(c, n)
        for n in (
            "current_property_transactions",
            "transaction_source_rows",
            "transaction_sources",
            "transaction_parcels",
            "properties",
        )
    )
    return f"""WITH refs AS MATERIALIZED (
      SELECT source_id,deed_book,deed_page,count(distinct event_signature) variants,
        count(distinct reported_consideration)>1 price_conflict,
        count(distinct sale_date)>1 OR count(distinct recording_date)>1 date_conflict
      FROM {rows} WHERE deed_book IS NOT NULL AND deed_page IS NOT NULL GROUP BY 1,2,3
    ), observations AS (
      SELECT r.transaction_id,r.source_id,count(*) observations,count(distinct r.event_signature) signatures,
        coalesce(bool_or(ref.variants>1),false) conflicting,
        bool_or(coalesce(length(trim(both '0' from r.deed_book))=0,true)
          OR coalesce(length(trim(both '0' from r.deed_page))=0,true)
          OR r.sale_date IS NULL OR r.recording_date IS NULL OR r.reported_consideration IS NULL OR r.instrument IS NULL) uncertain,
        bool_or(r.findings ? 'invalid SALEDATE' OR r.findings ? 'invalid RECORDDATE') malformed_dates,
        coalesce(bool_or(ref.price_conflict),false) OR count(distinct r.reported_consideration)>1 consideration_conflict,
        bool_or(r.reported_consideration IS NULL) missing_consideration,
        coalesce(bool_or(ref.date_conflict),false) date_conflict,
        min(r.reported_consideration) reported_amount,
        count(distinct (r.validation_code,r.validation_description,r.instrument,r.instrument_description))>1 pairs_conflict,
        jsonb_agg(distinct jsonb_build_object('code',r.validation_code,'description',r.validation_description,
          'instrument',r.instrument,'instrument_description',r.instrument_description)) pairs
      FROM {rows} r LEFT JOIN refs ref USING(source_id,deed_book,deed_page)
      GROUP BY r.transaction_id,r.source_id
    ), links AS (
      SELECT p.transaction_id,array_agg(distinct p.original_parid ORDER BY p.original_parid) parcel_ids,
        coalesce(array_agg(distinct p.property_id) filter(where pr.is_active AND p.status='CONFIRMED'),'{{}}'::bigint[]) property_ids,
        count(*) filter(where p.property_id IS NULL OR NOT coalesce(pr.is_active,false) OR p.status<>'CONFIRMED') unresolved_links
      FROM {parcels} p LEFT JOIN {properties} pr ON pr.id=p.property_id GROUP BY 1
    ) SELECT t.id,t.current_source_id source_id,s.content_hash source_hash,t.rule_version old_rule,
      coalesce(t.eligibility,'UNCLASSIFIED') before,t.resolution,t.deed_book book,t.deed_page page,
      t.sale_date sold,t.recording_date recorded,t.consideration amount,
      o.reported_amount,o.conflicting,o.uncertain,o.observations,o.signatures,o.malformed_dates,
      o.consideration_conflict,o.missing_consideration,o.date_conflict,o.pairs_conflict,o.pairs,
      coalesce(l.parcel_ids,'{{}}'::text[]) parcel_ids,coalesce(l.property_ids,'{{}}'::bigint[]) property_ids,
      coalesce(l.unresolved_links,1) unresolved_links
    FROM {events} t JOIN {sources} s ON s.id=t.current_source_id
    JOIN observations o ON o.transaction_id=t.id AND o.source_id=t.current_source_id
    LEFT JOIN links l ON l.transaction_id=t.id WHERE s.published_at IS NOT NULL ORDER BY t.id"""


def export_csv(c: Connection, query: str, path: Path) -> None:
    """Stream a whitelisted projection without names or connection details."""
    with (
        c.execute(text(query).execution_options(yield_per=4000)) as result,
        path.open("w", newline="", encoding="utf-8") as output,
    ):
        writer = csv.writer(output)
        writer.writerow(result.keys())
        writer.writerows(result)


def export_snapshot(c: Connection, folder: Path, at: datetime) -> int:
    """Export private event facts and feature memberships in the caller's snapshot."""
    count = 0
    with (
        c.execute(text(event_query(c)).execution_options(yield_per=4000)) as result,
        (folder / "events.jsonl").open("w", encoding="utf-8") as output,
    ):
        for row in result.mappings():
            event = MarketEvent.model_validate(dict(row))
            output.write(classify(event, at.date()).model_dump_json() + "\n")
            count += 1
    sources, links, observations, assessments, assessment_sources = (
        application_relation(c, n)
        for n in (
            "transaction_sources",
            "historical_enriched_sale_properties",
            "assessment_observations",
            "property_assessments",
            "assessment_source_documents",
        )
    )
    export_csv(
        c,
        f"SELECT id,content_hash,resource_id,published_at,coverage_start,coverage_end FROM {sources} WHERE published_at IS NOT NULL ORDER BY id",
        folder / "sources.csv",
    )
    export_csv(
        c,
        f"SELECT DISTINCT property_id FROM {links} WHERE document_type='LISTINGS' AND property_id IS NOT NULL",
        folder / "listed.csv",
    )
    export_csv(
        c,
        f"""SELECT o.property_id,s.id source_id,s.assessment_as_of_date observed,
      s.source_modified_at,s.downloaded_at,a.observed_until,a.class_code,a.finished_living_area_sqft area
      FROM {observations} o JOIN {assessment_sources} s ON s.id=o.assessment_source_document_id
      JOIN {assessments} a ON a.property_id=o.property_id AND a.observed_from<=s.assessment_as_of_date
       AND (a.observed_until IS NULL OR a.observed_until>s.assessment_as_of_date)
      WHERE s.processing_status='PROCESSED'""",
        folder / "features.csv",
    )
    return count


def write_json(path: Path, value: object) -> None:
    """Write portable local audit metadata."""
    path.write_text(json.dumps(value, indent=2, default=str) + "\n", encoding="utf-8")
