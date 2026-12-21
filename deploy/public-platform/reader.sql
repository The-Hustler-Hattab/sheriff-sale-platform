-- As an authorized DBA. Supply a new login separately through your secret manager.
CREATE ROLE sheriff_public_reader NOLOGIN;
GRANT USAGE ON SCHEMA sheriff_sale_public TO sheriff_public_reader;
GRANT SELECT ON sheriff_sale_public.listings, sheriff_sale_public.calendar,
    sheriff_sale_public.assessments, sheriff_sale_public.deeds TO sheriff_public_reader;

GRANT SELECT ON sheriff_sale_public.resolved_listings TO sheriff_public_reader;

GRANT SELECT ON sheriff_sale_public.research_listings, sheriff_sale_public.legal_listings TO sheriff_public_reader;
GRANT SELECT ON sheriff_sale_public.market_quarterly_statistics TO sheriff_public_reader;
GRANT SELECT ON sheriff_sale_public.listing_market_areas TO sheriff_public_reader;
GRANT SELECT ON sheriff_sale_public.market_listings TO sheriff_public_reader;
