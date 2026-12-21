BEGIN;
SET LOCAL search_path=sheriff_sale_public,sheriff_sale_platform,pg_catalog;
-- Snapshot both sources in the same transaction as occurrences during refresh.
CREATE MATERIALIZED VIEW sale_notices AS
WITH outcomes AS (
    SELECT r.* FROM current_sale_records c
    JOIN sale_records r ON r.id=c.id JOIN source_documents d ON d.id=r.source_document_id
    WHERE d.document_type='RESULTS'
)
SELECT o.listing_id,r.sale_type,r.sale_type_original,
       CASE WHEN r.sale_type <> 'OTHER' THEN initcap(replace(r.sale_type,'_',' ')) END AS foreclosure_category,
       r.sale_status_original,coalesce(t.sale_status_original,r.sale_status_original) AS auction_outcome,
       CASE WHEN coalesce(t.sale_status_original,r.sale_status_original) ~* '^(third party|sold to third party)' THEN 'Third party'
            WHEN coalesce(t.sale_status_original,r.sale_status_original) ~* '^(pltf |sold to plaintiff)' THEN 'Plaintiff' END AS bidder_class,
       r.number_of_tracts,r.source_page_number,r.source_end_page_number,
       (r.legal->>'printed_on')::date AS printed_on,
       r.legal->'plaintiffs' AS plaintiffs,r.legal->'defendants' AS defendants,
       r.legal->>'law_firm' AS law_firm,(r.legal->>'original_auction_date')::date AS original_auction_date,
       r.legal->'attorneys' AS attorneys,r.legal->'flags' AS official_flags,
       r.legal->>'comments' AS comments,
       t.legal->>'comments' AS result_comments,t.source_page_number AS result_page,
       t.legal->'flags' AS result_flags,(t.legal->>'printed_on')::date AS result_printed_on
FROM occurrences o JOIN sale_properties sp ON sp.id=o.listing_id
JOIN sale_records r ON r.id=sp.sale_record_id
LEFT JOIN outcomes t ON o.document_type='LISTINGS' AND t.sale_date=o.auction_date
 AND t.sale_number=o.sale_number AND t.case_number=o.case_number;
CREATE UNIQUE INDEX sale_notice_identity ON sale_notices(listing_id);
CREATE VIEW legal_listings AS SELECT * FROM research_listings JOIN sale_notices USING(listing_id);
DO $grant$
BEGIN
    IF EXISTS (SELECT FROM pg_roles WHERE rolname='sheriff_public_reader') THEN
        GRANT SELECT ON sheriff_sale_public.legal_listings TO sheriff_public_reader;
    END IF;
END
$grant$;
COMMIT;
