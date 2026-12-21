BEGIN;
CREATE TABLE sheriff_sale_public.market_parcel_areas (
    county_parid text PRIMARY KEY,
    municipality text,neighborhood text,tract text,zcta text,
    match_archive_sha256 text NOT NULL
);
CREATE VIEW sheriff_sale_public.listing_market_areas AS
SELECT l.listing_id,a.municipality,a.neighborhood,a.tract,a.zcta
FROM sheriff_sale_public.legal_listings l
JOIN sheriff_sale_public.market_parcel_areas a USING(county_parid);
COMMIT;
