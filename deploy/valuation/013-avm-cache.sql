-- Reuse a result only when approved inputs and independently expected output agree.
BEGIN;
SET LOCAL lock_timeout='3s';
SET LOCAL search_path=pg_catalog,sheriff_avm_private,sheriff_sale_public;
CREATE OR REPLACE VIEW sheriff_avm_private.cached AS
SELECT DISTINCT ON (i.digest,i.property_id) i.digest,i.property_id,r.point,r.lo,r.hi,r.reason,
 e.evidence_quality,e.comp_count
FROM feed f JOIN approved_inputs i USING(digest) JOIN snapshots s USING(digest)
JOIN benchmark_members m ON m.property_id=i.property_id
JOIN releases a ON a.run_id=m.run_id
JOIN snapshots old ON old.digest=a.digest AND old.version=s.version AND old.as_of<=s.as_of
JOIN evidence e ON e.fingerprint=m.fingerprint AND e.source=i.source AND e.prediction_hash=i.expected_hash
JOIN benchmark_results r ON r.fingerprint=m.fingerprint AND r.property_id=i.property_id
ORDER BY i.digest,i.property_id,old.as_of DESC,a.run_id;
COMMIT;
