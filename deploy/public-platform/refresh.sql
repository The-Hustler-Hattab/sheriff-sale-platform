BEGIN ISOLATION LEVEL REPEATABLE READ;
REFRESH MATERIALIZED VIEW sheriff_sale_public.occurrences;
REFRESH MATERIALIZED VIEW sheriff_sale_public.deeds;
REFRESH MATERIALIZED VIEW sheriff_sale_public.sale_notices;
ANALYZE sheriff_sale_public.sale_notices;
ANALYZE sheriff_sale_public.occurrences;
ANALYZE sheriff_sale_public.deeds;
COMMIT;
