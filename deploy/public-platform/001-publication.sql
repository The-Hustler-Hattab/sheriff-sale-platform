-- Run once as the publisher using psql -v ON_ERROR_STOP=1.
BEGIN;
CREATE SCHEMA sheriff_sale_public;
SET LOCAL search_path = sheriff_sale_public, sheriff_sale_platform, pg_catalog;

CREATE TABLE coordinates (
    county_parid text PRIMARY KEY,
    longitude double precision NOT NULL CHECK (longitude BETWEEN -80.5 AND -79.5),
    latitude double precision NOT NULL CHECK (latitude BETWEEN 40.1 AND 40.8),
    coordinate_source text NOT NULL, coordinate_vintage date NOT NULL,
    accuracy text NOT NULL CHECK (accuracy = 'Parcel centroid')
);
CREATE TABLE valuations (
    property_id bigint PRIMARY KEY REFERENCES sheriff_sale_platform.properties(id),
    estimate numeric(16,2) NOT NULL, lower_bound numeric(16,2) NOT NULL,
    upper_bound numeric(16,2) NOT NULL, valued_at timestamptz NOT NULL,
    model_version text NOT NULL, methodology text NOT NULL, quality text NOT NULL,
    data_quality text NOT NULL, coverage numeric NOT NULL CHECK (coverage > 0 AND coverage < 1),
    CHECK (0 <= lower_bound AND lower_bound <= estimate AND estimate <= upper_bound)
);

CREATE MATERIALIZED VIEW occurrences AS
WITH records AS MATERIALIZED (
    SELECT r.id,r.sale_date,r.case_number,r.sale_number,r.sale_status,r.postponed_to_date,
           r.cost_and_tax_bid,r.sale_price,d.document_type,d.published_at,d.updated_at,
           CASE WHEN d.source_url ~* '^https://(www[.])?sheriffalleghenycounty[.]com/'
                THEN d.source_url END AS source_url
    FROM current_sale_records r JOIN source_documents d ON d.id=r.source_document_id
    WHERE d.document_type IN ('RESULTS','LISTINGS') AND r.sale_date IS NOT NULL
), appearances AS (
    SELECT r.*, outcome.sale_status AS outcome_status, outcome.sale_price AS outcome_price,
           outcome.source_url AS outcome_url, outcome.postponed_to_date AS outcome_next,
           outcome.updated_at AS outcome_updated
    FROM records r LEFT JOIN records outcome ON r.document_type='LISTINGS'
      AND outcome.document_type='RESULTS' AND outcome.sale_date=r.sale_date
      AND outcome.sale_number=r.sale_number AND outcome.case_number=r.case_number
    WHERE r.document_type='LISTINGS' OR NOT EXISTS (
        SELECT 1 FROM records ad JOIN sale_properties sp ON sp.sale_record_id=ad.id
        WHERE ad.document_type='LISTINGS' AND ad.sale_date=r.sale_date
          AND ad.sale_number=r.sale_number AND ad.case_number=r.case_number
    )
)
SELECT s.id AS listing_id, a.property_id, a.county_parid, s.property_address AS address,
       coalesce(nullif(s.municipality,''),a.municipality) AS municipality,
       coalesce(nullif(s.zip_code,''),a.zip_code) AS zip_code, s.parcel_ids,
       r.sale_date AS auction_date,r.document_type,r.sale_number,r.case_number,
       r.sale_status AS source_status,coalesce(r.outcome_status,r.sale_status) AS status,
       coalesce(r.outcome_next,r.postponed_to_date) AS continued_to,
       r.cost_and_tax_bid, CASE WHEN r.document_type='RESULTS' THEN r.sale_price
            ELSE r.outcome_price END AS result_price, r.source_url,
       r.outcome_url, r.published_at,greatest(r.updated_at,r.outcome_updated) AS updated_at,
       a.assessment_as_of_date AS assessed_on,a.school_district,a.class_description AS property_type,
       a.use_description AS property_use,a.year_built,a.bedrooms,a.full_bathrooms,
       a.half_bathrooms,a.full_bathrooms + 0.5*a.half_bathrooms AS bathrooms,
       a.finished_living_area_sqft AS living_area,a.lot_area_sqft AS lot_area,
       a.county_total_value AS assessed_value,a.building_condition AS condition,
       a.building_style AS style,a.exterior_finish,a.hvac_description AS hvac,
       a.stories,a.basement_type,a.basement_garage_spaces AS garage_spaces
FROM appearances r JOIN sale_properties s ON s.sale_record_id=r.id
LEFT JOIN sale_property_parcels m ON m.sale_property_id=s.id AND m.source_ordinal=0
    AND jsonb_array_length(s.parcel_ids)=1 AND NOT m.requires_review
    AND m.match_status IN ('MATCHED','MANUALLY_VERIFIED')
LEFT JOIN current_property_assessments a ON a.property_id=m.property_id
    AND a.current_source_document_id=m.assessment_source_document_id;

CREATE UNIQUE INDEX occurrence_identity ON occurrences(listing_id);
CREATE INDEX occurrence_calendar ON occurrences(auction_date DESC,listing_id);
CREATE INDEX occurrence_property ON occurrences(property_id,auction_date DESC);
CREATE INDEX occurrence_municipality ON occurrences(lower(municipality));
CREATE INDEX occurrence_zip ON occurrences(zip_code);

CREATE MATERIALIZED VIEW deeds AS
SELECT p.property_id,t.id AS transaction_id,t.sale_date,t.recording_date,
       CASE WHEN NOT EXISTS (SELECT 1 FROM transaction_parcels other
                            WHERE other.transaction_id=t.id AND other.id<>p.id)
            THEN t.consideration END AS price,
       t.eligibility,t.resolution,t.rule_version
FROM transaction_parcels p JOIN current_property_transactions t ON t.id=p.transaction_id
JOIN transaction_sources src ON src.id=t.current_source_id AND src.status='PROCESSED'
WHERE p.status='CONFIRMED' AND t.resolution IN ('CONFIRMED','PROVISIONAL')
AND EXISTS (SELECT 1 FROM occurrences o WHERE o.property_id=p.property_id);
CREATE INDEX deed_history ON deeds(property_id,sale_date DESC,transaction_id);
CREATE VIEW assessments AS
SELECT o.property_id,d.assessment_as_of_date AS observed_on,a.county_land_value AS land,
       a.county_building_value AS building,a.county_total_value AS total
FROM assessment_observations o JOIN assessment_source_documents d ON d.id=o.assessment_source_document_id
JOIN property_assessments a ON a.property_id=o.property_id AND d.assessment_as_of_date >= a.observed_from
    AND (a.observed_until IS NULL OR d.assessment_as_of_date < a.observed_until)
WHERE d.processing_status='PROCESSED' AND (d.is_current OR d.published_at IS NOT NULL)
AND EXISTS (SELECT 1 FROM occurrences item WHERE item.property_id=o.property_id);

CREATE VIEW listings AS
SELECT o.*,c.longitude,c.latitude,c.coordinate_source,c.coordinate_vintage,c.accuracy,
       v.estimate,v.lower_bound,v.upper_bound,v.valued_at,v.model_version,v.methodology,
       v.quality,v.data_quality,v.coverage,t.price AS previous_price,t.sale_date AS previous_date
FROM occurrences o LEFT JOIN coordinates c USING(county_parid)
LEFT JOIN valuations v USING(property_id)
LEFT JOIN LATERAL (SELECT price,sale_date FROM deeds t WHERE t.property_id=o.property_id
    AND t.eligibility='ELIGIBLE' AND t.price>0 AND t.sale_date<o.auction_date
    ORDER BY t.sale_date DESC,t.transaction_id DESC LIMIT 1) t ON true;

CREATE VIEW calendar AS SELECT auction_date, count(*) AS count,
    bool_or(document_type='LISTINGS') AS advertised FROM occurrences GROUP BY auction_date;
COMMIT;


