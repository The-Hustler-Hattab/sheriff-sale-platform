"""Gate enriched characteristics on current evidence and support historical browsing."""

from alembic import op

revision = "0004_enrichment"
down_revision = "0003_assessment_architecture"
branch_labels: str | None = None
depends_on: str | None = None

ORIGINAL = """SELECT r.id AS sale_record_id, r.source_document_id, r.source_page_number,
               r.sale_number, r.case_number, r.sale_date, r.sale_status, d.document_type,
               r.sale_price AS auction_sale_price, r.cost_and_tax_bid,
               s.id AS sale_property_id, s.property_address, s.municipality, s.zip_code,
               s.parcel_ids, m.id AS sale_property_parcel_id, m.source_ordinal, m.raw_parcel_id,
               m.normalized_parcel_id, m.match_status, m.match_method, m.requires_review,
               m.assessment_source_document_id AS match_source_document_id,
               p.id AS property_id, p.county_parid, a.id AS current_assessment_id,
               a.current_source_document_id, a.assessment_as_of_date,
               a.alternate_parcel_id AS current_alternate_parcel_id,
               a.house_number AS current_house_number,
               a.house_fraction AS current_house_fraction,
               a.street_name AS current_street_name,
               a.unit AS current_unit,
               a.city AS current_city,
               a.state AS current_state,
               a.zip_code AS current_zip_code,
               a.municipality_code AS current_municipality_code,
               a.municipality AS current_municipality,
               a.school_district_code AS current_school_district_code,
               a.school_district AS current_school_district,
               a.neighborhood_code AS current_neighborhood_code,
               a.neighborhood AS current_neighborhood,
               a.class_code AS current_class_code,
               a.class_description AS current_class_description,
               a.use_code AS current_use_code,
               a.use_description AS current_use_description,
               a.tax_code AS current_tax_code,
               a.tax_description AS current_tax_description,
               a.style_code AS current_style_code,
               a.building_style AS current_building_style,
               a.exterior_code AS current_exterior_code,
               a.exterior_finish AS current_exterior_finish,
               a.roof_code AS current_roof_code,
               a.roof_type AS current_roof_type,
               a.basement_code AS current_basement_code,
               a.basement_type AS current_basement_type,
               a.grade_code AS current_grade_code,
               a.building_grade AS current_building_grade,
               a.condition_code AS current_condition_code,
               a.building_condition AS current_building_condition,
               a.cdu_code AS current_cdu_code,
               a.cdu_description AS current_cdu_description,
               a.hvac_code AS current_hvac_code,
               a.hvac_description AS current_hvac_description,
               a.sale_validity_code AS current_sale_validity_code,
               a.sale_validity_description AS current_sale_validity_description,
               a.homestead_flag AS current_homestead_flag,
               a.year_built AS current_year_built,
               a.bedrooms AS current_bedrooms,
               a.full_bathrooms AS current_full_bathrooms,
               a.half_bathrooms AS current_half_bathrooms,
               a.total_rooms AS current_total_rooms,
               a.fireplace_stacks AS current_fireplace_stacks,
               a.basement_garage_spaces AS current_basement_garage_spaces,
               a.assessment_year AS current_assessment_year,
               a.lot_area_sqft AS current_lot_area_sqft,
               a.finished_living_area_sqft AS current_finished_living_area_sqft,
               a.stories AS current_stories,
               a.county_building_value AS current_county_building_value,
               a.county_land_value AS current_county_land_value,
               a.county_total_value AS current_county_total_value,
               a.county_exempt_building_amount AS current_county_exempt_building_amount,
               a.local_building_value AS current_local_building_value,
               a.local_land_value AS current_local_land_value,
               a.local_total_value AS current_local_total_value,
               a.base_year_building_value AS current_base_year_building_value,
               a.base_year_land_value AS current_base_year_land_value,
               a.base_year_total_value AS current_base_year_total_value,
               a.last_sale_price AS current_last_sale_price,
               a.last_sale_date AS current_last_sale_date,
               a.deed_recorded_date AS current_deed_recorded_date
        FROM app_schema_token.current_sale_records r
        JOIN app_schema_token.source_documents d ON d.id=r.source_document_id
        JOIN app_schema_token.sale_properties s ON s.sale_record_id=r.id
        LEFT JOIN app_schema_token.sale_property_parcels m ON m.sale_property_id=s.id
        LEFT JOIN app_schema_token.properties p ON p.id=m.property_id
            AND m.match_status IN ('MATCHED','MANUALLY_VERIFIED')
        LEFT JOIN app_schema_token.current_property_assessments a ON a.property_id=p.id"""
HISTORICAL = """SELECT r.id AS sale_record_id, r.source_document_id, r.source_page_number,
               r.sale_number, r.case_number, r.sale_date, r.sale_status, d.document_type,
               r.sale_price AS auction_sale_price, r.cost_and_tax_bid,
               s.id AS sale_property_id, s.property_address, s.municipality, s.zip_code,
               s.parcel_ids, m.id AS sale_property_parcel_id, m.source_ordinal, m.raw_parcel_id,
               m.normalized_parcel_id, m.match_status, m.match_method, m.requires_review,
               m.assessment_source_document_id AS match_source_document_id,
               p.id AS property_id, p.county_parid, a.id AS current_assessment_id,
               a.current_source_document_id, a.assessment_as_of_date,
               a.alternate_parcel_id AS current_alternate_parcel_id,
               a.house_number AS current_house_number,
               a.house_fraction AS current_house_fraction,
               a.street_name AS current_street_name,
               a.unit AS current_unit,
               a.city AS current_city,
               a.state AS current_state,
               a.zip_code AS current_zip_code,
               a.municipality_code AS current_municipality_code,
               a.municipality AS current_municipality,
               a.school_district_code AS current_school_district_code,
               a.school_district AS current_school_district,
               a.neighborhood_code AS current_neighborhood_code,
               a.neighborhood AS current_neighborhood,
               a.class_code AS current_class_code,
               a.class_description AS current_class_description,
               a.use_code AS current_use_code,
               a.use_description AS current_use_description,
               a.tax_code AS current_tax_code,
               a.tax_description AS current_tax_description,
               a.style_code AS current_style_code,
               a.building_style AS current_building_style,
               a.exterior_code AS current_exterior_code,
               a.exterior_finish AS current_exterior_finish,
               a.roof_code AS current_roof_code,
               a.roof_type AS current_roof_type,
               a.basement_code AS current_basement_code,
               a.basement_type AS current_basement_type,
               a.grade_code AS current_grade_code,
               a.building_grade AS current_building_grade,
               a.condition_code AS current_condition_code,
               a.building_condition AS current_building_condition,
               a.cdu_code AS current_cdu_code,
               a.cdu_description AS current_cdu_description,
               a.hvac_code AS current_hvac_code,
               a.hvac_description AS current_hvac_description,
               a.sale_validity_code AS current_sale_validity_code,
               a.sale_validity_description AS current_sale_validity_description,
               a.homestead_flag AS current_homestead_flag,
               a.year_built AS current_year_built,
               a.bedrooms AS current_bedrooms,
               a.full_bathrooms AS current_full_bathrooms,
               a.half_bathrooms AS current_half_bathrooms,
               a.total_rooms AS current_total_rooms,
               a.fireplace_stacks AS current_fireplace_stacks,
               a.basement_garage_spaces AS current_basement_garage_spaces,
               a.assessment_year AS current_assessment_year,
               a.lot_area_sqft AS current_lot_area_sqft,
               a.finished_living_area_sqft AS current_finished_living_area_sqft,
               a.stories AS current_stories,
               a.county_building_value AS current_county_building_value,
               a.county_land_value AS current_county_land_value,
               a.county_total_value AS current_county_total_value,
               a.county_exempt_building_amount AS current_county_exempt_building_amount,
               a.local_building_value AS current_local_building_value,
               a.local_land_value AS current_local_land_value,
               a.local_total_value AS current_local_total_value,
               a.base_year_building_value AS current_base_year_building_value,
               a.base_year_land_value AS current_base_year_land_value,
               a.base_year_total_value AS current_base_year_total_value,
               a.last_sale_price AS current_last_sale_price,
               a.last_sale_date AS current_last_sale_date,
               a.deed_recorded_date AS current_deed_recorded_date
        FROM app_schema_token.sale_records r
        JOIN app_schema_token.source_documents d ON d.id=r.source_document_id
        JOIN app_schema_token.sale_properties s ON s.sale_record_id=r.id
        LEFT JOIN app_schema_token.sale_property_parcels m ON m.sale_property_id=s.id
        LEFT JOIN app_schema_token.properties p ON p.id=m.property_id
            AND NOT m.requires_review AND EXISTS (
                SELECT 1 FROM app_schema_token.assessment_source_documents e
                WHERE e.is_current AND e.id=m.assessment_source_document_id)
            AND m.match_status IN ('MATCHED','MANUALLY_VERIFIED')
        LEFT JOIN app_schema_token.current_property_assessments a ON a.property_id=p.id"""
BASE_CHECK = "property_id IS NULL OR (assessment_source_document_id IS NOT NULL AND matched_at IS NOT NULL AND NULLIF(btrim(matching_rule_version),'') IS NOT NULL AND %s)"


def _ddl(sql: str) -> None:
    schema = op.get_context().version_table_schema
    if not schema:
        raise ValueError("A configured schema is required")
    rendered = sql.replace(
        "app_schema_token",
        op.get_context().dialect.identifier_preparer.quote_identifier(schema),
    )
    if op.get_context().as_sql:
        op.get_context().impl.static_output(rendered + ";")
    else:
        op.get_bind().exec_driver_sql(
            rendered, execution_options={"no_parameters": True}
        )


def _check(expression: str) -> None:
    _ddl(
        "ALTER TABLE app_schema_token.sale_property_parcels DROP CONSTRAINT ck_parcel_match_evidence, ADD CONSTRAINT ck_parcel_match_evidence CHECK ("
        + BASE_CHECK % expression
        + ")"
    )


def upgrade() -> None:
    """Publish only evidence verified against the currently selected county file."""
    _check("(NOT requires_review OR match_status='MANUALLY_VERIFIED')")
    _ddl(
        "CREATE VIEW app_schema_token.historical_enriched_sale_properties AS "
        + HISTORICAL
    )
    _ddl("""CREATE OR REPLACE VIEW app_schema_token.current_enriched_sale_properties AS
        SELECT h.* FROM app_schema_token.historical_enriched_sale_properties h
        JOIN app_schema_token.source_documents d ON d.id=h.source_document_id WHERE d.is_current""")


def downgrade() -> None:
    """Restore the prior projection when no preserved manual approval is flagged."""
    _check("NOT requires_review")
    _ddl(
        "CREATE OR REPLACE VIEW app_schema_token.current_enriched_sale_properties AS "
        + ORIGINAL
    )
    _ddl("DROP VIEW app_schema_token.historical_enriched_sale_properties")
