-- Remove the public integration first. Retain private verification and operator history.
BEGIN;
DROP VIEW IF EXISTS sheriff_sale_public.research_listings;
DROP VIEW IF EXISTS sheriff_sale_public.research_situs;
COMMIT;
