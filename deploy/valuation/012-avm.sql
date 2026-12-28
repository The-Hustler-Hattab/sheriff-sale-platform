-- Publication owner, following 011. No changes to the OLS resolver or channel.
BEGIN;
SET LOCAL lock_timeout='3s';
SET LOCAL search_path=sheriff_sale_public,pg_catalog;
CREATE SCHEMA sheriff_avm_private;
REVOKE ALL ON SCHEMA sheriff_avm_private FROM PUBLIC;
GRANT USAGE ON SCHEMA sheriff_avm_private TO sheriff_avm;

CREATE FUNCTION sheriff_avm_private.identity_hash(l rolling_market_listings) RETURNS text
LANGUAGE sql STABLE AS $$
 SELECT encode(sha256(convert_to(jsonb_build_array(l.property_id,l.county_parid,
 l.assessed_on,l.property_type,l.property_use,l.living_area,l.year_built,l.bedrooms,
 l.full_bathrooms,l.half_bathrooms,l.condition,l.style,l.lot_area,l.assessed_value,
 l.exterior_finish,l.hvac,l.stories,l.basement_type,l.garage_spaces,l.municipality,
 l.latitude,l.longitude,l.school_district,l.neighborhood_code,l.census_tract)::text,'UTF8')),'hex')
$$;
SET LOCAL search_path=sheriff_avm_private,sheriff_sale_public,pg_catalog;
CREATE VIEW identities AS SELECT DISTINCT property_id,county_parid,living_area,property_type,
 assessed_on,identity_hash(l) source FROM rolling_market_listings l
 WHERE property_id IS NOT NULL AND jsonb_array_length(parcel_ids)=1;
CREATE TABLE snapshots (
 digest text PRIMARY KEY, version text NOT NULL REFERENCES benchmark_models,
 as_of date NOT NULL, subjects bytea NOT NULL, sales bytea NOT NULL,
 expected int NOT NULL CHECK(expected>0), created timestamptz DEFAULT now(),
 CHECK(octet_length(subjects)+octet_length(sales)<=67108864),
 CHECK(digest=encode(sha256(sha256(subjects)||sha256(sales)),'hex'))
);
CREATE TABLE approved_inputs (
 digest text REFERENCES snapshots, property_id bigint, source text NOT NULL,
 expected_hash text NOT NULL, PRIMARY KEY(digest,property_id)
);
CREATE TABLE feed (singleton boolean PRIMARY KEY CHECK(singleton), digest text REFERENCES snapshots NOT NULL);
CREATE TABLE evidence (
 fingerprint text PRIMARY KEY REFERENCES benchmark_results, source text NOT NULL,
 evidence_quality text NOT NULL CHECK(evidence_quality IN ('limited','moderate','insufficient')),
 comp_count integer CHECK(comp_count>=0), prediction_hash text NOT NULL
);
CREATE TABLE releases (
 run_id uuid PRIMARY KEY REFERENCES benchmark_runs, digest text UNIQUE NOT NULL REFERENCES snapshots
);
CREATE TABLE active (singleton boolean PRIMARY KEY CHECK(singleton),run_id uuid NOT NULL REFERENCES releases);
CREATE TABLE history (changed_at timestamptz DEFAULT clock_timestamp(), prior uuid, chosen uuid, actor text DEFAULT session_user);
CREATE VIEW pending AS SELECT s.* FROM feed f JOIN snapshots s USING(digest);
CREATE VIEW cached AS SELECT u.digest,r.property_id,r.point,r.lo,r.hi,r.reason,e.evidence_quality,e.comp_count
 FROM releases u JOIN benchmark_members m USING(run_id) JOIN benchmark_results r USING(fingerprint,property_id)
 JOIN evidence e USING(fingerprint);
GRANT SELECT ON pending,cached TO sheriff_avm;

CREATE FUNCTION check_release(candidate uuid) RETURNS void LANGUAGE plpgsql
SET search_path=pg_catalog,sheriff_avm_private,sheriff_sale_public,pg_temp AS $$
DECLARE snap snapshots;
BEGIN
 SELECT s.* INTO STRICT snap FROM releases a JOIN snapshots s USING(digest)
 JOIN benchmark_runs u ON u.id=a.run_id AND u.version=s.version AND u.input_digest=s.digest
 JOIN benchmark_models b ON b.version=s.version AND b.metadata->>'package'=u.range_digest
 WHERE a.run_id=candidate AND NOT u.validated AND u.scope='avm54' AND s.as_of<=current_date;
 IF (SELECT count(*) FROM identities)<>snap.expected OR
 (SELECT count(*) FROM benchmark_members WHERE run_id=candidate)<>snap.expected OR
 (SELECT count(*) FROM approved_inputs i JOIN identities l USING(property_id,source)
 JOIN benchmark_members m ON m.property_id=i.property_id AND m.run_id=candidate
 JOIN benchmark_results r ON r.fingerprint=m.fingerprint AND r.property_id=m.property_id
 JOIN evidence e ON e.fingerprint=r.fingerprint AND e.source=i.source
 WHERE i.digest=snap.digest AND r.county_parid=l.county_parid AND r.observed=l.assessed_on
 AND e.prediction_hash=i.expected_hash AND i.expected_hash=prediction_hash(r.point,r.lo,r.hi,r.reason,e.evidence_quality,e.comp_count))<>snap.expected
 THEN RAISE EXCEPTION 'Stale, incomplete or inconsistent release'; END IF;
END $$;

CREATE FUNCTION prediction_hash(p numeric,l numeric,h numeric,reason text,quality text,n integer)
RETURNS text LANGUAGE sql IMMUTABLE AS $$
 SELECT encode(sha256(convert_to(jsonb_build_array((p*100)::bigint,(l*100)::bigint,(h*100)::bigint,reason,quality,n)::text,'UTF8')),'hex')
$$;
CREATE FUNCTION choose(candidate uuid) RETURNS void LANGUAGE plpgsql
SET search_path=pg_catalog,sheriff_avm_private,sheriff_sale_public,pg_temp AS $$
DECLARE old_id uuid;
BEGIN
 PERFORM pg_advisory_xact_lock(540021);
 SELECT run_id INTO old_id FROM active;
 IF candidate IS NOT NULL THEN
  PERFORM check_release(candidate);
  INSERT INTO active VALUES(true,candidate) ON CONFLICT(singleton) DO UPDATE SET run_id=excluded.run_id;
 ELSE DELETE FROM active;
 END IF;
 IF old_id IS DISTINCT FROM candidate THEN INSERT INTO history(prior,chosen) VALUES(old_id,candidate); END IF;
END $$;

CREATE FUNCTION stage(snapshot_id text,package_hash text,results jsonb,refresh boolean)
RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,sheriff_avm_private,sheriff_sale_public,pg_temp AS $$
DECLARE snap snapshots; candidate uuid:=left(snapshot_id,32)::uuid; prior_run uuid;
BEGIN
 IF NOT pg_try_advisory_xact_lock(540021) THEN RAISE EXCEPTION 'Release busy'; END IF;
 SELECT s.* INTO STRICT snap FROM pending s JOIN benchmark_models b USING(version)
 WHERE digest=snapshot_id AND b.metadata->>'package'=package_hash;
 IF jsonb_array_length(results)<>snap.expected THEN RAISE EXCEPTION 'Wrong count'; END IF;
 CREATE TEMP TABLE verified ON COMMIT DROP AS
 SELECT i.property_id,l.county_parid,l.living_area,l.property_type,l.assessed_on,l.source,
 x.point,x.lo,x.hi,x.reason,x.quality,x.n,i.expected_hash,
 encode(sha256(convert_to(snapshot_id||':'||i.property_id::text||':'||i.source||':'||i.expected_hash,'UTF8')),'hex') fp
 FROM jsonb_to_recordset(results) x(id bigint,point numeric(18,2),lo numeric(18,2),hi numeric(18,2),reason text,quality text,n integer)
 JOIN approved_inputs i ON i.property_id=x.id AND i.digest=snapshot_id
 JOIN identities l ON l.property_id=i.property_id AND l.source=i.source
 WHERE prediction_hash(x.point,x.lo,x.hi,x.reason,x.quality,x.n)=i.expected_hash
 AND ((x.point IS NULL AND x.reason IS NOT NULL AND x.quality='insufficient') OR
 (x.point>0 AND x.lo>0 AND x.hi>=x.point AND x.reason IS NULL AND x.quality IN ('limited','moderate') AND x.n>=0
 AND l.assessed_on BETWEEN snap.as_of-interval '5 years' AND snap.as_of));
 ALTER TABLE pg_temp.verified ADD PRIMARY KEY(property_id);
 IF (SELECT count(*) FROM pg_temp.verified)<>snap.expected THEN RAISE EXCEPTION 'Prediction mismatch'; END IF;
 INSERT INTO benchmark_runs(id,version,scope,input_digest,range_digest,basis,method,max_age,evaluation)
 VALUES(candidate,snap.version,'avm54',snapshot_id,package_hash,'nominal USD','experimental quantile80',5,jsonb_build_object('date',snap.as_of)) ON CONFLICT DO NOTHING;
 INSERT INTO benchmark_results(fingerprint,property_id,county_parid,area,kind,observed,point,lo,hi,reason,generated_at)
 SELECT fp,property_id,county_parid,living_area,property_type,assessed_on,point,lo,hi,reason,(snap.as_of+time '12:00') AT TIME ZONE 'UTC'
 FROM pg_temp.verified ON CONFLICT DO NOTHING;
 INSERT INTO evidence SELECT fp,source,quality,n,expected_hash FROM pg_temp.verified ON CONFLICT DO NOTHING;
 INSERT INTO benchmark_members SELECT candidate,property_id,fp FROM pg_temp.verified ON CONFLICT DO NOTHING;
 INSERT INTO releases VALUES(candidate,snapshot_id) ON CONFLICT DO NOTHING;
 PERFORM check_release(candidate);
 IF refresh AND EXISTS (SELECT FROM active a JOIN releases r USING(run_id) JOIN snapshots s USING(digest)
 WHERE s.version=snap.version AND s.as_of<snap.as_of) THEN PERFORM choose(candidate); END IF;
 RETURN candidate;
END $$;
REVOKE EXECUTE ON ALL FUNCTIONS IN SCHEMA sheriff_avm_private FROM PUBLIC;
GRANT EXECUTE ON FUNCTION stage(text,text,jsonb,boolean) TO sheriff_avm;
GRANT EXECUTE ON FUNCTION identity_hash(rolling_market_listings) TO sheriff_web;
CREATE VIEW published AS SELECT r.*,u.version,u.method,u.basis,u.range_digest,b.artifact_digest,
 e.source,e.evidence_quality,e.comp_count FROM active a JOIN benchmark_runs u ON a.run_id=u.id AND NOT u.validated
 JOIN benchmark_models b USING(version) JOIN benchmark_members m ON m.run_id=u.id
 JOIN benchmark_results r ON r.property_id=m.property_id AND r.fingerprint=m.fingerprint
 JOIN evidence e ON e.fingerprint=r.fingerprint WHERE b.metadata->>'package'=u.range_digest
 AND r.observed BETWEEN (current_date-interval '5 years')::date AND current_date;
DO $$
DECLARE cols text;
BEGIN
 SELECT string_agg(CASE WHEN expr IS NULL THEN format('l.%I',attname)
 ELSE format('CASE WHEN use_ml THEN %s ELSE l.%I END AS %I',expr,attname,attname) END,', ' ORDER BY attnum)
 INTO cols FROM pg_attribute LEFT JOIN (VALUES
 ('estimate','p.point'),('lower_bound','p.lo'),('upper_bound','p.hi'),('valued_at','p.generated_at'),
 ('model_version','p.version'),('price_basis','p.basis'),('artifact_digest','p.artifact_digest'),
 ('range_digest','p.range_digest'),('range_method','p.method'),('range_reason','NULL'),
 ('historical_coverage','NULL'),('estimate_channel','CASE WHEN p.point IS NOT NULL THEN ''experimental'' END'),
 ('estimate_reason','CASE WHEN jsonb_array_length(l.parcel_ids)>1 THEN ''multiparcel_bundle''
 WHEN l.property_id IS NULL THEN ''pending_parcel_verification'' WHEN l.assessed_on<current_date-interval ''5 years'' THEN ''stale_assessment''
 WHEN p.property_id IS NULL THEN ''pending_computation'' ELSE p.reason END')
 ) as overrides(col,expr) ON col=attname
 WHERE attrelid='rolling_market_listings'::regclass AND attnum>0 AND NOT attisdropped;
 EXECUTE 'CREATE VIEW sheriff_sale_public.avm_release_listings AS SELECT '||cols||',
 CASE WHEN use_ml THEN p.evidence_quality END evidence_quality,CASE WHEN use_ml THEN p.comp_count END comp_count
 FROM rolling_market_listings l CROSS JOIN LATERAL (SELECT (EXISTS(SELECT FROM active)
 AND l.estimate_channel IS DISTINCT FROM ''validated'' AND current_setting(''sheriff.experimental'',true)=''on'') use_ml) gate
 LEFT JOIN published p ON use_ml AND p.property_id=l.property_id AND jsonb_array_length(l.parcel_ids)=1
 AND identity_hash(l)=p.source';
END $$;
GRANT SELECT ON sheriff_sale_public.avm_release_listings TO sheriff_web;
COMMIT;
