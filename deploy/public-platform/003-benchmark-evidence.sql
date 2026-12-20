BEGIN;
SET LOCAL search_path=sheriff_sale_public,pg_catalog;
CREATE TABLE benchmark_evidence (
    version text PRIMARY KEY REFERENCES benchmark_models,
    archive_digest text NOT NULL, area_min numeric NOT NULL, area_max numeric NOT NULL,
    analysis_digest text NOT NULL, checked_at timestamptz NOT NULL DEFAULT now(),
    evaluation jsonb NOT NULL
);
CREATE TABLE benchmark_input_cache (
    input_key text PRIMARY KEY,
    fingerprint text NOT NULL REFERENCES benchmark_results
);
CREATE TABLE benchmark_run_policies (
    run_id uuid PRIMARY KEY REFERENCES benchmark_runs,
    minimum_reference_parcels integer NOT NULL CHECK(minimum_reference_parcels > 0)
);
CREATE TABLE benchmark_range_diagnostics (
    fingerprint text PRIMARY KEY REFERENCES benchmark_results,
    diagnostics jsonb NOT NULL
);
ALTER TABLE benchmark_results ADD CONSTRAINT consistent_range_state CHECK (
    (point IS NULL AND lo IS NULL AND range_reason IS NULL) OR
    (point IS NOT NULL AND ((lo IS NULL) = (range_reason IS NOT NULL)))
);
COMMIT;
