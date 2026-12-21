# Sheriff notices — existing installation

## Field inventory

The columns below describe the baseline before 0007 and 005. Y means supported when available, P means partial and – means absent. Public means the combined publication through 004. UI includes existing detail and history.

|Fields|PDF|Parsed|Stored|Public|API|UI|CSV|XLSX|
|---|---|---|---|---|---|---|---|---|
|Sale number, court case, auction date, normalized status|Y|Y|Y|Y|Y|Y|Y|Y|
|Continuation date|Y|Y|Y|Y|Y|Y|–|–|
|Sale type and published wording, original status, tracts, comments, start and end pages|Y|Y|Y|–|–|–|–|–|
|Plaintiff, defendant, plaintiff attorney, Svs, 3129.2, 3129.3, OK, printed date|Y|–|–|–|–|–|–|–|
|Legal category, bidder class, caption|P|P|P|–|–|–|–|–|
|Original auction date and separate firm|–|–|–|–|–|–|–|–|
|Cost and tax bid, auction sale price|Y|Y|Y|Y|Y|Y|Y|Y|
|Street, city, state, ZIP, municipality, printed parcel IDs|Y|Y|Y|P|P|P|P|P|
|Official URLs, source type, publication and update times|P|P|Y|Y|Y|Y|Y|Y|
|County ID, class, use, rooms, floor and lot areas, year, condition, style, assessments|–|–|Y|Y|Y|Y|Y|Y|
|Historical transactions, valuation estimates and bounds, research links|–|–|P|P|Y|Y|P|P|

The upgrade adds the withheld sale fields, role arrays, marked boxes, footer date and screened comments across the publication, detail API, UI and both exports. Cards include the case link, category and whole-case bid. The original date and firm require separate labels in a tabular source. Neither appeared as a distinct column in the sampled CountySuite notices. The sample included January 2025 results, December 2026 results and January 2027 listings. Both kinds use the same repeated banner layout. Prices inside status text support bidder classification only when explicit. Minimum bids and bankruptcy details remain in remarks. No sale-number suffix is interpreted as an original date. Printed page references use one-based PDF pages including any disclaimer.

The legacy current_sale_records projection remains unchanged. A JSONB notice belongs to exactly one sale_records row. The source document identity isolates revisions. The new materialized sale_notices projection uses sale_properties.id and matches later results by date, sale number and case together. legal_listings joins research_listings on the unique occurrence ID. No unnest or party joins change row counts. Original role groups come from the occurrence source. A later result supplies its own outcome, page, checked boxes, printed date and remarks. The property route remains latest by property. Follow the case link for a specific occurrence.

## Ordered Windows rollout

Only proceed after authorization for the target and a recoverable database backup. The configured remote llc installation was read at 0006 with public objects through 003. Account app owns the observed public objects, lacks CREATEROLE and is not the public web identity. No bootstrap rerun is needed. Check for drift before applying anything. Use the owner of sale_records and the Alembic table for step 2. Use the publisher that owns occurrences and deeds with CREATE and USAGE in both schemas and SELECT on the referenced objects for steps 3 and 5. The commands below use the configured owner for both when it has those permissions.

1. Open PowerShell. The root .env must provide POSTGRES_URL and POSTGRES_SCHEMA=sheriff_sale_platform. SHERIFF_DATA_DIR defaults to data. Environment overrides win. These commands use the project driver and do not require psql. The helper reads only the specified repository SQL file.

~~~powershell
Set-Location 'C:\Users\moham\Documents\ChatGPT\sheriff-sale-platform'
function Invoke-SheriffPublicationSql([string]$File) {
  uv run python -c "import sys; from pathlib import Path; from sqlalchemy import create_engine; from sheriff_pipeline.settings import load_settings; c=create_engine(load_settings().database_url()).connect(); c.exec_driver_sql(Path(sys.argv[1]).read_text(encoding='utf-8'),execution_options={'no_parameters':True}); c.commit(); c.close()" (Join-Path 'deploy/public-platform' $File)
  if ($LASTEXITCODE -ne 0) { throw "Publication failed for $File" }
}
uv run alembic current
uv run alembic heads
~~~

In pgAdmin Query Tool connected to llc confirm the preconditions. Verify the owner and an authorized maintenance window. Skip each installed migration. Stop on partial or unexpected objects.

~~~sql
SELECT current_database(),current_user,version_num FROM sheriff_sale_platform.sheriff_alembic_version;
SELECT to_regclass('sheriff_sale_public.benchmark_evidence'),
       to_regclass('sheriff_sale_public.research_listings'),
       to_regclass('sheriff_sale_public.legal_listings'),
       to_regrole('sheriff_public_reader');
SELECT relname,pg_get_userbyid(relowner) FROM pg_class
WHERE oid IN ('sheriff_sale_platform.sale_records'::regclass,
'sheriff_sale_public.occurrences'::regclass,'sheriff_sale_public.deeds'::regclass);
~~~

2. Apply src/sheriff_pipeline/migrations/versions/0007_sale_notice.py via Alembic. Preview the full archive. Inspect review counts before publication. Apply and rerun the preview. The final preview should report zero new enrichments for unchanged inputs.

~~~powershell
uv run alembic upgrade 0007_sale_notice
uv run alembic current
uv run python -m sheriff_pipeline.notice_backfill
uv run python -m sheriff_pipeline.notice_backfill --apply
uv run python -m sheriff_pipeline.notice_backfill
~~~

For scoped work use the following alternatives. The same commands retry unavailable or failed documents after restoring their archived bytes. A dry run omits --apply. Find IDs without exposing storage paths using SELECT id,sale_date,document_type FROM sheriff_sale_platform.source_documents ORDER BY id.

~~~powershell
uv run python -m sheriff_pipeline.notice_backfill --month 2027-01
uv run python -m sheriff_pipeline.notice_backfill --month 2027-01 --apply
$DocumentId = Read-Host 'Source document ID'
uv run python -m sheriff_pipeline.notice_backfill --document $DocumentId
uv run python -m sheriff_pipeline.notice_backfill --document $DocumentId --apply
~~~

Only existing rows are enriched. Every run rechecks the SHA256 and reparses even unchanged PDFs. No downloads occur. Each document commits independently. Failed or mismatched documents retain prior values. Counts describe sale rows including revisions, not individual parcels. Review flags mark withheld or ambiguous fields and generate nonblocking quarantine findings. Original PDFs and ingestion comments stay private to the pipeline. Screening is heuristic. Review source samples and flagged records before enabling public access. Keep query strings out of proxy, analytics and access logs because party searches use URLs.

3. Apply the missing public SQL files in order. In pgAdmin alternatively open and execute each entire file in Query Tool, in the same order. Alembic Python files cannot run there.

~~~powershell
Invoke-SheriffPublicationSql '004-property-research.sql'
Invoke-SheriffPublicationSql '005-sale-notices.sql'
~~~

4. A pre-existing sheriff_public_reader receives the new view grant automatically. If the reader role is absent as observed on llc, a DBA can grant the minimum directly to an existing dedicated login. Substitute its quoted identifier for sheriff_web below. Only if no dedicated login exists, the DBA may first run CREATE ROLE sheriff_web LOGIN; and set authentication privately. Do not provision a second application owner or rerun reader.sql. No ingestion rights are needed.

~~~sql
GRANT CONNECT ON DATABASE llc TO sheriff_web;
GRANT USAGE ON SCHEMA sheriff_sale_public TO sheriff_web;
GRANT SELECT ON sheriff_sale_public.legal_listings, sheriff_sale_public.calendar,
 sheriff_sale_public.deeds, sheriff_sale_public.assessments TO sheriff_web;
~~~

5. Refresh as publisher, including after every future ingestion and notice backfill.

~~~powershell
Invoke-SheriffPublicationSql 'refresh.sql'
~~~

6. Reconnect in pgAdmin as owner. Check 0007_sale_notice, jsonb, counts, role coverage, definitions and equal occurrence counts. Review any missing source rows before proceeding.

~~~sql
SELECT current_database(),current_user,version_num FROM sheriff_sale_platform.sheriff_alembic_version;
SELECT data_type FROM information_schema.columns WHERE table_schema='sheriff_sale_platform'
AND table_name='sale_records' AND column_name='legal';
SELECT count(*) total,count(legal) enriched,count(legal->>'printed_on') printed,
 count(*) FILTER (WHERE jsonb_array_length(legal->'plaintiffs')>0) plaintiffs,
 count(*) FILTER (WHERE jsonb_array_length(legal->'defendants')>0) defendants,
 count(*) FILTER (WHERE jsonb_array_length(legal->'attorneys')>0) attorneys,
 count(legal->>'comments') remarks,count(*) FILTER (WHERE legal->>'review'='true') review
FROM sheriff_sale_platform.sale_records;
SELECT pg_get_viewdef('sheriff_sale_public.legal_listings'::regclass,true);
SELECT count(*),count(DISTINCT listing_id),(SELECT count(*) FROM sheriff_sale_public.occurrences)
FROM sheriff_sale_public.legal_listings;
SELECT has_table_privilege('sheriff_web','sheriff_sale_public.legal_listings','SELECT'),
 has_schema_privilege('sheriff_web','sheriff_sale_platform','USAGE');
~~~

The last pair should be true and false. Use the actual reader login name.

7. Set PUBLIC_DATABASE_URL in deploy/public-platform/.env to the dedicated reader SQLAlchemy URI using postgresql+psycopg2. Keep credentials out of source control. For the repository Compose deployment rebuild both services and check a response.

~~~powershell
docker compose --env-file deploy/public-platform/.env -f deploy/public-platform/compose.yaml up -d --build
$page = Invoke-RestMethod 'http://127.0.0.1:3000/api/v1/listings?month=all&limit=1'
$id = $page.items[0].listing_id
Invoke-RestMethod "http://127.0.0.1:3000/api/v1/listings/$id" | Select-Object sale_number,sale_type,source_page_number,printed_on
~~~

For non-Compose installations follow [operations](operations.md) to restart the API and rebuild Nuxt. Retain the existing release for recovery.

## Recovery

A failed SQL transaction can be rolled back in its session. A failed refresh retains the prior snapshot. On application failure return to the prior application and matching refresh job, keeping additive objects. Correct the parser and rerun scoped enrichment and refresh. To reverse committed data changes restore the pre-upgrade backup to a separate database, verify identities, grants and counts, then switch connections. Alembic refuses to remove populated notices. Do not cascade-drop public dependencies or reinitialize schemas.


## Measured archive preview

On 2026-12-20 a read-only comparison of the 26 stored document hashes and sale keys against local originals matched all 9,194 sale rows. The separate local scan included 28 files with 10,331 rows before matching revisions and duplicate downloads. The table measures source records, before occurrence selection, grouping and pairing of results. It describes a preview. No remote writes were performed.

|Source records with field|Before|Projected|Projected share|
|---|---:|---:|---:|
|Sale type and original description|9194|9194|100.00%|
|Published and normalized status|9194|9194|100.00%|
|Cost and tax bid|9194|9194|100.00%|
|Tracts|9187|9187|99.92%|
|Postponement date|5621|5621|61.14%|
|Sale price|1447|1447|15.74%|
|Ingestion remarks|8736|8736|95.02%|
|Plaintiff groups|0|9194|100.00%|
|Defendant groups and complete captions|0|9192|99.98%|
|Attorney groups|0|9194|100.00%|
|Marked official boxes|0|7486|81.42%|
|Printed date|0|9194|100.00%|
|Screened public remarks|0|7628|82.97%|
|Review flag|0|1110|12.07%|
|Legal category from recorded sale type|0|9194|100.00%|
|Explicit bidder class from original status|0|1447|15.74%|
|Separately labeled firm or original auction date|0|0|0.00%|

All 9,194 were candidates for enrichment. Zero unavailable and zero failed matches. Counts measure field presence, without certifying name boundaries. Two defendant fields and 1,108 remarks were withheld or absent from the screened projection compared with raw role slots and stored comments. Blank boxes are not interpreted as negative assertions. The sampled CountySuite layout has no separate firm or original date field. Classification counts are calculated from existing sale types and original statuses, before pairing. Publication counts can differ.

January 2025 and January 2027 first-sale spot checks matched the parser, a disposable PostgreSQL 17 publication, API, browser caption and both downloads. The test used synthetic source URLs and did not verify remote document availability. Across those two documents 703 sale records produced 750 unique property occurrences in the test publication.
