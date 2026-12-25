"""Persist explainable county parcel decisions and report property-grain coverage."""

import csv
import json
from collections import Counter, defaultdict
from contextlib import nullcontext
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter

from sqlalchemy import func, select, text
from sqlalchemy.engine import Connection
from sqlalchemy.orm import Session

from sheriff_pipeline.assessments.commands import Options
from sheriff_pipeline.assessments.decisions import ParcelDecision, apply_decision
from sheriff_pipeline.assessments.identifiers import (
    ParcelForm,
    extended_collisions,
    extended_identifier,
    parcel_key,
    suffix_stem,
)
from sheriff_pipeline.assessments.investigation import (
    ReviewGroup,
    extended_disposition,
    number_state,
)
from sheriff_pipeline.assessments.location import (
    address,
    compatible_use,
    municipality,
    zip5,
)
from sheriff_pipeline.assessments.models import (
    AssessmentSource,
    DecisionType,
    MatchMethod,
    MatchStatus,
    ParcelMatchHistory,
    SalePropertyParcel,
)
from sheriff_pipeline.postgres import application_relation, exclusive_run

RULE = "county-parcel-v1.3"
SCOPES = ("historical", "published", "upcoming")
APPROVED = {MatchStatus.MATCHED, MatchStatus.MANUALLY_VERIFIED}


@dataclass(frozen=True)
class SheriffProperty:
    """One original sheriff property and its reporting scopes."""

    id: int
    document: int
    address: str | None
    municipality: str | None
    zip_code: str | None
    parcels: list[str]
    published: bool
    upcoming: bool
    sale: int = 0
    page: int = 0
    digest: str = ""
    url: str = ""
    case: str = ""
    document_date: str = ""
    sale_number: str = ""


@dataclass(frozen=True)
class Neighbor:
    """Parcel-specific evidence from the same county situs and ZIP."""

    parid: str
    unit: str | None
    class_code: str | None
    use_description: str | None


@dataclass(frozen=True)
class Candidate:
    """County identity and corroborating fields from one current observation."""

    id: int
    parid: str
    alternate: str | None
    address: str
    municipality: str | None
    zip_code: str | None
    unit: str | None
    use_description: str | None
    class_code: str | None = None
    use_code: str | None = None
    shared: tuple[str, ...] = ()
    neighbors: tuple[Neighbor, ...] = ()


def _sheriff(
    c: Connection,
    *,
    documents: set[int] | None = None,
    identifiers: set[str] | None = None,
) -> list[SheriffProperty]:
    p, r, d = (
        application_relation(c, k)
        for k in ("sale_properties", "sale_records", "source_documents")
    )
    where = ""
    params: dict[str, list[int] | list[str]] = {}
    if documents is not None:
        where = "WHERE d.id = ANY(:documents)"
        params["documents"] = sorted(documents)
    elif identifiers is not None:
        where = """WHERE EXISTS(SELECT FROM jsonb_array_elements_text(p.parcel_ids) AS i(raw)
                       WHERE upper(trim(i.raw))=ANY(:identifiers))"""
        params["identifiers"] = sorted(identifiers)
    return [
        SheriffProperty(*row)
        for row in c.execute(
            text(f"""SELECT p.id,d.id,p.property_address,p.municipality,p.zip_code,p.parcel_ids,d.is_current,
      coalesce(d.is_current AND d.document_type='LISTINGS' AND r.sale_status='ACTIVE'
      AND r.sale_date >= (CURRENT_TIMESTAMP AT TIME ZONE 'America/New_York')::date,false), r.id,r.source_page_number,d.content_hash,d.source_url,r.case_number,coalesce(d.sale_date::text,''),r.sale_number
      FROM {p} p JOIN {r} r ON r.id=p.sale_record_id JOIN {d} d ON d.id=r.source_document_id {where} ORDER BY p.id"""),
            params,
        )
    ]


def _candidates(
    c: Connection, properties: list[SheriffProperty]
) -> dict[str, list[Candidate]]:
    raw = {s for p in properties for s in p.parcels if s.strip()}
    keys = {parcel_key(s).key or suffix_stem(s) for s in raw} - {None}
    aliases = raw | {
        parsed.parid for value in raw if (parsed := extended_identifier(value))
    }
    view = application_relation(c, "current_property_assessments")
    rows = c.execute(
        text(f"""SELECT property_id,county_parid,alternate_parcel_id,
        concat_ws(' ',house_number,house_fraction,street_name),municipality,zip_code,unit,use_description,class_code,use_code
        FROM {view} WHERE left(county_parid,10)=ANY(:stems) OR alternate_parcel_id=ANY(:raw)
        ORDER BY county_parid"""),
        {"stems": sorted({k[:10] for k in keys if k}), "raw": sorted(aliases)},
    )
    result: dict[str, list[Candidate]] = defaultdict(list)
    hits = [Candidate(*row) for row in rows]
    locations: dict[tuple[tuple[str, str], str], list[Neighbor]] = {
        (address(hit.address).key, zip5(hit.zip_code)): [] for hit in hits
    }
    if locations:
        statement = text(f"""SELECT county_parid, concat_ws(' ',house_number,house_fraction,street_name),zip_code,unit,class_code,use_description
            FROM {view}
            WHERE CASE WHEN trim(zip_code) ~ '^[0-9]{{5}}(-[0-9]{{4}})?$'
                  THEN left(trim(zip_code),5) ELSE '' END = ANY(:postal)""").execution_options(
            yield_per=4000
        )
        for parid, situs, postal, unit, class_code, use in c.execute(
            statement, {"postal": sorted({postal for _, postal in locations})}
        ):
            location = (address(situs).key, zip5(postal))
            if location in locations:
                locations[location].append(Neighbor(parid, unit, class_code, use))
    for hit in hits:
        neighbors = locations[address(hit.address).key, zip5(hit.zip_code)]
        peers = (
            tuple(sorted(neighbors, key=lambda peer: peer.parid))
            if len(neighbors) > 1
            else ()
        )
        item = replace(hit, shared=tuple(peer.parid for peer in peers), neighbors=peers)
        for key in {item.parid, item.parid[:10], item.alternate} - {None, ""}:
            if key:
                result[key].append(item)
    return result


def classify(
    prop: SheriffProperty,
    raw: str,
    source: int,
    candidates: dict[str, list[Candidate]],
    *,
    recurring_conflict: bool = False,
    collision_forms: tuple[str, ...] = (),
) -> ParcelDecision:
    """Require a unique eligible identifier and compatible location evidence."""
    form, key = parcel_key(raw)
    extended = extended_identifier(raw) if form == ParcelForm.OTHER else None
    if extended:
        key = extended.parid
    variants = {
        x.id: x
        for x in candidates.get(key or "", [])
        if x.parid == key or (form == ParcelForm.SHORT and x.parid[:10] == key)
    }
    alias_keys = {raw, extended.parid} if extended else {raw}
    aliases = {
        x.id: x
        for alias in alias_keys
        for x in candidates.get(alias, [])
        if x.alternate == alias
    }
    combined = {**aliases, **variants}
    conflicts: list[str] = []
    target: int | None = None
    method: MatchMethod | None = None
    status = MatchStatus.UNMATCHED
    reason = "No eligible county identifier"
    detail_codes: list[str] = []
    sheriff = address(prop.address)
    if len(combined) > 1:
        status = MatchStatus.AMBIGUOUS
        reason = "Multiple county identifiers or competing alternate identifier"
    elif combined:
        item = next(iter(combined.values()))
        if item.id in variants:
            method = MatchMethod.EXACT if item.parid == raw else MatchMethod.NORMALIZED
            if form == ParcelForm.SHORT and not item.parid.endswith("000000"):
                conflicts.append("nonzero suffix")
        else:
            method = MatchMethod.ALTERNATE_ID
        if form == ParcelForm.SHORT and item.id not in variants:
            conflicts.append("alternate without unique sheriff stem")
        county = address(item.address)
        if not zip5(prop.zip_code) or zip5(prop.zip_code) != zip5(item.zip_code):
            conflicts.append("ZIP")
            detail_codes.append(
                "SHERIFF_ZIP_INVALID"
                if not zip5(prop.zip_code)
                else "COUNTY_ZIP_MISSING_OR_INVALID"
                if not zip5(item.zip_code)
                else "ZIP_DISAGREEMENT"
            )
        left, kind, printed_ward = municipality(prop.municipality)
        right, county_kind, county_ward = municipality(item.municipality)
        if any(w != county_ward for w in (*sheriff.wards, printed_ward) if w):
            conflicts.append("ward")
            detail_codes.append(
                "WARD_DISAGREEMENT" if county_ward else "COUNTY_WARD_UNCORROBORATED"
            )
        if not left or left != right or (kind and county_kind and kind != county_kind):
            conflicts.append("municipality")
        if (
            not sheriff.number
            or not sheriff.street
            or sheriff.key != county.key
            or sheriff.unknown_annotation
        ):
            conflicts.append("address")
            if not sheriff.number or not county.number:
                detail_codes.append("POSITIVE_HOUSE_NUMBER_REQUIRED")
            elif sheriff.number != county.number:
                detail_codes.append("HOUSE_NUMBER_OR_RANGE_DIFFERS")
            if sheriff.street != county.street:
                detail_codes.append("STREET_DIFFERS")
            if sheriff.unknown_annotation:
                detail_codes.append("UNKNOWN_ANNOTATION")
        if any(
            not compatible_use(label, item.class_code, item.use_description)
            for label in sheriff.uses
        ):
            conflicts.append("land use")
        if collision_forms:
            conflicts.append("padding collision")
        if item.shared:
            conflicts.append("shared county situs")
        if recurring_conflict:
            conflicts.append("recurring identifier conflict")
        if extended:
            conflicts.append("extended ID requires independent verification")
            if item.id not in variants:
                conflicts.append("full PARID absent")
            if (
                item.unit
                or "CONDO" in (item.use_description or "").upper()
                or "CONDO" in (prop.address or "").upper()
            ):
                conflicts.append("unit identity unverified")
        elif form in {ParcelForm.OTHER, ParcelForm.MISSING}:
            conflicts.append("unsupported identifier")
        if item.unit:
            conflicts.append("unit")
        if form == ParcelForm.SHORT and (
            item.unit or "CONDO" in (item.use_description or "").upper()
        ):
            conflicts.append("unit ambiguity")
        if conflicts:
            status = MatchStatus.REVIEW_REQUIRED
            reason = "Conflicting evidence: " + ", ".join(conflicts)
        else:
            target = item.id
            status = MatchStatus.MATCHED
            reason = (
                "Unique "
                + method.value.lower()
                + " identifier with no conflicting location evidence"
            )
    elif form in {ParcelForm.OTHER, ParcelForm.MISSING}:
        status = MatchStatus.REVIEW_REQUIRED
        reason = (
            "Extended PARID absent from county membership"
            if extended
            else "Unsupported sheriff parcel format"
        )
    evidence: dict[str, object] = {
        "form": form.value,
        "extended_id": asdict(extended) if extended else None,
        "exact_extended_member": bool(extended and variants),
        "extended_disposition": extended_disposition(
            bool(variants), len(combined) > 1, collision_forms, conflicts
        )
        if extended
        else None,
        "sheriff_number_state": number_state(prop.address),
        "colliding_spellings": list(collision_forms),
        "vacancy_annotation": any("VACANT" in label for label in sheriff.uses),
        "review_groups": [
            label.value
            for label, applies in (
                (ReviewGroup.EXTENDED, extended is not None),
                (ReviewGroup.COLLISION, bool(collision_forms)),
                (ReviewGroup.SHARED, any(x.shared for x in combined.values())),
                (ReviewGroup.SHARED_ONLY, conflicts == ["shared county situs"]),
                (
                    ReviewGroup.VACANT_ADDRESS,
                    "address" in conflicts
                    and any("VACANT" in label for label in sheriff.uses),
                ),
                (ReviewGroup.VACANCY, any("VACANT" in label for label in sheriff.uses)),
                (ReviewGroup.RECURRING, recurring_conflict),
                (ReviewGroup.ADDRESS, "address" in conflicts),
            )
            if applies
        ],
        "raw_identifier": raw,
        "location_reason_codes": detail_codes,
        "recurring_conflict": recurring_conflict,
        "suffix_segments": raw.split("-")[3:],
        "diagnostic_stem_parids": [
            x.parid for x in candidates.get(suffix_stem(raw) or "", [])
        ],
        "zip5": zip5(prop.zip_code),
        "reason_codes": [x.upper().replace(" ", "_") for x in conflicts]
        or [status.value],
        "address_comparison": asdict(sheriff),
        "legal_municipality": list(municipality(prop.municipality)),
        "normalized": key,
        "conflicts": conflicts,
        "sheriff": {
            "address": prop.address,
            "municipality": prop.municipality,
            "zip": prop.zip_code,
        },
        "candidates": [
            {
                "id": x.id,
                "parid": x.parid,
                "address": x.address,
                "municipality": x.municipality,
                "zip": x.zip_code,
                "zip5": zip5(x.zip_code),
                "unit": x.unit,
                "address_comparison": asdict(address(x.address)),
                "legal_municipality": list(municipality(x.municipality)),
                "shared_parids": list(x.shared),
                "co_located_parcels": [asdict(peer) for peer in x.neighbors],
                "alternate_id": x.alternate,
                "county_number_state": number_state(x.address),
                "vacant_use": "VACANT" in (x.use_description or "").upper(),
                "same_normalized_street": bool(
                    sheriff.street and sheriff.street == address(x.address).street
                ),
                "same_positive_number": bool(
                    sheriff.number and sheriff.number == address(x.address).number
                ),
                "shared_basis": (
                    "positive numbered situs and ZIP"
                    if address(x.address).number and zip5(x.zip_code)
                    else "incomplete situs or ZIP"
                )
                if x.shared
                else None,
                "class": x.class_code,
                "use_code": x.use_code,
                "use_description": x.use_description,
            }
            for x in sorted(combined.values(), key=lambda c: c.parid)
        ],
    }
    return ParcelDecision(
        status,
        method,
        target,
        source,
        RULE,
        reason,
        "sheriff-pipeline",
        DecisionType.AMBIGUITY
        if status == MatchStatus.AMBIGUOUS
        else DecisionType.AUTOMATED,
        json.loads(json.dumps(evidence)),
        status != MatchStatus.MATCHED,
    )


def conflicting_identifiers(properties: list[SheriffProperty]) -> set[str]:
    """Find contradictory situs components across independent sheriff snapshots."""
    seen: dict[str, dict[str, dict[str, set[int]]]] = {}
    for prop in properties:
        situs = address(prop.address)
        name, _, ward = municipality(prop.municipality)
        fields = {
            "address": " ".join(situs.key) if situs.number else "",
            "municipality": name,
            "annotated_use": "|".join(sorted(set(situs.uses))),
            "ZIP": zip5(prop.zip_code),
            "ward": ward or next(iter(situs.wards), ""),
        }
        for raw in prop.parcels:
            values = seen.setdefault(raw.strip().upper(), {})
            for field, value in fields.items():
                if value:
                    values.setdefault(field, {}).setdefault(value, set()).add(
                        prop.document
                    )
    return {
        raw
        for raw, values in seen.items()
        if any(
            len(groups) > 1 and len(set.union(*groups.values())) > 1
            for groups in values.values()
        )
    }


def comparison_row(
    prop: SheriffProperty,
    ordinal: int,
    raw: str,
    prior: SalePropertyParcel | None,
    decision: ParcelDecision,
    source: AssessmentSource,
) -> dict[str, object]:
    """Compare a single original occurrence and disclose protections on human decisions."""
    before = prior.match_status if prior else MatchStatus.PENDING
    manual = before in {MatchStatus.MANUALLY_VERIFIED, MatchStatus.REJECTED} or bool(
        prior and prior.evidence.get("manual_hold")
    )
    was = bool(
        prior
        and before in APPROVED
        and not prior.requires_review
        and prior.assessment_source_document_id == source.id
    )
    after = decision.status == MatchStatus.MATCHED
    proposed = (
        (
            before == MatchStatus.MANUALLY_VERIFIED
            and prior is not None
            and (
                prior.evidence.get("reviewed_source_hash") == source.content_hash
                or prior.property_id == decision.property_id
            )
        )
        if manual
        else after
    )
    candidates = decision.evidence["candidates"]
    return {
        "property": prop.id,
        "sale": prop.sale,
        "snapshot": prop.document,
        "sheriff_hash": prop.digest,
        "pdf": prop.url,
        "page": prop.page,
        "review_groups": decision.evidence.get("review_groups", []),
        "extended_disposition": decision.evidence.get("extended_disposition"),
        "case": prop.case,
        "source_date": prop.document_date,
        "sale_number": prop.sale_number,
        "ordinal": ordinal,
        "occurrence": prior.id if prior else None,
        "raw": raw,
        "published": prop.published,
        "upcoming": prop.upcoming,
        "before": before.value,
        "evaluator": decision.status.value,
        "after": before.value if manual else decision.status.value,
        "prior_property": prior.property_id if prior else None,
        "candidate_agreement": isinstance(candidates, list) and len(candidates) == 1,
        "evaluator_property": decision.property_id,
        "proposed_property": (
            prior.property_id if manual and prior else decision.property_id
        )
        if proposed
        else None,
        "county_observation_date": str(source.assessment_as_of_date),
        "prior_decision_timestamp": prior.updated_at.isoformat() if prior else None,
        "persisted_approval": was,
        "proposed_approval": proposed,
        "manual_protection": manual,
        "independently_reviewed": before == MatchStatus.MANUALLY_VERIFIED,
        "independently_confirmed_proposal": bool(
            was
            and before == MatchStatus.MANUALLY_VERIFIED
            and prior
            and prior.property_id == decision.property_id
        ),
        "reason": decision.reason,
        "change": "gain"
        if proposed and not was
        else "regression"
        if was and not proposed
        else "changed"
        if not manual and before != decision.status
        else "unchanged",
        "county_hash": source.content_hash,
        "membership_source": source.id,
        "decision_source": prior.assessment_source_document_id if prior else None,
        "prior_rule": prior.matching_rule_version if prior else None,
        "evidence": decision.evidence,
    }


def audit_transitions(c: Connection, upcoming: list[int]) -> list[dict[str, object]]:
    """Aggregate immutable recorded transitions, preserving actors and decision types."""
    history = application_relation(c, "parcel_match_history")
    query = text(f"""SELECT matching_rule_version AS rule, decision_type,performed_by,
        previous_match_status AS previous,new_match_status AS current,
        count(*) AS events,count(*) FILTER (WHERE sale_property_parcel_id=ANY(:ids)) AS upcoming_events,
        min(created_at)::text AS first_event,max(created_at)::text AS last_event
        FROM {history} GROUP BY 1,2,3,4,5 ORDER BY 1,2,3,4 NULLS FIRST,5""")
    return [dict(row) for row in c.execute(query, {"ids": upcoming}).mappings()]


def write_comparison(
    c: Connection,
    directory: Path,
    rows: list[dict[str, object]],
    props: list[SheriffProperty],
) -> dict[str, object]:
    """Export reproducible occurrence evidence and scoped grain-specific denominators."""
    comparison_date = str(
        c.scalar(
            text("SELECT (CURRENT_TIMESTAMP AT TIME ZONE 'America/New_York')::date")
        )
    )
    for row in rows:
        row["comparison_date"] = comparison_date
    directory.mkdir(parents=True, exist_ok=True)
    pending = directory / "occurrences.json.tmp"
    pending.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf8")
    pending.replace(directory / "occurrences.json")
    if rows:
        with (directory / "occurrences.csv").open(
            "w", newline="", encoding="utf8"
        ) as output:
            writer = csv.DictWriter(output, fieldnames=list(rows[0]))
            writer.writeheader()
            for row in rows:
                writer.writerow(
                    {**row, "evidence": json.dumps(row["evidence"], ensure_ascii=False)}
                )
    summary: dict[str, object] = {}
    for scope in SCOPES:
        scoped = [r for r in rows if scope == "historical" or r[scope]]
        properties = [
            p
            for p in props
            if scope == "historical"
            or (p.upcoming if scope == "upcoming" else p.published)
        ]
        gains = sum(
            bool(r["proposed_approval"]) and not r["persisted_approval"] for r in scoped
        )
        removals = sum(
            bool(r["persisted_approval"]) and not r["proposed_approval"] for r in scoped
        )
        summary[scope] = {
            "added_approvals": gains,
            "removed_approvals": removals,
            "net_approvals": gains - removals,
            "open_sales": len(
                {r["sale"] for r in scoped if not r["proposed_approval"]}
            ),
            "open_occurrences": sum(not r["proposed_approval"] for r in scoped),
            "extended_dispositions": Counter(
                str(r["extended_disposition"])
                for r in scoped
                if r["extended_disposition"]
            ),
            "open_review_groups": Counter(
                group
                for r in scoped
                if not r["proposed_approval"] and isinstance(r["review_groups"], list)
                for group in r["review_groups"]
            ),
            "occurrences": len(scoped),
            "property_rows": len(properties),
            "sales": len({p.sale for p in properties}),
            "raw_ids": len({r["raw"] for r in scoped}),
            "properties_without_ids": sum(
                not any(r.strip() for r in p.parcels) for p in properties
            ),
            "multi_id_properties": sum(
                sum(bool(r.strip()) for r in p.parcels) > 1 for p in properties
            ),
            "persisted_distinct_parcels": len(
                {r["prior_property"] for r in scoped if r["persisted_approval"]}
            ),
            "proposed_distinct_parcels": len(
                {r["proposed_property"] for r in scoped if r["proposed_approval"]}
            ),
            "changes": Counter(str(r["change"]) for r in scoped),
            "before": Counter(str(r["before"]) for r in scoped),
            "after": Counter(str(r["after"]) for r in scoped),
            "reasons_by_change": {
                change: dict(
                    Counter(str(r["reason"]) for r in scoped if r["change"] == change)
                )
                for change in ("gain", "regression", "changed", "unchanged")
            },
            **{
                field: sum(bool(r[field]) for r in scoped)
                for field in (
                    "candidate_agreement",
                    "persisted_approval",
                    "proposed_approval",
                    "independently_reviewed",
                    "independently_confirmed_proposal",
                )
            },
        }
    return {
        "comparison": summary,
        "recorded_transitions": audit_transitions(
            c,
            [
                int(str(r["occurrence"]))
                for r in rows
                if r["upcoming"] and r["occurrence"] is not None
            ],
        ),
        "persisted_upcoming_coverage": coverage(c),
        "comparison_date": comparison_date,
        "proposed_upcoming_coverage": proposed_coverage(c, rows),
        "snapshots": {p.document: p.digest for p in props},
    }


def match(
    c: Connection,
    *,
    dry_run: bool,
    unmatched_only: bool,
    reevaluate: bool,
    directory: Path | None = None,
    document_ids: set[int] | None = None,
) -> dict[str, object]:
    """Evaluate historical occurrences against one publication inside a serialized transaction."""
    start = perf_counter()
    with nullcontext() if dry_run else exclusive_run(c), Session(c) as s, s.begin():
        if dry_run:
            s.execute(
                text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            )
        else:
            s.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ"))
        source_stmt = select(AssessmentSource).where(AssessmentSource.is_current)
        source = s.scalars(
            source_stmt
            if dry_run or document_ids is not None
            else source_stmt.with_for_update()
        ).one_or_none()
        if source is None:
            raise ValueError("Publish a complete county assessment before matching.")
        props = _sheriff(c, documents=document_ids)
        raw_ids = {raw for prop in props for raw in prop.parcels}
        if document_ids is None:
            repeated = conflicting_identifiers(props)
        else:
            # Only peers sharing a printed identifier supply recurring situs evidence.
            repeated = conflicting_identifiers(
                _sheriff(c, identifiers={raw.strip().upper() for raw in raw_ids})
            )
            parcels = application_relation(c, "sale_properties")
            # Competing extended spellings can come from a different snapshot.
            raw_ids = set(
                c.scalars(
                    text(
                        f"SELECT DISTINCT jsonb_array_elements_text(parcel_ids) FROM {parcels}"
                    )
                )
            )
        collisions = extended_collisions(raw_ids)

        def collision(raw: str) -> tuple[str, ...]:
            extended = extended_identifier(raw)
            return collisions.get(
                extended.parid if extended else parcel_key(raw).key or "", ()
            )

        comparison: list[dict[str, object]] = []
        query = select(SalePropertyParcel).where(
            SalePropertyParcel.sale_property_id.is_not(None)
        )
        if document_ids is not None:
            query = query.where(
                SalePropertyParcel.sale_property_id.in_([p.id for p in props])
            )
        existing = {
            (p.sale_property_id, p.source_ordinal): p
            for p in s.scalars(query if dry_run else query.with_for_update())
        }

        def needs_evaluation(occ: SalePropertyParcel | None) -> bool:
            if occ is None:
                return True
            if unmatched_only:
                return (
                    occ.match_status not in APPROVED
                    and occ.match_status != MatchStatus.REJECTED
                )
            if reevaluate:
                return True
            if occ.match_status in (
                MatchStatus.MANUALLY_VERIFIED,
                MatchStatus.REJECTED,
            ):
                previous = occ.evidence.get("automated_review")
                if isinstance(previous, dict) and previous.get("rule") != RULE:
                    return True
                return occ.assessment_source_document_id != source_id and not (
                    isinstance(previous, dict)
                    and previous.get("source") == source_id
                    and previous.get("rule") == RULE
                )
            return (
                occ.assessment_source_document_id != source_id
                or occ.matching_rule_version != RULE
                or (occ.evidence.get("colliding_spellings") or [])
                != list(collision(occ.raw_parcel_id))
                or bool(occ.evidence.get("recurring_conflict"))
                != (occ.raw_parcel_id.strip().upper() in repeated)
            )

        source_id = source.id
        selected = [
            p
            for p in props
            if any(
                needs_evaluation(existing.get((p.id, i)))
                for i, r in enumerate(p.parcels)
                if r.strip()
            )
        ]
        candidates = _candidates(c, selected) if selected else {}
        metrics = {scope: Counter[str]() for scope in SCOPES}
        for prop in props:
            row = Counter[str](properties_examined=1)
            raw_count = approved = 0
            for ordinal, raw in enumerate(prop.parcels):
                if not raw.strip():
                    continue
                raw_count += 1
                occ = existing.get((prop.id, ordinal))
                if occ is not None and occ.raw_parcel_id != raw:
                    raise ValueError(
                        f"Sheriff identifier changed at property {prop.id}, ordinal {ordinal}. Reprocess the document before matching."
                    )
                evaluate = needs_evaluation(occ)
                if occ is not None and not evaluate:
                    decision = ParcelDecision(
                        occ.match_status,
                        occ.match_method,
                        occ.property_id,
                        occ.assessment_source_document_id,
                        occ.matching_rule_version or "",
                        occ.match_reason or "",
                        occ.performed_by,
                        occ.decision_type,
                        occ.evidence,
                        occ.requires_review,
                    )
                else:
                    decision = classify(
                        prop,
                        raw,
                        source.id,
                        candidates,
                        recurring_conflict=raw.strip().upper() in repeated,
                        collision_forms=collision(raw),
                    )
                if directory is not None:
                    comparison.append(
                        comparison_row(prop, ordinal, raw, occ, decision, source)
                    )
                if occ is None:
                    row["new_occurrences"] += 1
                    row["new_audit_events"] += 1
                    occ = SalePropertyParcel(
                        sale_property_id=prop.id,
                        original_sale_property_id=prop.id,
                        sheriff_source_document_id=prop.document,
                        source_ordinal=ordinal,
                        raw_parcel_id=raw,
                    )
                    if not dry_run:
                        s.add(occ)
                    # Insert the initial occurrence and its decision as one audit event.
                    is_new = True
                else:
                    is_new = False
                manual = occ.match_status in {
                    MatchStatus.MANUALLY_VERIFIED,
                    MatchStatus.REJECTED,
                }
                if occ.evidence and occ.evidence.get("manual_hold"):
                    flagged, ok, status, method = (
                        True,
                        False,
                        occ.match_status,
                        occ.match_method,
                    )
                elif manual:
                    row["manual_preserved"] += 1
                    conflict = (
                        decision.property_id != occ.property_id
                        or decision.status == MatchStatus.AMBIGUOUS
                        or bool(decision.evidence.get("conflicts"))
                    )
                    recently_reviewed = (
                        occ.evidence.get("reviewed_source_hash") == source.content_hash
                        and occ.matching_rule_version == "manual-review-v1"
                    )
                    if recently_reviewed:
                        conflict = False
                    if evaluate and not unmatched_only and not recently_reviewed:
                        check = {
                            "source": source.id,
                            "rule": RULE,
                            "conflict": conflict,
                            "evaluation": decision.evidence,
                        }
                        if occ.evidence.get("automated_review") != check:
                            if not dry_run:
                                occ.evidence = {
                                    **occ.evidence,
                                    "automated_review": check,
                                }
                                occ.requires_review = conflict
                                if not conflict:
                                    occ.assessment_source_document_id = source.id
                                occ.decision_type = DecisionType.REEVALUATION
                                occ.performed_by = "sheriff-pipeline"
                            row["new_audit_events"] += 1
                        flagged = conflict
                    else:
                        flagged = occ.requires_review
                    ok = (
                        occ.match_status == MatchStatus.MANUALLY_VERIFIED
                        and not flagged
                        and (
                            occ.assessment_source_document_id == source.id
                            or (evaluate and not unmatched_only)
                        )
                    )
                    status = occ.match_status
                    method = occ.match_method
                elif not is_new and unmatched_only and occ.match_status in APPROVED:
                    ok = (
                        occ.assessment_source_document_id == source.id
                        and not occ.requires_review
                    )
                    status = occ.match_status
                    method = occ.match_method
                    flagged = not ok
                else:
                    changed = is_new or (
                        occ.match_status,
                        occ.match_method,
                        occ.property_id,
                        occ.assessment_source_document_id,
                        occ.matching_rule_version,
                        occ.evidence,
                    ) != (
                        decision.status,
                        decision.method,
                        decision.property_id,
                        source.id,
                        RULE,
                        decision.evidence,
                    )
                    if changed:
                        if not dry_run:
                            occ.normalized_parcel_id = parcel_key(raw).key
                            apply_decision(occ, decision)
                        row["new_audit_events"] += int(not is_new)
                    ok = decision.status == MatchStatus.MATCHED
                    status = decision.status
                    method = decision.method
                    flagged = decision.requires_review
                approved += int(ok)
                row["approved_occurrences"] += int(ok)
                if decision.evidence.get("extended_id"):
                    row["extended_lookup_occurrences"] += 1
                    row["extended_exact_members"] += bool(
                        decision.evidence.get("exact_extended_member")
                    )
                row["padding_collisions"] += bool(
                    decision.evidence.get("colliding_spellings")
                )
                row["candidate_occurrences"] += bool(
                    decision.evidence.get("candidates")
                )
                row["requires_review"] += int(flagged)
                row["unsupported"] += int(parcel_key(raw).form == ParcelForm.OTHER)
                row[status.value.lower()] += 1
                if ok and method:
                    row[method.value.lower() + "_approved"] += 1
                conflicts = decision.evidence.get("conflicts")
                for conflict_field in ("address", "ZIP", "municipality"):
                    row[conflict_field.lower() + "_conflicts"] += int(
                        isinstance(conflicts, list) and conflict_field in conflicts
                    )
            row.update(
                occurrences=raw_count,
                fully_matched=int(raw_count > 0 and approved == raw_count),
                partially_matched=int(0 < approved < raw_count),
                without_identifiers=int(raw_count == 0),
            )
            for scope, in_scope in zip(
                SCOPES, (True, prop.published, prop.upcoming), strict=True
            ):
                if in_scope:
                    metrics[scope].update(row)
        s.flush()
        for counts in metrics.values():
            for metric in (
                "properties_examined",
                "occurrences",
                "new_occurrences",
                "exact_approved",
                "normalized_approved",
                "alternate_id_approved",
                "ambiguous",
                "unsupported",
                "unmatched",
                "requires_review",
                "address_conflicts",
                "zip_conflicts",
                "municipality_conflicts",
                "fully_matched",
                "partially_matched",
                "without_identifiers",
                "manual_preserved",
                "new_audit_events",
                "candidate_occurrences",
                "approved_occurrences",
            ):
                counts.setdefault(metric, 0)
        report: dict[str, object] = {
            "dry_run": dry_run,
            "rule_version": RULE,
            "source_hash": source.content_hash,
            "observation_date": source.assessment_as_of_date,
            "scopes": metrics,
            "duration_seconds": perf_counter() - start,
        }
        if directory is not None:
            report.update(write_comparison(c, directory, comparison, props))
    return report


def proposed_coverage(
    c: Connection, rows: list[dict[str, object]]
) -> dict[str, dict[str, int]]:
    """Count proposed upcoming properties with county attributes at their own PARID."""
    approved = [r for r in rows if r["upcoming"] and r["proposed_approval"]]
    view = application_relation(c, "current_property_assessments")
    statement = text(f"""WITH links AS (
        SELECT * FROM unnest(CAST(:properties AS bigint[]),CAST(:targets AS bigint[])) AS l(sheriff,county)
    ) SELECT CASE WHEN class_code='R' AND upper(coalesce(use_description,'')) NOT LIKE '%AUX%'
        AND upper(coalesce(use_description,'')) NOT LIKE '%VACANT%' THEN 'residential' ELSE 'other_uses' END,
        count(distinct sheriff),count(distinct sheriff) FILTER (WHERE bedrooms IS NOT NULL AND full_bathrooms IS NOT NULL
        AND half_bathrooms IS NOT NULL AND finished_living_area_sqft IS NOT NULL AND year_built IS NOT NULL)
        FROM links JOIN {view} ON property_id=county GROUP BY 1""")
    counts = {
        group: {"properties": 0, "complete_core": 0}
        for group in ("residential", "other_uses")
    }
    for group, total, complete in c.execute(
        statement,
        {
            "properties": [r["property"] for r in approved],
            "targets": [r["proposed_property"] for r in approved],
        },
    ):
        counts[group] = {"properties": total, "complete_core": complete}
    return counts


def coverage(c: Connection) -> dict[str, dict[str, int]]:
    """Count distinct sheriff properties, aggregating attributes at property grain."""
    view = application_relation(c, "upcoming_enriched_sale_properties")
    eligible = "upper(coalesce(current_use_description,'')) NOT LIKE '%AUX%' AND current_class_code='R' AND upper(coalesce(current_use_description,'')) NOT LIKE '%VACANT%'"
    fields = (
        "bedrooms",
        "full_bathrooms",
        "half_bathrooms",
        "finished_living_area_sqft",
        "year_built",
        "county_total_value",
        "last_sale_price",
        "building_condition",
    )
    results = {}
    for group, where in (
        ("all_upcoming", "true"),
        ("approved_residential", eligible),
        (
            "approved_other_uses",
            f"current_assessment_id IS NOT NULL AND ({eligible}) IS NOT TRUE",
        ),
    ):
        sql = f"""SELECT count(DISTINCT sale_property_id) AS properties,
        count(DISTINCT sale_property_id) FILTER (WHERE current_assessment_id IS NOT NULL) AS approved,
        count(DISTINCT sale_property_id) FILTER (WHERE current_assessment_id IS NULL) AS unresolved,
        count(DISTINCT sale_property_id) FILTER (WHERE current_last_sale_price IS NOT NULL AND current_last_sale_date IS NOT NULL) AS recent_transaction_information,
        count(DISTINCT sale_property_id) FILTER (WHERE {" AND ".join("current_" + k + " IS NOT NULL" for k in fields[:5])}) AS complete_core,
        {",".join("count(DISTINCT sale_property_id) FILTER (WHERE current_" + k + " IS NOT NULL) AS " + k for k in fields)}
        FROM {view} WHERE {where}"""
        results[group] = {
            str(k): int(v) for k, v in c.execute(text(sql)).mappings().one().items()
        }
    return results


def run_enrichment(
    c: Connection, options: Options, directory: Path
) -> dict[str, object]:
    """Run the persistent workflow or summarize its current evidence."""
    command = str(options.assessment_command)
    c.commit()
    if command == "compare-rules":
        return match(
            c, dry_run=True, unmatched_only=False, reevaluate=True, directory=directory
        )
    if command == "match":
        return match(
            c,
            dry_run=options.dry_run,
            unmatched_only=options.unmatched_only,
            reevaluate=options.reevaluate,
            directory=directory if options.dry_run and options.reevaluate else None,
        )
    with Session(c) as s:
        s.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
        source = s.scalars(
            select(AssessmentSource).where(AssessmentSource.is_current)
        ).one_or_none()
        report: dict[str, object] = {
            "source_hash": source.content_hash if source else None,
            "observation_date": source.assessment_as_of_date if source else None,
            "generated_at": datetime.now(UTC),
            "rule_version": RULE,
        }
        if command == "match-status":
            report["decisions"] = {
                status.value: n
                for status, n in s.execute(
                    select(SalePropertyParcel.match_status, func.count())
                    .where(SalePropertyParcel.sale_property_id.is_not(None))
                    .group_by(SalePropertyParcel.match_status)
                )
            }
            report["audit_events"] = s.scalar(
                select(func.count()).select_from(ParcelMatchHistory)
            )
        else:
            groups = coverage(c)
            report["coverage"] = groups
            rates = {
                scope: {
                    key: (
                        round(100 * value / counts["properties"], 2)
                        if counts["properties"]
                        else None
                    )
                    for key, value in counts.items()
                }
                for scope, counts in groups.items()
            }
            report["coverage_percent"] = rates
            directory.mkdir(parents=True, exist_ok=True)
            with (directory / "enrichment.csv").open(
                "w", newline="", encoding="utf8"
            ) as output:
                writer = csv.writer(output)
                writer.writerow(
                    [
                        "scope",
                        "measure",
                        "properties",
                        "coverage_percent",
                        "source_hash",
                        "observation_date",
                        "rule_version",
                        "generated_at",
                    ]
                )
                for scope, values in groups.items():
                    for key, value in values.items():
                        writer.writerow(
                            [
                                scope,
                                key,
                                value,
                                rates[scope][key],
                                report["source_hash"],
                                report["observation_date"],
                                RULE,
                                report["generated_at"],
                            ]
                        )
        return report
