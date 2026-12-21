-- Run once as DBA on llc after 010-estimated-recent-turnover.sql. Set the login password
-- in the pgAdmin role Properties dialog or use psql \password sheriff_web.
BEGIN;
CREATE ROLE sheriff_public_reader NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
CREATE ROLE sheriff_web LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
GRANT sheriff_public_reader TO sheriff_web;
GRANT CONNECT ON DATABASE llc TO sheriff_public_reader;
GRANT USAGE ON SCHEMA sheriff_sale_public TO sheriff_public_reader;
GRANT SELECT ON sheriff_sale_public.calendar,sheriff_sale_public.deeds,
 sheriff_sale_public.assessments,sheriff_sale_public.rolling_market_listings,
 sheriff_sale_public.dashboard_market_current,sheriff_sale_public.rolling_market_current,sheriff_sale_public.rolling_market_history,
 sheriff_sale_public.market_quarterly_statistics,sheriff_sale_public.listing_market_areas TO sheriff_public_reader;
ALTER ROLE sheriff_web SET default_transaction_read_only=on;
COMMIT;
