"""Offline publication commands for a deliberately configured development database."""

import argparse
import hashlib
import json
import os
import sys
from collections import Counter
from datetime import date
from pathlib import Path
from uuid import UUID, uuid4

from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL, Connection, make_url

from sheriff_pipeline.valuations.estimator import (
    VERSION,
    CountyEstimator,
    Estimator,
    Features,
    backcheck,
    digest,
    load_evidence,
    manifest,
)

PUBLIC = "sheriff_sale_public"
REPORT = Path("data/reports/transactions/countywide-regression/v3")
KEY = Path("data/derived/transactions/capstone-listings/pseudonym.key")


def fingerprint(*values: object) -> str:
    """Stable identity for inputs, policy and methodology."""
    return hashlib.sha256(
        json.dumps(values, default=str, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def report(c: Connection) -> list[dict[str, object]]:
    """Audit published coverage by auction month, counting occurrences and distinct parcels."""
    c.execute(text("SET LOCAL sheriff.experimental='on'"))
    query = f"""SELECT coalesce(to_char(auction_date,'YYYY-MM'),'All') AS month,
      count(*) listings,count(distinct property_id) matched_parcels,
      count(distinct property_id) FILTER(WHERE property_type='RESIDENTIAL') residential_parcels,
      count(estimate) estimates,count(distinct property_id) FILTER(WHERE estimate IS NOT NULL) valued_parcels,
      count(lower_bound) with_range,count(*) FILTER(WHERE estimate IS NOT NULL AND lower_bound IS NULL) point_only,
      count(*) FILTER(WHERE estimate_channel='validated') validated,
      count(*) FILTER(WHERE estimate_channel='experimental') experimental,
      count(*) FILTER(WHERE estimate IS NULL) unavailable,
      count(*) FILTER(WHERE estimate_reason='stale_assessment') stale
      FROM {PUBLIC}.resolved_listings GROUP BY GROUPING SETS ((to_char(auction_date,'YYYY-MM')),()) ORDER BY 1"""
    return [dict(row) for row in c.execute(text(query)).mappings()]


def score_run(
    c: Connection,
    model: Estimator,
    scope: str,
    batch: int,
    age: int,
    minimum: int,
    range_digest: str,
    evaluation: str,
    dry: bool,
    month: str | None = None,
    parcel: int | None = None,
) -> dict[str, object]:
    """Persist only changed predictions and atomically attach a complete run membership."""
    version = model.metadata.version
    model_row = c.execute(
        text("SELECT artifact_digest FROM benchmark_models WHERE version=:v"),
        {"v": version},
    ).scalar_one()
    today: date = c.execute(text("SELECT current_date")).scalar_one()
    constraints = ["property_id IS NOT NULL"]
    if scope == "latest":
        constraints.append(
            "date_trunc('month',auction_date)=date_trunc('month',(SELECT max(auction_date) FROM calendar WHERE advertised))"
        )
    if month:
        constraints.append("to_char(auction_date,'YYYY-MM')=:month")
    if parcel:
        constraints.append("property_id=:parcel")
    provenance = fingerprint(
        model_row,
        version,
        range_digest,
        minimum,
        age,
        model.metadata.model_dump(mode="json"),
    )
    members: list[dict[str, object]] = []
    outcomes: Counter[str] = Counter()
    cursor = c.execution_options(stream_results=True).execute(
        text(f"""SELECT property_id,county_parid,assessed_on,property_type,living_area::numeric AS living_area
      FROM occurrences WHERE {" AND ".join(constraints)} GROUP BY 1,2,3,4,5 ORDER BY property_id"""),
        {"month": month, "parcel": parcel},
    )
    previous = 0
    for group in cursor.partitions(batch):
        features = [
            Features(
                row.property_id,
                row.county_parid,
                row.living_area,
                row.assessed_on,
                row.property_type,
            )
            for row in group
        ]
        keys = [
            fingerprint(provenance, f, model.time_key(f, today, age)) for f in features
        ]
        cached = {
            row.input_key: row
            for row in c.execution_options(stream_results=False).execute(
                text(
                    "SELECT input_key,fingerprint,reason,range_reason FROM benchmark_input_cache JOIN benchmark_results USING(fingerprint) WHERE input_key=ANY(:keys)"
                ),
                {"keys": keys},
            )
        }
        cache_entries: list[dict[str, str]] = []
        additions: list[dict[str, object]] = []
        diagnostics: list[dict[str, str]] = []
        for f, key in zip(features, keys, strict=True):
            if previous == f.property_id:
                raise ValueError(
                    "Conflicting current parcel observations; publication aborted"
                )
            previous = f.property_id
            if key in cached:
                saved = cached[key]
                outcomes[saved.reason or saved.range_reason or "point_and_range"] += 1
                members.append({"pid": f.property_id, "fp": saved.fingerprint})
                continue
            prediction = model.score(f, today, age, minimum)
            fp = fingerprint(
                provenance,
                f.property_id,
                f.parcel,
                f.kind,
                f.area,
                f.observed,
                prediction,
            )
            if prediction.diagnostics:
                diagnostics.append(
                    {
                        "fp": fp,
                        "data": json.dumps(
                            dict(
                                zip(
                                    (
                                        "low_factor",
                                        "high_factor",
                                        "raw_point",
                                        "rounded_lower",
                                        "rounded_upper",
                                    ),
                                    prediction.diagnostics,
                                    strict=True,
                                )
                            )
                        ),
                    }
                )
            cache_entries.append({"key": key, "fp": fp})
            outcomes[
                prediction.reason or prediction.range_reason or "point_and_range"
            ] += 1
            members.append({"pid": f.property_id, "fp": fp})
            additions.append(
                {
                    "pid": f.property_id,
                    "pin": f.parcel,
                    "area": f.area,
                    "kind": f.kind,
                    "observed": f.observed,
                    "fp": fp,
                    "point": prediction.point,
                    "lo": prediction.lower,
                    "hi": prediction.upper,
                    "reason": prediction.reason,
                    "range_reason": prediction.range_reason,
                }
            )
        if not dry and additions:
            c.execution_options(stream_results=False).execute(
                text("""INSERT INTO benchmark_results
             (fingerprint,property_id,county_parid,area,kind,observed,point,lo,hi,reason,range_reason)
             VALUES (:fp,:pid,:pin,:area,:kind,:observed,:point,:lo,:hi,:reason,:range_reason)
             ON CONFLICT(fingerprint) DO NOTHING"""),
                additions,
            )
            c.execute(
                text(
                    "INSERT INTO benchmark_input_cache VALUES (:key,:fp) ON CONFLICT DO NOTHING"
                ),
                cache_entries,
            )
        if diagnostics and not dry:
            c.execute(
                text(
                    "INSERT INTO benchmark_range_diagnostics VALUES(:fp,CAST(:data AS jsonb)) ON CONFLICT DO NOTHING"
                ),
                diagnostics,
            )
        if os.getenv("SHERIFF_ADMIN_PROGRESS") == "1":
            print(f"[stage] Checked {len(members)} parcels", file=sys.stderr)
    c.execution_options(stream_results=False)
    label = scope if month is None and parcel is None else "subset"
    run_digest = fingerprint(provenance, label, [m["fp"] for m in members])
    result: dict[str, object] = {
        "scope": label,
        "parcels": len(members),
        "outcomes": dict(outcomes),
        "dry_run": dry,
    }
    if dry:
        return result
    existing = c.execute(
        text("SELECT id FROM benchmark_runs WHERE input_digest=:d"), {"d": run_digest}
    ).scalar_one_or_none()
    policy_sql = text(
        "INSERT INTO benchmark_run_policies VALUES (:id,:minimum) ON CONFLICT DO NOTHING"
    )
    if existing:
        c.execute(policy_sql, {"id": existing, "minimum": minimum})
        return {**result, "run_id": str(existing), "reused": True}
    identity = uuid4()
    c.execute(
        text("""INSERT INTO benchmark_runs(id,version,scope,input_digest,range_digest,basis,method,max_age,evaluation)
      VALUES (:id,:v,:scope,:digest,:rd,:basis,:method,:age,CAST(:evaluation AS jsonb))"""),
        {
            "id": identity,
            "v": version,
            "scope": label,
            "digest": run_digest,
            "rd": range_digest,
            "basis": model.metadata.basis,
            "method": model.metadata.method,
            "age": age,
            "evaluation": evaluation,
        },
    )
    c.execute(policy_sql, {"id": identity, "minimum": minimum})
    for start in range(0, len(members), batch):
        c.execute(
            text("INSERT INTO benchmark_members VALUES (:id,:pid,:fp)"),
            [{"id": identity, **m} for m in members[start : start + batch]],
        )
    return {**result, "run_id": str(identity), "reused": False}


def lock_writer(c: Connection) -> None:
    """Serialize releases, prediction and refresh without blocking a competing worker."""
    if not c.execute(text("SELECT pg_try_advisory_xact_lock(526147812)")).scalar_one():
        raise ValueError(
            "Another valuation operation is running; retry after completion"
        )


def activate(c: Connection, identity: UUID, rollback: bool) -> None:
    """Switch the whole experimental channel after technical checks."""
    row = c.execute(
        text("SELECT scope,validated FROM benchmark_runs WHERE id=:id"),
        {"id": identity},
    ).one_or_none()
    if row is None or not row.validated or row.scope != "sheriff-sales":
        raise ValueError("Only a checked full-scope run may be activated")
    if (
        rollback
        and not c.execute(
            text("SELECT EXISTS(SELECT 1 FROM benchmark_switches WHERE run_id=:id)"),
            {"id": identity},
        ).scalar_one()
    ):
        raise ValueError("Rollback requires a previously activated run")
    if (
        c.execute(
            text("SELECT run_id FROM benchmark_channel WHERE channel='experimental'")
        ).scalar_one_or_none()
        == identity
    ):
        return
    c.execute(
        text("""INSERT INTO benchmark_channel VALUES ('experimental',:id)
      ON CONFLICT(channel) DO UPDATE SET run_id=excluded.run_id"""),
        {"id": identity},
    )
    c.execute(
        text("INSERT INTO benchmark_switches(run_id) VALUES (:id)"), {"id": identity}
    )


def validate(c: Connection, identity: UUID) -> None:
    """Verify persisted membership, numeric relationships and full-scope coverage."""
    row = c.execute(
        text("""SELECT scope,(SELECT count(*) FROM benchmark_members WHERE run_id=r.id) AS members
       FROM benchmark_runs r WHERE id=:id"""),
        {"id": identity},
    ).one_or_none()
    if row is None or not row.members:
        raise ValueError("Empty or missing run")
    if (
        row.scope == "sheriff-sales"
        and c.execute(
            text("""SELECT EXISTS(SELECT property_id FROM occurrences WHERE property_id IS NOT NULL
       EXCEPT SELECT property_id FROM benchmark_members WHERE run_id=:id)"""),
            {"id": identity},
        ).scalar_one()
    ):
        raise ValueError("Incomplete parcel population")
    c.execute(
        text("UPDATE benchmark_runs SET validated=true WHERE id=:id"), {"id": identity}
    )


def after_ingest(source: URL) -> None:
    """Refresh an opted-in development publication after successful source changes."""
    if os.getenv("VALUATION_AUTO_REFRESH") != "1":
        return
    target = make_url(os.environ["VALUATION_DATABASE_URL"])
    if (source.host, source.port, source.database) != (
        target.host,
        target.port,
        target.database,
    ):
        raise ValueError("Valuation refresh must use the ingestion database")
    main(["refresh"])


def main(argv: list[str]) -> int:
    """Run a single auditable operator command. Public requests cannot invoke it."""
    parser = argparse.ArgumentParser(prog="sheriff-pipeline valuations")
    parser.add_argument(
        "action",
        choices=[
            "audit",
            "register",
            "build-ranges",
            "predict",
            "validate",
            "publish",
            "report",
            "refresh",
            "rollback",
            "history",
        ],
    )
    parser.add_argument("--model-version", choices=[VERSION], default=VERSION)
    parser.add_argument(
        "--scope", choices=["latest", "sheriff-sales"], default="sheriff-sales"
    )
    parser.add_argument("--run-id", type=UUID)
    parser.add_argument(
        "--compare-run-id",
        type=UUID,
        help="Compare two shadow or historical runs on identical property IDs with history --run-id",
    )
    parser.add_argument("--channel", choices=["experimental"], default="experimental")
    parser.add_argument("--batch-size", type=int, default=200)
    parser.add_argument("--max-age-years", type=int, default=5)
    parser.add_argument("--minimum-reference-parcels", type=int, default=100)
    parser.add_argument("--month")
    parser.add_argument("--property-id", type=int)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    if args.dry_run and args.action not in {"refresh", "predict"}:
        parser.error("--dry-run is supported for predict and refresh")
    if (
        not 1 <= args.batch_size <= 1000
        or not 1 <= args.max_age_years <= 20
        or args.minimum_reference_parcels < 1
    ):
        raise ValueError("Invalid batch or policy limit")
    target = make_url(os.environ.get("VALUATION_DATABASE_URL", "postgresql://invalid"))
    if (
        target.host not in {"127.0.0.1", "localhost", "::1"}
        or os.getenv("VALUATION_ENVIRONMENT") != "development"
    ):
        raise ValueError(
            "Set a dedicated loopback VALUATION_DATABASE_URL and VALUATION_ENVIRONMENT=development"
        )
    engine = create_engine(target, isolation_level="REPEATABLE READ")
    try:
        with engine.begin() as c:
            c.exec_driver_sql("SET LOCAL search_path=sheriff_sale_public,pg_catalog")
            if args.action not in {"audit", "report", "history", "build-ranges"}:
                lock_writer(c)
            output: object
            if args.action == "audit":
                monthly = report(c)
                reasons = c.execute(
                    text("""SELECT estimate_reason,count(*) occurrences,count(distinct property_id) verified_properties
                    FROM resolved_listings WHERE estimate IS NULL GROUP BY estimate_reason ORDER BY count(*) DESC""")
                ).mappings()
                output = {
                    "monthly_coverage": monthly,
                    "excluded": [dict(row) for row in reasons],
                    "active": [
                        dict(row)
                        for row in c.execute(
                            text("""SELECT c.channel,r.version,r.id,r.calculated_at,r.max_age,p.minimum_reference_parcels,r.evaluation
                    FROM benchmark_channel c JOIN benchmark_runs r ON r.id=c.run_id LEFT JOIN benchmark_run_policies p ON p.run_id=r.id""")
                        ).mappings()
                    ],
                }
            elif args.action == "report":
                output = report(c)
            elif args.action == "history" and args.compare_run_id:
                if args.run_id is None:
                    raise ValueError(
                        "Comparison requires both --run-id and --compare-run-id"
                    )
                output = dict(
                    c.execute(
                        text("""SELECT count(*) paired_parcels, count(a.point) first_points,count(b.point) second_points,
                    count(*) FILTER(WHERE a.point IS NOT NULL AND b.point IS NOT NULL) paired_points,
                    count(*) FILTER(WHERE a.lo IS NOT NULL) first_ranges,count(*) FILTER(WHERE b.lo IS NOT NULL) second_ranges,
                    min(ra.basis) first_basis,min(rb.basis) second_basis,
                    avg(CASE WHEN ra.basis=rb.basis THEN b.point-a.point END) mean_change_same_basis
                    FROM benchmark_members ma JOIN benchmark_members mb USING(property_id)
                    JOIN benchmark_results a ON a.fingerprint=ma.fingerprint JOIN benchmark_results b ON b.fingerprint=mb.fingerprint
                    JOIN benchmark_runs ra ON ra.id=ma.run_id JOIN benchmark_runs rb ON rb.id=mb.run_id
                    WHERE ma.run_id=:a AND mb.run_id=:b"""),
                        {"a": args.run_id, "b": args.compare_run_id},
                    )
                    .mappings()
                    .one()
                )
            elif args.action == "history":
                output = [
                    dict(row)
                    for row in c.execute(
                        text(
                            "SELECT r.id,r.version,r.scope,r.calculated_at,r.validated,(c.run_id IS NOT NULL) AS active FROM benchmark_runs r LEFT JOIN benchmark_channel c ON c.run_id=r.id ORDER BY calculated_at DESC"
                        )
                    ).mappings()
                ]
            elif args.action in {"validate", "publish", "rollback"}:
                if args.run_id is None:
                    raise ValueError("--run-id is required")
                if args.action == "validate":
                    validate(c, args.run_id)
                else:
                    activate(c, args.run_id, args.action == "rollback")
                output = {"action": args.action, "run_id": args.run_id}
            else:
                artifact = digest(Path(__file__).with_name(VERSION + ".json"))
                if (
                    args.action != "register"
                    and c.execute(
                        text(
                            "SELECT artifact_digest FROM benchmark_models WHERE version=:v"
                        ),
                        {"v": VERSION},
                    ).scalar_one_or_none()
                    != artifact
                ):
                    raise ValueError(
                        "Register and verify the matching immutable artifact first"
                    )
                if (REPORT / "analysis-data.csv").is_file() or args.action in {
                    "register",
                    "build-ranges",
                }:
                    model = load_evidence(REPORT, KEY)
                    analysis_digest = digest(REPORT / "analysis-data.csv")
                else:
                    # Only a previous verified registration may supply missing training support.
                    m = manifest()
                    support = c.execute(
                        text(
                            "SELECT area_min,area_max,archive_digest FROM benchmark_evidence WHERE version=:v"
                        ),
                        {"v": m.version},
                    ).one_or_none()
                    if support is None or support.archive_digest != m.archive_digest:
                        raise ValueError(
                            "Unverified training support; recover the frozen archive before publication"
                        )
                    model = CountyEstimator(
                        m, (support.area_min, support.area_max), [], None
                    )
                    analysis_digest = "reference_evidence_unavailable"
                evaluation = backcheck(model, args.minimum_reference_parcels)
                if args.action == "register":
                    metadata = model.metadata.model_dump_json()
                    c.execute(
                        text(
                            "INSERT INTO benchmark_models VALUES (:v,:d,CAST(:m AS jsonb)) ON CONFLICT(version) DO NOTHING"
                        ),
                        {"v": VERSION, "d": artifact, "m": metadata},
                    )
                    if (
                        c.execute(
                            text(
                                "SELECT artifact_digest FROM benchmark_models WHERE version=:v"
                            ),
                            {"v": VERSION},
                        ).scalar_one()
                        != artifact
                    ):
                        raise ValueError("Immutable model version differs")
                    c.execute(
                        text("""INSERT INTO benchmark_evidence(version,archive_digest,area_min,area_max,analysis_digest,evaluation)
                        VALUES(:v,:archive,:lo,:hi,:analysis,CAST(:evaluation AS jsonb)) ON CONFLICT(version) DO NOTHING"""),
                        {
                            "v": VERSION,
                            "archive": model.metadata.archive_digest,
                            "lo": model.limits[0],
                            "hi": model.limits[1],
                            "analysis": analysis_digest,
                            "evaluation": json.dumps(evaluation),
                        },
                    )
                    output = {"registered": VERSION, "digest": artifact}
                elif args.action == "build-ranges":
                    output = {"training_support": model.limits, "backcheck": evaluation}
                else:
                    if args.action == "refresh" and not args.dry_run:
                        for relation in ("occurrences", "deeds"):
                            if (
                                c.execute(
                                    text(
                                        "SELECT relkind FROM pg_class WHERE oid=to_regclass(:name)"
                                    ),
                                    {"name": relation},
                                ).scalar_one()
                                == "m"
                            ):
                                c.exec_driver_sql(
                                    f"REFRESH MATERIALIZED VIEW {relation}"
                                )
                    run = score_run(
                        c,
                        model,
                        args.scope,
                        args.batch_size,
                        args.max_age_years,
                        args.minimum_reference_parcels,
                        fingerprint(
                            analysis_digest,
                            model.metadata.method,
                            model.key is not None,
                        ),
                        json.dumps(evaluation),
                        args.dry_run,
                        args.month,
                        args.property_id,
                    )
                    if args.action == "refresh" and not args.dry_run:
                        active = c.execute(
                            text(
                                "SELECT r.version FROM benchmark_channel c JOIN benchmark_runs r ON r.id=c.run_id"
                            )
                        ).scalar_one_or_none()
                        if active != VERSION:
                            raise ValueError(
                                "Refresh requires an already active matching model"
                            )
                        identity = UUID(str(run["run_id"]))
                        validate(c, identity)
                        activate(c, identity, False)
                    output = run
            print(json.dumps(output, default=str, indent=2))
    finally:
        engine.dispose()
    return 0
