BEGIN ISOLATION LEVEL REPEATABLE READ;
REFRESH MATERIALIZED VIEW sheriff_sale_public.occurrences;
REFRESH MATERIALIZED VIEW sheriff_sale_public.deeds;
ANALYZE sheriff_sale_public.occurrences;
ANALYZE sheriff_sale_public.deeds;
COMMIT;
