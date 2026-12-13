"""Relational county parcel identities, observation history and sheriff match evidence."""

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    ForeignKeyConstraint,
    Identity,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, ExcludeConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from sheriff_pipeline.database import Base, PropertyRow


class AssessmentStatus(StrEnum):
    """Allowed assessment status values."""

    DISCOVERED = "DISCOVERED"
    DOWNLOADED = "DOWNLOADED"
    PROCESSING = "PROCESSING"
    PROCESSED = "PROCESSED"
    FAILED = "FAILED"


class MatchStatus(StrEnum):
    """Allowed match status values."""

    PENDING = "PENDING"
    MATCHED = "MATCHED"
    AMBIGUOUS = "AMBIGUOUS"
    UNMATCHED = "UNMATCHED"
    REVIEW_REQUIRED = "REVIEW_REQUIRED"
    MANUALLY_VERIFIED = "MANUALLY_VERIFIED"
    REJECTED = "REJECTED"


class MatchMethod(StrEnum):
    """Allowed match method values."""

    EXACT = "EXACT"
    NORMALIZED = "NORMALIZED"
    ALTERNATE_ID = "ALTERNATE_ID"
    ADDRESS = "ADDRESS"
    MANUAL = "MANUAL"


class DecisionType(StrEnum):
    """Allowed decision type values."""

    INITIAL = "INITIAL"
    AUTOMATED = "AUTOMATED"
    AMBIGUITY = "AMBIGUITY"
    VERIFICATION = "VERIFICATION"
    REJECTION = "REJECTION"
    CORRECTION = "CORRECTION"
    INVALIDATION = "INVALIDATION"
    REEVALUATION = "REEVALUATION"


class AssessmentSource(Base):
    """One archived county dataset and its publication state."""

    __tablename__ = "assessment_source_documents"
    __table_args__ = (
        UniqueConstraint(
            "resource_id", "content_hash", name="uq_assessment_resource_hash"
        ),
        CheckConstraint(
            "content_hash ~ '^[0-9a-f]{64}$'", name="ck_assessment_source_hash"
        ),
        CheckConstraint(
            "file_size_bytes >= 0 AND total_records >= 0 AND inserted_records >= 0 AND updated_records >= 0 AND unchanged_records >= 0 AND failed_records >= 0",
            name="ck_assessment_counts",
        ),
        CheckConstraint(
            "NOT is_current OR (processing_status = 'PROCESSED' AND assessment_as_of_date IS NOT NULL)",
            name="ck_assessment_publication",
        ),
        Index(
            "uq_current_assessment_source",
            "is_current",
            unique=True,
            postgresql_where=text("is_current"),
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    dataset_id: Mapped[str] = mapped_column(Text, nullable=False)
    resource_id: Mapped[str] = mapped_column(Text, nullable=False)
    resource_name: Mapped[str] = mapped_column(Text, nullable=False)
    source_url: Mapped[str] = mapped_column(Text, nullable=False)
    original_filename: Mapped[str] = mapped_column(Text, nullable=False)
    storage_path: Mapped[str] = mapped_column(Text, nullable=False)
    file_format: Mapped[str] = mapped_column(Text, nullable=False)
    content_hash: Mapped[str] = mapped_column(Text, nullable=False)
    file_size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    assessment_as_of_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    source_modified_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    published_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    processing_started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    processing_completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    downloaded_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    processing_status: Mapped[AssessmentStatus] = mapped_column(
        Enum(
            AssessmentStatus,
            native_enum=False,
            create_constraint=True,
            name="ck_processing_status_assessmentstatus",
        ),
        server_default="DISCOVERED",
        nullable=False,
    )
    total_records: Mapped[int] = mapped_column(
        BigInteger, server_default="0", nullable=False
    )
    inserted_records: Mapped[int] = mapped_column(
        BigInteger, server_default="0", nullable=False
    )
    updated_records: Mapped[int] = mapped_column(
        BigInteger, server_default="0", nullable=False
    )
    unchanged_records: Mapped[int] = mapped_column(
        BigInteger, server_default="0", nullable=False
    )
    failed_records: Mapped[int] = mapped_column(
        BigInteger, server_default="0", nullable=False
    )
    is_current: Mapped[bool] = mapped_column(
        Boolean, server_default=text("false"), nullable=False
    )
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class CountyProperty(Base):
    """Stable identity for a county parcel, including retired parcels."""

    __tablename__ = "properties"
    __table_args__ = (
        CheckConstraint(
            "county_parid COLLATE \"C\" ~ '^[0-9A-Z]{16}$'", name="ck_county_parid"
        ),
        CheckConstraint("last_seen_at >= first_seen_at", name="ck_property_seen"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    county_parid: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    first_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, server_default=text("true"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class PropertyAssessment(Base):
    """One observed interval of equal normalized county business attributes."""

    __tablename__ = "property_assessments"
    __table_args__ = (
        CheckConstraint("record_hash ~ '^[0-9a-f]{64}$'", name="ck_assessment_hash"),
        CheckConstraint(
            "observed_until IS NULL OR observed_until > observed_from",
            name="ck_assessment_interval",
        ),
        ExcludeConstraint(
            (text("int8range(property_id, property_id, '[]')"), "&&"),
            (text("daterange(observed_from, observed_until, '[)')"), "&&"),
            using="gist",
            name="ex_assessment_interval",
        ),
        Index(
            "uq_current_property_assessment",
            "property_id",
            unique=True,
            postgresql_where=text("observed_until IS NULL"),
        ),
        Index("ix_assessment_property_history", "property_id", "observed_from"),
        Index("ix_assessment_source", "assessment_source_document_id"),
        Index(
            "ix_current_municipality",
            "municipality_code",
            postgresql_where=text("observed_until IS NULL"),
        ),
        Index(
            "ix_current_zip",
            "zip_code",
            postgresql_where=text("observed_until IS NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    property_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("properties.id"), nullable=False
    )
    assessment_source_document_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("assessment_source_documents.id"), nullable=False
    )
    record_hash: Mapped[str] = mapped_column(Text, nullable=False)
    observed_from: Mapped[date] = mapped_column(Date, nullable=False)
    observed_until: Mapped[date | None] = mapped_column(Date, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )
    alternate_parcel_id: Mapped[str | None] = mapped_column(
        Text, info={"source": "ALT_ID"}, nullable=True
    )
    house_number: Mapped[str | None] = mapped_column(
        Text, info={"source": "PROPERTYHOUSENUM"}, nullable=True
    )
    house_fraction: Mapped[str | None] = mapped_column(
        Text, info={"source": "PROPERTYFRACTION"}, nullable=True
    )
    street_name: Mapped[str | None] = mapped_column(
        Text, info={"source": "PROPERTYADDRESS"}, nullable=True
    )
    unit: Mapped[str | None] = mapped_column(
        Text, info={"source": "PROPERTYUNIT"}, nullable=True
    )
    city: Mapped[str | None] = mapped_column(
        Text, info={"source": "PROPERTYCITY"}, nullable=True
    )
    state: Mapped[str | None] = mapped_column(
        Text, info={"source": "PROPERTYSTATE"}, nullable=True
    )
    zip_code: Mapped[str | None] = mapped_column(
        Text, info={"source": "PROPERTYZIP"}, nullable=True
    )
    municipality_code: Mapped[str | None] = mapped_column(
        Text, info={"source": "MUNICODE"}, nullable=True
    )
    municipality: Mapped[str | None] = mapped_column(
        Text, info={"source": "MUNIDESC"}, nullable=True
    )
    school_district_code: Mapped[str | None] = mapped_column(
        Text, info={"source": "SCHOOLCODE"}, nullable=True
    )
    school_district: Mapped[str | None] = mapped_column(
        Text, info={"source": "SCHOOLDESC"}, nullable=True
    )
    neighborhood_code: Mapped[str | None] = mapped_column(
        Text, info={"source": "NEIGHCODE"}, nullable=True
    )
    neighborhood: Mapped[str | None] = mapped_column(
        Text, info={"source": "NEIGHDESC"}, nullable=True
    )
    class_code: Mapped[str | None] = mapped_column(
        Text, info={"source": "CLASS"}, nullable=True
    )
    class_description: Mapped[str | None] = mapped_column(
        Text, info={"source": "CLASSDESC"}, nullable=True
    )
    use_code: Mapped[str | None] = mapped_column(
        Text, info={"source": "USECODE"}, nullable=True
    )
    use_description: Mapped[str | None] = mapped_column(
        Text, info={"source": "USEDESC"}, nullable=True
    )
    tax_code: Mapped[str | None] = mapped_column(
        Text, info={"source": "TAXCODE"}, nullable=True
    )
    tax_description: Mapped[str | None] = mapped_column(
        Text, info={"source": "TAXDESC"}, nullable=True
    )
    style_code: Mapped[str | None] = mapped_column(
        Text, info={"source": "STYLE"}, nullable=True
    )
    building_style: Mapped[str | None] = mapped_column(
        Text, info={"source": "STYLEDESC"}, nullable=True
    )
    exterior_code: Mapped[str | None] = mapped_column(
        Text, info={"source": "EXTERIORFINISH"}, nullable=True
    )
    exterior_finish: Mapped[str | None] = mapped_column(
        Text, info={"source": "EXTFINISH_DESC"}, nullable=True
    )
    roof_code: Mapped[str | None] = mapped_column(
        Text, info={"source": "ROOF"}, nullable=True
    )
    roof_type: Mapped[str | None] = mapped_column(
        Text, info={"source": "ROOFDESC"}, nullable=True
    )
    basement_code: Mapped[str | None] = mapped_column(
        Text, info={"source": "BASEMENT"}, nullable=True
    )
    basement_type: Mapped[str | None] = mapped_column(
        Text, info={"source": "BASEMENTDESC"}, nullable=True
    )
    grade_code: Mapped[str | None] = mapped_column(
        Text, info={"source": "GRADE"}, nullable=True
    )
    building_grade: Mapped[str | None] = mapped_column(
        Text, info={"source": "GRADEDESC"}, nullable=True
    )
    condition_code: Mapped[str | None] = mapped_column(
        Text, info={"source": "CONDITION"}, nullable=True
    )
    building_condition: Mapped[str | None] = mapped_column(
        Text, info={"source": "CONDITIONDESC"}, nullable=True
    )
    cdu_code: Mapped[str | None] = mapped_column(
        Text, info={"source": "CDU"}, nullable=True
    )
    cdu_description: Mapped[str | None] = mapped_column(
        Text, info={"source": "CDUDESC"}, nullable=True
    )
    hvac_code: Mapped[str | None] = mapped_column(
        Text, info={"source": "HEATINGCOOLING"}, nullable=True
    )
    hvac_description: Mapped[str | None] = mapped_column(
        Text, info={"source": "HEATINGCOOLINGDESC"}, nullable=True
    )
    sale_validity_code: Mapped[str | None] = mapped_column(
        Text, info={"source": "SALECODE"}, nullable=True
    )
    sale_validity_description: Mapped[str | None] = mapped_column(
        Text, info={"source": "SALEDESC"}, nullable=True
    )
    homestead_flag: Mapped[str | None] = mapped_column(
        Text, info={"source": "HOMESTEADFLAG"}, nullable=True
    )
    year_built: Mapped[int | None] = mapped_column(
        SmallInteger, info={"source": "YEARBLT"}, nullable=True
    )
    bedrooms: Mapped[int | None] = mapped_column(
        SmallInteger, info={"source": "BEDROOMS"}, nullable=True
    )
    full_bathrooms: Mapped[int | None] = mapped_column(
        SmallInteger, info={"source": "FULLBATHS"}, nullable=True
    )
    half_bathrooms: Mapped[int | None] = mapped_column(
        SmallInteger, info={"source": "HALFBATHS"}, nullable=True
    )
    total_rooms: Mapped[int | None] = mapped_column(
        SmallInteger, info={"source": "TOTALROOMS"}, nullable=True
    )
    fireplace_stacks: Mapped[int | None] = mapped_column(
        SmallInteger, info={"source": "FIREPLACES"}, nullable=True
    )
    basement_garage_spaces: Mapped[int | None] = mapped_column(
        SmallInteger, info={"source": "BSMTGARAGE"}, nullable=True
    )
    assessment_year: Mapped[int | None] = mapped_column(
        SmallInteger, info={"source": "TAXYEAR"}, nullable=True
    )
    lot_area_sqft: Mapped[int | None] = mapped_column(
        Integer, info={"source": "LOTAREA"}, nullable=True
    )
    finished_living_area_sqft: Mapped[int | None] = mapped_column(
        Integer, info={"source": "FINISHEDLIVINGAREA"}, nullable=True
    )
    stories: Mapped[Decimal | None] = mapped_column(
        Numeric, info={"source": "STORIES"}, nullable=True
    )
    county_building_value: Mapped[Decimal | None] = mapped_column(
        Numeric(16, 2), info={"source": "COUNTYBUILDING"}, nullable=True
    )
    county_land_value: Mapped[Decimal | None] = mapped_column(
        Numeric(16, 2), info={"source": "COUNTYLAND"}, nullable=True
    )
    county_total_value: Mapped[Decimal | None] = mapped_column(
        Numeric(16, 2), info={"source": "COUNTYTOTAL"}, nullable=True
    )
    county_exempt_building_amount: Mapped[Decimal | None] = mapped_column(
        Numeric(16, 2), info={"source": "COUNTYEXEMPTBLDG"}, nullable=True
    )
    local_building_value: Mapped[Decimal | None] = mapped_column(
        Numeric(16, 2), info={"source": "LOCALBUILDING"}, nullable=True
    )
    local_land_value: Mapped[Decimal | None] = mapped_column(
        Numeric(16, 2), info={"source": "LOCALLAND"}, nullable=True
    )
    local_total_value: Mapped[Decimal | None] = mapped_column(
        Numeric(16, 2), info={"source": "LOCALTOTAL"}, nullable=True
    )
    base_year_building_value: Mapped[Decimal | None] = mapped_column(
        Numeric(16, 2), info={"source": "FAIRMARKETBUILDING"}, nullable=True
    )
    base_year_land_value: Mapped[Decimal | None] = mapped_column(
        Numeric(16, 2), info={"source": "FAIRMARKETLAND"}, nullable=True
    )
    base_year_total_value: Mapped[Decimal | None] = mapped_column(
        Numeric(16, 2), info={"source": "FAIRMARKETTOTAL"}, nullable=True
    )
    last_sale_price: Mapped[Decimal | None] = mapped_column(
        Numeric(16, 2), info={"source": "SALEPRICE"}, nullable=True
    )
    last_sale_date: Mapped[date | None] = mapped_column(
        Date, info={"source": "SALEDATE"}, nullable=True
    )
    deed_recorded_date: Mapped[date | None] = mapped_column(
        Date, info={"source": "RECORDDATE"}, nullable=True
    )
    parcel: Mapped[CountyProperty] = relationship(lazy="raise")
    source: Mapped[AssessmentSource] = relationship(lazy="raise")


class AssessmentObservation(Base):
    """Narrow membership evidence for changed and unchanged observations."""

    __tablename__ = "assessment_observations"

    assessment_source_document_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("assessment_source_documents.id"),
        primary_key=True,
        nullable=False,
    )
    property_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("properties.id"), primary_key=True, nullable=False
    )
    __table_args__ = (
        Index(
            "ix_observation_property", "property_id", "assessment_source_document_id"
        ),
    )


class SalePropertyParcel(Base):
    """A sheriff identifier occurrence with its latest reviewed disposition."""

    __tablename__ = "sale_property_parcels"
    __table_args__ = (
        ForeignKeyConstraint(
            ["assessment_source_document_id", "property_id"],
            [
                "assessment_observations.assessment_source_document_id",
                "assessment_observations.property_id",
            ],
            name="fk_approved_source_membership",
        ),
        UniqueConstraint(
            "original_sale_property_id",
            "source_ordinal",
            name="uq_original_parcel_ordinal",
        ),
        UniqueConstraint(
            "sale_property_id", "source_ordinal", name="uq_sale_parcel_ordinal"
        ),
        CheckConstraint(
            "sale_property_id IS NULL OR sale_property_id = original_sale_property_id",
            name="ck_parcel_origin",
        ),
        CheckConstraint(
            "NULLIF(btrim(performed_by),'') IS NOT NULL AND jsonb_typeof(evidence)='object'",
            name="ck_parcel_actor",
        ),
        CheckConstraint(
            "match_status <> 'PENDING' OR (match_method IS NULL AND matched_at IS NULL AND reviewed_at IS NULL)",
            name="ck_parcel_pending",
        ),
        CheckConstraint(
            "match_status='PENDING' OR NULLIF(btrim(match_reason),'') IS NOT NULL",
            name="ck_parcel_reason",
        ),
        CheckConstraint(
            "(reviewed_at IS NULL) = (reviewed_by IS NULL)",
            name="ck_parcel_review_pair",
        ),
        CheckConstraint("source_ordinal >= 0", name="ck_parcel_ordinal"),
        CheckConstraint(
            "(property_id IS NOT NULL) = (match_status IN ('MATCHED','MANUALLY_VERIFIED'))",
            name="ck_parcel_approval",
        ),
        CheckConstraint(
            "match_status <> 'MATCHED' OR (match_method IS NOT NULL AND match_method IN ('EXACT','NORMALIZED','ALTERNATE_ID'))",
            name="ck_parcel_automatic_method",
        ),
        CheckConstraint(
            "match_status <> 'MANUALLY_VERIFIED' OR match_method IS NOT NULL",
            name="ck_parcel_manual_method",
        ),
        CheckConstraint(
            "match_status NOT IN ('MANUALLY_VERIFIED','REJECTED') OR (reviewed_at IS NOT NULL AND NULLIF(btrim(reviewed_by),'') IS NOT NULL AND NULLIF(btrim(match_reason),'') IS NOT NULL)",
            name="ck_parcel_review_evidence",
        ),
        CheckConstraint(
            "property_id IS NULL OR (assessment_source_document_id IS NOT NULL AND matched_at IS NOT NULL AND NULLIF(btrim(matching_rule_version),'') IS NOT NULL AND (NOT requires_review OR match_status='MANUALLY_VERIFIED'))",
            name="ck_parcel_match_evidence",
        ),
        CheckConstraint(
            "match_status NOT IN ('AMBIGUOUS','REVIEW_REQUIRED') OR requires_review",
            name="ck_parcel_review_flag",
        ),
        CheckConstraint(
            "match_method IS DISTINCT FROM 'ADDRESS' OR requires_review OR match_status IN ('MANUALLY_VERIFIED','REJECTED')",
            name="ck_parcel_address_review",
        ),
        Index(
            "ix_parcel_approved_property",
            "property_id",
            postgresql_where=text("property_id IS NOT NULL"),
        ),
        Index(
            "ix_parcel_review",
            "match_status",
            postgresql_where=text(
                "requires_review OR match_status IN ('AMBIGUOUS','UNMATCHED','REVIEW_REQUIRED')"
            ),
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    sale_property_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("sale_properties.id", ondelete="SET NULL"), nullable=True
    )
    original_sale_property_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    sheriff_source_document_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("source_documents.id"), nullable=False
    )
    source_ordinal: Mapped[int] = mapped_column(Integer, nullable=False)
    raw_parcel_id: Mapped[str] = mapped_column(Text, nullable=False)
    normalized_parcel_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    property_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("properties.id"), nullable=True
    )
    assessment_source_document_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("assessment_source_documents.id"), nullable=True
    )
    match_status: Mapped[MatchStatus] = mapped_column(
        Enum(
            MatchStatus,
            native_enum=False,
            create_constraint=True,
            name="ck_match_status_matchstatus",
        ),
        server_default="PENDING",
        nullable=False,
    )
    match_method: Mapped[MatchMethod | None] = mapped_column(
        Enum(
            MatchMethod,
            native_enum=False,
            create_constraint=True,
            name="ck_match_method_matchmethod",
        ),
        nullable=True,
    )
    match_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    matching_rule_version: Mapped[str | None] = mapped_column(Text, nullable=True)
    requires_review: Mapped[bool] = mapped_column(
        Boolean, server_default=text("false"), nullable=False
    )
    matched_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    reviewed_by: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )
    decision_type: Mapped[DecisionType] = mapped_column(
        Enum(
            DecisionType,
            native_enum=False,
            create_constraint=True,
            name="ck_parcel_decision",
        ),
        server_default="INITIAL",
    )
    performed_by: Mapped[str] = mapped_column(Text, server_default="system")
    evidence: Mapped[dict[str, object]] = mapped_column(
        JSONB, server_default=text("'{}'::jsonb")
    )
    sale_property: Mapped[PropertyRow | None] = relationship(lazy="raise")


class ParcelMatchHistory(Base):
    """An immutable explanation of a parcel decision with before and after values."""

    __tablename__ = "parcel_match_history"
    __table_args__ = (
        Index("ix_match_history_parcel", "sale_property_parcel_id", "id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    sale_property_parcel_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("sale_property_parcels.id"), nullable=False
    )
    previous_property_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("properties.id"), nullable=True
    )
    new_property_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("properties.id"), nullable=True
    )
    previous_match_status: Mapped[MatchStatus | None] = mapped_column(
        Enum(
            MatchStatus,
            native_enum=False,
            create_constraint=True,
            name="ck_previous_match_status_matchstatus",
        ),
        nullable=True,
    )
    new_match_status: Mapped[MatchStatus] = mapped_column(
        Enum(
            MatchStatus,
            native_enum=False,
            create_constraint=True,
            name="ck_new_match_status_matchstatus",
        ),
        nullable=False,
    )
    previous_match_method: Mapped[MatchMethod | None] = mapped_column(
        Enum(
            MatchMethod,
            native_enum=False,
            create_constraint=True,
            name="ck_previous_match_method_matchmethod",
        ),
        nullable=True,
    )
    new_match_method: Mapped[MatchMethod | None] = mapped_column(
        Enum(
            MatchMethod,
            native_enum=False,
            create_constraint=True,
            name="ck_new_match_method_matchmethod",
        ),
        nullable=True,
    )
    decision_type: Mapped[DecisionType] = mapped_column(
        Enum(
            DecisionType,
            native_enum=False,
            create_constraint=True,
            name="ck_decision_type_decisiontype",
        ),
        nullable=False,
    )
    decision_reason: Mapped[str] = mapped_column(Text, nullable=False)
    evidence: Mapped[dict[str, object]] = mapped_column(JSONB, nullable=False)
    assessment_source_document_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("assessment_source_documents.id"), nullable=True
    )
    matching_rule_version: Mapped[str | None] = mapped_column(Text, nullable=True)
    performed_by: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
