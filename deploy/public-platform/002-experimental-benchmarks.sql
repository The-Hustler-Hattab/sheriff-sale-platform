BEGIN;
SET LOCAL search_path=sheriff_sale_public,pg_catalog;
CREATE TABLE benchmark_models (
    version text PRIMARY KEY, artifact_digest text NOT NULL, metadata jsonb NOT NULL
);
CREATE TABLE benchmark_runs (
    id uuid PRIMARY KEY, version text NOT NULL REFERENCES benchmark_models,
    scope text NOT NULL, input_digest text NOT NULL UNIQUE, range_digest text NOT NULL,
    basis text NOT NULL, method text NOT NULL, max_age integer NOT NULL,
    calculated_at timestamptz NOT NULL DEFAULT now(), evaluation jsonb NOT NULL,
    validated boolean NOT NULL DEFAULT false
);
CREATE TABLE benchmark_results (
    fingerprint text PRIMARY KEY, property_id bigint NOT NULL, county_parid text NOT NULL,
    area numeric, kind text, observed date, point numeric(18,2), lo numeric(18,2), hi numeric(18,2),
    reason text, range_reason text, generated_at timestamptz NOT NULL DEFAULT now(),
    CHECK ((point IS NULL)=(reason IS NOT NULL)), CHECK(point>0),
    CHECK ((lo IS NULL)=(hi IS NULL)), CHECK(lo>0 AND lo<=point AND point<=hi AND hi>lo)
);
CREATE TABLE benchmark_members (
    run_id uuid REFERENCES benchmark_runs, property_id bigint, fingerprint text NOT NULL REFERENCES benchmark_results,
    PRIMARY KEY(run_id,property_id)
);
CREATE TABLE benchmark_channel (
    channel text PRIMARY KEY CHECK (channel='experimental'), run_id uuid NOT NULL REFERENCES benchmark_runs
);
CREATE TABLE benchmark_switches (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, run_id uuid NOT NULL REFERENCES benchmark_runs,
    switched_at timestamptz NOT NULL DEFAULT now(), operator_name text NOT NULL DEFAULT current_user
);
CREATE VIEW active_benchmarks AS
SELECT r.*,u.version,u.basis,u.method,u.range_digest,u.max_age,model.artifact_digest,u.evaluation
FROM benchmark_channel c JOIN benchmark_runs u ON u.id=c.run_id AND u.validated
JOIN benchmark_models model USING(version) JOIN benchmark_members m ON m.run_id=u.id
JOIN benchmark_results r ON r.fingerprint=m.fingerprint AND r.property_id=m.property_id;

CREATE VIEW resolved_listings AS
SELECT o.*,base.longitude,base.latitude,base.coordinate_source,base.coordinate_vintage,base.accuracy,
    coalesce(base.estimate,b.point) estimate,
    CASE WHEN base.estimate IS NOT NULL THEN base.lower_bound ELSE b.lo END lower_bound,
    CASE WHEN base.estimate IS NOT NULL THEN base.upper_bound ELSE b.hi END upper_bound,
    CASE WHEN base.estimate IS NOT NULL THEN base.valued_at ELSE b.generated_at END valued_at,
    CASE WHEN base.estimate IS NOT NULL THEN base.model_version ELSE b.version END model_version,
    base.methodology,base.quality,base.data_quality,base.coverage,base.previous_price,base.previous_date,
    CASE WHEN base.estimate IS NOT NULL THEN 'validated' WHEN b.point IS NOT NULL THEN 'experimental' END estimate_channel,
    CASE WHEN base.estimate IS NULL THEN b.basis END price_basis,
    CASE WHEN base.estimate IS NULL THEN b.method END range_method,
    CASE WHEN base.estimate IS NULL THEN b.artifact_digest END artifact_digest,
    CASE WHEN base.estimate IS NULL THEN b.range_digest END range_digest,
    CASE WHEN base.estimate IS NULL THEN (b.evaluation->'all'->>'coverage')::numeric END historical_coverage,
    CASE WHEN base.estimate IS NULL THEN b.range_reason END range_reason,
    CASE WHEN base.estimate IS NOT NULL OR b.point IS NOT NULL THEN NULL
        WHEN jsonb_array_length(o.parcel_ids)>1 THEN 'multiparcel_bundle'
        WHEN o.property_id IS NULL THEN 'pending_parcel_verification'
        WHEN current_setting('sheriff.experimental',true) IS DISTINCT FROM 'on' THEN 'no_eligible_published_model'
        WHEN b.reason IS NOT NULL THEN b.reason
        WHEN o.assessed_on < (current_date-make_interval(years=>active.max_age))::date THEN 'stale_assessment'
        ELSE 'pending_computation' END estimate_reason
FROM occurrences o JOIN listings base USING(listing_id)
LEFT JOIN (SELECT u.max_age FROM benchmark_channel c JOIN benchmark_runs u ON u.id=c.run_id) active ON true
LEFT JOIN active_benchmarks b ON current_setting('sheriff.experimental',true)='on'
    AND b.property_id=o.property_id AND b.county_parid=o.county_parid
    AND b.observed IS NOT DISTINCT FROM o.assessed_on AND b.area IS NOT DISTINCT FROM o.living_area
    AND b.kind IS NOT DISTINCT FROM o.property_type
    AND (b.point IS NULL OR b.observed BETWEEN (current_date-make_interval(years=>b.max_age))::date AND current_date);
COMMIT;
