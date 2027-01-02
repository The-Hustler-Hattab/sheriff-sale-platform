-- Local snapshot only. The validated production resolver is deliberately unchanged.
CREATE TABLE IF NOT EXISTS avm_evidence (
 fingerprint text PRIMARY KEY REFERENCES benchmark_results,
 source_hash text NOT NULL, evidence_quality text NOT NULL,
 comp_count int, comp_median numeric, comp_ppsf numeric, completeness numeric
);
CREATE OR REPLACE FUNCTION avm_source(l rolling_market_listings) RETURNS text
LANGUAGE sql STABLE AS $$
 SELECT encode(sha256(convert_to(jsonb_build_array(l.property_id,l.county_parid,
 l.assessed_on,l.property_type,l.property_use,l.living_area,l.year_built,l.bedrooms,
 l.full_bathrooms,l.half_bathrooms,l.condition,l.style,l.lot_area,l.assessed_value,
 l.exterior_finish,l.hvac,l.stories,l.basement_type,l.garage_spaces,l.municipality,
 l.latitude,l.longitude,l.school_district,l.neighborhood_code,l.census_tract)::text,'UTF8')),'hex')
$$;
CREATE OR REPLACE VIEW avm_current AS
SELECT m.property_id,r.point,r.lo,r.hi,r.reason,r.generated_at,u.version,u.basis,u.method,
 u.range_digest,b.artifact_digest,e.source_hash,e.evidence_quality,e.comp_count
FROM benchmark_channel c JOIN benchmark_runs u ON c.run_id=u.id AND NOT u.validated
JOIN benchmark_models b ON b.version=u.version AND b.artifact_digest=u.evaluation->>'artifact'
JOIN benchmark_members m ON m.run_id=u.id JOIN benchmark_results r USING(fingerprint,property_id)
JOIN avm_evidence e USING(fingerprint)
WHERE u.scope='local-avm' AND u.version=u.evaluation->>'version'
 AND r.observed BETWEEN (current_date-make_interval(years=>u.max_age))::date AND current_date;
CREATE OR REPLACE VIEW avm_listings AS
SELECT /*public_columns*/,
 b.point estimate,b.lo lower_bound,b.hi upper_bound,b.generated_at valued_at,
 b.version model_version,case when b.point is not null then 'experimental' end estimate_channel,
 b.basis price_basis,b.method range_method,b.artifact_digest,b.range_digest,
 null::numeric historical_coverage,null::text range_reason,
 case when jsonb_array_length(l.parcel_ids)>1 then 'multiparcel_bundle'
      when l.property_id is null then 'pending_parcel_verification'
      when l.assessed_on < (current_date-interval '5 years')::date then 'stale_assessment'
      when b.version is null then 'pending_computation' else b.reason end estimate_reason,
 b.evidence_quality,b.comp_count
FROM rolling_market_listings l LEFT JOIN avm_current b ON
 l.property_id=b.property_id AND jsonb_array_length(l.parcel_ids)<=1 AND avm_source(l)=b.source_hash;
GRANT SELECT ON avm_listings TO avm_reader;
