"""Set-based transaction reconciliation; temporary plans never consume persistent IDs."""

from sqlalchemy import text
from sqlalchemy.engine import Connection

from sheriff_pipeline.postgres import application_relation

STAGE_COLUMNS = "ordinal,fingerprint,event_signature,original_parid,sale_date,recording_date,reported_consideration,deed_book,deed_page,instrument,instrument_description,validation_code,validation_description,original_fields,findings"


def sql(c: Connection, statement: str, **parameters: object) -> None:
    """Execute internal SQL with explicitly qualified application relations."""
    for name in (
        "transaction_sources",
        "transaction_source_rows",
        "property_transactions",
        "transaction_parcels",
        "transaction_classifications",
        "properties",
    ):
        statement = statement.replace("@" + name + "@", application_relation(c, name))
    if c.info.get("transaction_preview"):
        if statement.startswith("CREATE INDEX") or statement.startswith(
            "CREATE UNIQUE INDEX"
        ):
            return
        if statement.startswith("CREATE TEMP TABLE"):
            prefix, query = statement.split(" AS", 1)
            name = prefix.split()[3]
            if name == "tx_stage":
                return
            statement = f"INSERT INTO {name} {query}"
    c.execute(text(statement), parameters)


def preview_tables(c: Connection) -> None:
    """Create empty temporary structures before enforcing a read-only dry run."""
    sql(
        c,
        f"CREATE TEMP TABLE tx_stage AS SELECT {STAGE_COLUMNS},false AS valid_ref FROM @transaction_source_rows@ WITH NO DATA",
    )
    definitions = {
        "tx_refs": "deed_book text,deed_page text,n bigint,parcels bigint,variants bigint",
        "tx_groups": "event_signature text,ordinal bigint,target bigint,uncertain boolean,conflicting boolean",
        "tx_corrections": "event_signature text,id bigint,candidates bigint",
        "tx_decisions": "ordinal bigint,event_signature text,validation_description text,flags text[],eligibility text",
        "tx_class": "event_signature text,ordinal bigint,flags text[],eligibility text",
    }
    for name, columns in definitions.items():
        c.execute(text(f"CREATE TEMP TABLE {name} ({columns})"))
    for name, columns in {
        "tx_stage": "event_signature",
        "tx_refs": "deed_book,deed_page",
        "tx_groups": "event_signature",
        "tx_decisions": "event_signature",
    }.items():
        c.execute(text(f"CREATE INDEX ON {name} ({columns})"))
    c.commit()
    c.info["transaction_preview"] = True


def drop_preview(c: Connection) -> None:
    """Release only this session's temporary planning objects after rollback."""
    c.rollback()
    c.info.pop("transaction_preview", None)
    c.execute(
        text(
            "DROP TABLE IF EXISTS pg_temp.tx_stage,pg_temp.tx_refs,pg_temp.tx_groups,pg_temp.tx_corrections,pg_temp.tx_decisions,pg_temp.tx_class"
        )
    )
    c.commit()


def stage_table(c: Connection) -> None:
    """Create transaction-local COPY storage with the permanent typed column shapes."""
    sql(
        c,
        f"CREATE TEMP TABLE tx_stage ON COMMIT DROP AS SELECT {STAGE_COLUMNS}, false AS valid_ref FROM @transaction_source_rows@ WITH NO DATA",
    )


def reconcile(c: Connection) -> None:
    """Match exact signatures, then uniquely corroborated corrections; preserve uncertainty."""
    sql(c, "CREATE INDEX ON tx_stage(event_signature)")
    sql(c, "ANALYZE tx_stage")
    sql(
        c,
        """CREATE TEMP TABLE tx_refs ON COMMIT DROP AS
      SELECT deed_book,deed_page,count(DISTINCT fingerprint) n,
      count(DISTINCT original_parid) parcels,count(DISTINCT event_signature) variants
      FROM tx_stage WHERE deed_book IS NOT NULL AND deed_page IS NOT NULL GROUP BY 1,2""",
    )
    sql(c, "CREATE INDEX ON tx_refs(deed_book,deed_page)")
    sql(
        c,
        """CREATE TEMP TABLE tx_groups ON COMMIT DROP AS
      SELECT s.event_signature,min(s.ordinal) ordinal,NULL::bigint target,
      bool_or(NOT valid_ref OR s.sale_date IS NULL OR s.recording_date IS NULL OR s.reported_consideration IS NULL OR s.instrument IS NULL) uncertain,
      coalesce(bool_or(r.variants>1),false) conflicting
      FROM tx_stage s LEFT JOIN tx_refs r USING(deed_book,deed_page) GROUP BY s.event_signature""",
    )
    sql(c, "CREATE UNIQUE INDEX ON tx_groups(event_signature)")
    sql(
        c,
        """UPDATE tx_groups g SET target=m.id FROM
      (SELECT s.event_signature,min(r.transaction_id) id FROM tx_groups s
       JOIN @transaction_source_rows@ r USING(event_signature)
       GROUP BY s.event_signature HAVING count(DISTINCT r.transaction_id)=1) m
      WHERE g.event_signature=m.event_signature""",
    )
    sql(
        c,
        """WITH duplicated AS (SELECT target FROM tx_groups WHERE target IS NOT NULL
      GROUP BY target HAVING count(*)>1), ranked AS (
      SELECT g.event_signature,g.target,count(*) OVER(PARTITION BY g.target) n,
      row_number() OVER(PARTITION BY g.target ORDER BY
      CASE WHEN EXISTS(SELECT 1 FROM @transaction_source_rows@ r JOIN @property_transactions@ t
        ON t.id=r.transaction_id AND t.current_source_id=r.source_id
        WHERE r.transaction_id=g.target AND r.event_signature=g.event_signature) THEN 0 ELSE 1 END,
      g.event_signature) position FROM tx_groups g JOIN duplicated USING(target))
      UPDATE tx_groups g SET target=CASE WHEN r.position=1 THEN g.target END,conflicting=true
      FROM ranked r WHERE r.n>1 AND r.event_signature=g.event_signature""",
    )
    # Corrections must have a unique staged reference and one existing corroborated
    # event sharing a parcel. A reused reference or ambiguous candidate never merges.
    sql(
        c,
        """CREATE TEMP TABLE tx_corrections ON COMMIT DROP AS
      SELECT g.event_signature,min(t.id) id,count(DISTINCT t.id) candidates FROM tx_groups g
      JOIN tx_stage s ON s.event_signature=g.event_signature
      JOIN @property_transactions@ t ON t.jurisdiction='Allegheny'
        AND t.deed_book=s.deed_book AND t.deed_page=s.deed_page
        AND t.sale_date=s.sale_date AND t.instrument=s.instrument
      JOIN @transaction_parcels@ p ON p.transaction_id=t.id AND p.original_parid=s.original_parid
      WHERE g.target IS NULL AND NOT g.uncertain AND NOT g.conflicting
        AND s.instrument<>'CO' AND coalesce(s.validation_code,'')<>'99'
      GROUP BY g.event_signature""",
    )
    sql(
        c,
        """UPDATE tx_groups g SET target=x.id FROM tx_corrections x
      WHERE g.event_signature=x.event_signature AND x.candidates=1 AND
      (SELECT count(*) FROM tx_corrections a WHERE a.id=x.id)=1
      AND NOT EXISTS(SELECT 1 FROM tx_groups b WHERE b.target=x.id)""",
    )
    sql(
        c,
        """UPDATE tx_groups g SET conflicting=true FROM tx_stage s
      WHERE s.ordinal=g.ordinal AND g.target IS NULL AND EXISTS(
      SELECT 1 FROM @property_transactions@ t WHERE t.jurisdiction='Allegheny'
      AND t.deed_book=s.deed_book AND t.deed_page=s.deed_page)""",
    )
    sql(c, "ANALYZE tx_groups")


def classify_stage(c: Connection) -> None:
    """Apply transaction-preview-v1 at observation grain before conservative event aggregation."""
    sql(
        c,
        """CREATE TEMP TABLE tx_decisions ON COMMIT DROP AS WITH flagged AS (
      SELECT s.ordinal,s.event_signature,s.validation_description,
      array_remove(ARRAY[
      CASE WHEN r.parcels>1 OR validation_code='H' OR validation_description='MULTI-PARCEL SALE' THEN 'bundle' END,
      CASE WHEN instrument='CO' OR validation_code='99' THEN 'corrective instrument' END,
      CASE WHEN validation_description='SHERIFF SALE' OR instrument IN ('SD','SH') THEN 'sheriff' END,
      CASE WHEN validation_description='LOVE AND AFFECTION SALE' THEN 'related party' END,
      CASE WHEN instrument IN ('TS','CR') OR validation_description IN ('CITY TREASURER SALE','COURT ORDERED SALE','SALE OF PREVIOUS FORECLOSURE - INVALID','SHORT SALE - INVALID') THEN 'distressed' END,
      CASE WHEN reported_consideration IS NULL OR reported_consideration<=0 THEN 'invalid or zero price' END,
      CASE WHEN reported_consideration>0 AND reported_consideration<=1 THEN 'nominal consideration' END,
      CASE WHEN sale_date IS NULL OR recording_date IS NULL OR recording_date<sale_date THEN 'date issue' END,
      CASE WHEN original_parid='' THEN 'missing parcel' END,
      CASE WHEN NOT valid_ref THEN 'missing or placeholder deed' END,
      CASE WHEN r.n>1 AND r.parcels<=1 THEN 'conflicting or repeated reference' END,
      CASE WHEN validation_code IS DISTINCT FROM '0' OR validation_description IS DISTINCT FROM 'VALID SALE' THEN 'unverified market classification' END
      ],NULL) flags FROM tx_stage s LEFT JOIN tx_refs r USING(deed_book,deed_page))
      SELECT *,CASE WHEN cardinality(flags)=0 THEN 'ELIGIBLE'
        WHEN flags && ARRAY['bundle','corrective instrument','sheriff','related party','distressed','invalid or zero price']
          OR validation_description LIKE '%INVALID%' THEN 'EXCLUDED' ELSE 'REVIEW' END eligibility
      FROM flagged""",
    )
    sql(c, "CREATE INDEX ON tx_decisions(event_signature)")
    sql(
        c,
        """CREATE TEMP TABLE tx_class ON COMMIT DROP AS SELECT DISTINCT ON(event_signature)
       event_signature,ordinal,flags,eligibility FROM tx_decisions
       ORDER BY event_signature,CASE eligibility WHEN 'EXCLUDED' THEN 0 WHEN 'REVIEW' THEN 1 ELSE 2 END,ordinal""",
    )


def publish_events(c: Connection, source_id: int) -> None:
    """Assign IDs only for publication and retain earlier observation revisions."""
    relation = application_relation(c, "property_transactions")
    sql(
        c,
        "UPDATE tx_groups SET target=nextval(pg_get_serial_sequence(:relation,'id')) WHERE target IS NULL",
        relation=relation,
    )
    sql(
        c,
        """INSERT INTO @property_transactions@ (id,jurisdiction,deed_book,deed_page,sale_date,recording_date,consideration,instrument,resolution,current_source_id)
       SELECT g.target,'Allegheny',s.deed_book,s.deed_page,s.sale_date,s.recording_date,CASE WHEN NOT g.conflicting THEN s.reported_consideration END,s.instrument,
       CASE WHEN g.uncertain THEN 'UNRESOLVED' WHEN g.conflicting THEN 'CONFLICTING' ELSE 'PROVISIONAL' END,:source
       FROM tx_groups g JOIN tx_stage s ON s.ordinal=g.ordinal
       ON CONFLICT(id) DO UPDATE SET recording_date=excluded.recording_date,consideration=excluded.consideration,
       resolution=excluded.resolution,current_source_id=excluded.current_source_id,updated_at=now()
       WHERE (SELECT (priority,coalesce(modified_at,downloaded_at)) FROM @transaction_sources@ WHERE id=:source) >=
          (SELECT (priority,coalesce(modified_at,downloaded_at)) FROM @transaction_sources@ WHERE id=property_transactions.current_source_id)""",
        source=source_id,
    )
    sql(
        c,
        f"""INSERT INTO @transaction_source_rows@ (source_id,{STAGE_COLUMNS},transaction_id)
       SELECT :source,{",".join("s." + col for col in STAGE_COLUMNS.split(","))},g.target
       FROM tx_stage s JOIN tx_groups g USING(event_signature)""",
        source=source_id,
    )


def publish_parcels(c: Connection) -> None:
    """Link complete PARIDs exactly; leave all unsupported parcel prices unavailable."""
    sql(
        c,
        """INSERT INTO @transaction_parcels@ (transaction_id,property_id,original_parid,resolved_parid,method,status,evidence)
      SELECT DISTINCT g.target,p.id,s.original_parid,p.county_parid,CASE WHEN p.id IS NOT NULL THEN 'exact county PARID' END,
      CASE WHEN p.id IS NULL THEN 'UNRESOLVED' ELSE 'CONFIRMED' END,
      jsonb_build_object('rule','exact-parid-v1','property_state',CASE WHEN p.id IS NULL THEN 'unmatched' WHEN p.is_active THEN 'active' ELSE 'inactive' END)
      FROM tx_stage s JOIN tx_groups g USING(event_signature) LEFT JOIN @properties@ p ON p.county_parid=s.original_parid
      ON CONFLICT(transaction_id,original_parid) DO UPDATE SET property_id=excluded.property_id,resolved_parid=excluded.resolved_parid,
      method=excluded.method,status=excluded.status,evidence=excluded.evidence""",
    )


def publish_classes(c: Connection, source_id: int) -> None:
    """Append one conservative event decision per release with source-row lineage."""
    sql(
        c,
        """INSERT INTO @transaction_classifications@ (transaction_id,source_row_id,original_code,original_description,eligibility,reason,flags,rule_version,dictionary_verified,observed_at)
      SELECT g.target,r.id,r.validation_code,r.validation_description,d.eligibility,
      coalesce(d.flags[1],'county valid single-parcel deed'),to_jsonb(d.flags),'transaction-preview-v1',false,src.downloaded_at
      FROM tx_class d JOIN tx_groups g USING(event_signature)
      JOIN @transaction_source_rows@ r ON r.source_id=:source AND r.ordinal=d.ordinal
      JOIN @transaction_sources@ src ON src.id=:source""",
        source=source_id,
    )
