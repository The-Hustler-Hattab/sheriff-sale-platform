BEGIN;
SET LOCAL search_path=sheriff_sale_platform,pg_catalog;
-- Keep historical identities even when the source publication later changes.
CREATE TABLE IF NOT EXISTS research_subjects (
    property_id bigint NOT NULL, county_parid text NOT NULL, PRIMARY KEY(property_id,county_parid)
);
CREATE TABLE IF NOT EXISTS property_external_links (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    property_id bigint NOT NULL, county_parid text NOT NULL,
    provider text NOT NULL CHECK(provider IN ('zillow','redfin','realtor','homes')),
    external_id text NOT NULL, url text NOT NULL,
    verification_source text NOT NULL, match_method text NOT NULL CHECK(match_method IN ('manual','authorized_feed')),
    verified_at timestamptz NOT NULL, last_checked_at timestamptz NOT NULL DEFAULT now(),
    created_at timestamptz NOT NULL DEFAULT now(), retired_at timestamptz,
    FOREIGN KEY(property_id,county_parid) REFERENCES research_subjects
);
CREATE UNIQUE INDEX IF NOT EXISTS research_current_property ON property_external_links(property_id,provider) WHERE retired_at IS NULL;
CREATE UNIQUE INDEX IF NOT EXISTS research_current_identifier ON property_external_links(provider,external_id) WHERE retired_at IS NULL;
CREATE TABLE IF NOT EXISTS research_operations (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, occurred_at timestamptz NOT NULL DEFAULT now(),
    action text NOT NULL, status text NOT NULL, message text NOT NULL
);
CREATE VIEW sheriff_sale_public.research_situs AS
SELECT id listing_id,property_address source_address,city postal_city,state situs_state FROM sale_properties;
CREATE VIEW sheriff_sale_public.research_listings AS
SELECT l.*,s.postal_city,s.situs_state,coalesce(m.urls,'{}'::jsonb) verified_urls
FROM sheriff_sale_public.resolved_listings l
LEFT JOIN sheriff_sale_public.research_situs s ON s.listing_id=l.listing_id AND s.source_address=l.address
LEFT JOIN (SELECT property_id,county_parid,jsonb_object_agg(provider,url) urls
           FROM property_external_links WHERE retired_at IS NULL GROUP BY property_id,county_parid) m
ON m.property_id=l.property_id AND m.county_parid=l.county_parid AND jsonb_array_length(l.parcel_ids)=1;
DO $grant$
BEGIN
    IF EXISTS (SELECT FROM pg_roles WHERE rolname='sheriff_public_reader') THEN
        GRANT SELECT ON sheriff_sale_public.research_listings TO sheriff_public_reader;
    END IF;
END
$grant$;
COMMIT;
