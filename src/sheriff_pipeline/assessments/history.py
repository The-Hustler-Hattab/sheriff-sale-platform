"""Transactional single-parcel history operations for use by future loaders."""

import hashlib
import json
import unicodedata
from datetime import UTC, date, datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, field_validator
from sqlalchemy import or_, select, text
from sqlalchemy.orm import Session

from sheriff_pipeline.assessments.models import (
    AssessmentObservation,
    AssessmentSource,
    AssessmentStatus,
    CountyProperty,
    PropertyAssessment,
)
from sheriff_pipeline.postgres import configured_schema


class AssessmentValues(BaseModel):
    """Fingerprint version 1. Every field describes the observed parcel."""

    model_config = ConfigDict(
        extra="forbid", strict=True, frozen=True, allow_inf_nan=False
    )

    alternate_parcel_id: str | None = None
    house_number: str | None = None
    house_fraction: str | None = None
    street_name: str | None = None
    unit: str | None = None
    city: str | None = None
    state: str | None = None
    zip_code: str | None = None
    municipality_code: str | None = None
    municipality: str | None = None
    school_district_code: str | None = None
    school_district: str | None = None
    neighborhood_code: str | None = None
    neighborhood: str | None = None
    class_code: str | None = None
    class_description: str | None = None
    use_code: str | None = None
    use_description: str | None = None
    tax_code: str | None = None
    tax_description: str | None = None
    style_code: str | None = None
    building_style: str | None = None
    exterior_code: str | None = None
    exterior_finish: str | None = None
    roof_code: str | None = None
    roof_type: str | None = None
    basement_code: str | None = None
    basement_type: str | None = None
    grade_code: str | None = None
    building_grade: str | None = None
    condition_code: str | None = None
    building_condition: str | None = None
    cdu_code: str | None = None
    cdu_description: str | None = None
    hvac_code: str | None = None
    hvac_description: str | None = None
    sale_validity_code: str | None = None
    sale_validity_description: str | None = None
    homestead_flag: str | None = None
    year_built: int | None = None
    bedrooms: int | None = None
    full_bathrooms: int | None = None
    half_bathrooms: int | None = None
    total_rooms: int | None = None
    fireplace_stacks: int | None = None
    basement_garage_spaces: int | None = None
    assessment_year: int | None = None
    lot_area_sqft: int | None = None
    finished_living_area_sqft: int | None = None
    stories: Decimal | None = None
    county_building_value: Decimal | None = None
    county_land_value: Decimal | None = None
    county_total_value: Decimal | None = None
    county_exempt_building_amount: Decimal | None = None
    local_building_value: Decimal | None = None
    local_land_value: Decimal | None = None
    local_total_value: Decimal | None = None
    base_year_building_value: Decimal | None = None
    base_year_land_value: Decimal | None = None
    base_year_total_value: Decimal | None = None
    last_sale_price: Decimal | None = None
    last_sale_date: date | None = None
    deed_recorded_date: date | None = None

    @field_validator("*", mode="before")
    @classmethod
    def normalize_text(cls, value: object) -> object:
        """Preserve case and internal spacing while normalizing Unicode and blanks."""
        if isinstance(value, str):
            return unicodedata.normalize("NFC", value.strip()) or None
        return value

    @field_validator(
        "county_building_value",
        "county_land_value",
        "county_total_value",
        "county_exempt_building_amount",
        "local_building_value",
        "local_land_value",
        "local_total_value",
        "base_year_building_value",
        "base_year_land_value",
        "base_year_total_value",
        "last_sale_price",
    )
    @classmethod
    def validate_cents(cls, value: Decimal | None) -> Decimal | None:
        """Reject precision loss before the database rounds currency."""
        if value is not None and (
            abs(value) >= 10**14 or value != value.quantize(Decimal("0.01"))
        ):
            raise ValueError("Currency must fit NUMERIC(16,2) exactly")
        return value

    def fingerprint(self) -> str:
        """Hash sorted UTF-8 JSON, retaining explicit nulls and numeric zero."""
        values = self.model_dump()
        for key, value in values.items():
            if isinstance(value, Decimal):
                digits = format(value, "f")
                values[key] = (
                    (digits.rstrip("0").rstrip(".") if "." in digits else digits)
                    if value
                    else "0"
                )
            elif isinstance(value, date):
                values[key] = value.isoformat()
        payload = json.dumps(
            values, sort_keys=True, ensure_ascii=False, separators=(",", ":")
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _version_at(
    session: Session, property_id: int, day: date
) -> PropertyAssessment | None:
    return session.scalars(
        select(PropertyAssessment)
        .execution_options(populate_existing=True)
        .where(
            PropertyAssessment.property_id == property_id,
            PropertyAssessment.observed_from <= day,
            or_(
                PropertyAssessment.observed_until.is_(None),
                PropertyAssessment.observed_until > day,
            ),
        )
    ).one_or_none()


def observe_assessment(
    session: Session, property_id: int, source_id: int, values: AssessmentValues
) -> PropertyAssessment:
    """Register one observation under the caller's transaction, including backfills."""
    parcel = session.scalars(
        select(CountyProperty).where(CountyProperty.id == property_id).with_for_update()
    ).one()
    source = session.get_one(AssessmentSource, source_id)
    if source.processing_status not in (
        AssessmentStatus.PROCESSING,
        AssessmentStatus.PROCESSED,
    ):
        raise ValueError(
            "Only a processing or successful source can record observations"
        )
    day = source.assessment_as_of_date
    if day is None:
        raise ValueError("A dated dataset is required to observe a parcel")
    digest = values.fingerprint()
    old = _version_at(session, parcel.id, day)
    observations = (
        select(AssessmentSource)
        .join(AssessmentObservation)
        .where(AssessmentObservation.property_id == property_id)
    )
    same_day = session.scalars(
        observations.where(AssessmentSource.assessment_as_of_date == day)
    ).first()
    if same_day and (old is None or old.record_hash != digest):
        raise ValueError(
            "Conflicting observations for the same county date require review"
        )

    if old and old.record_hash == digest:
        version = old
    else:
        following = session.scalars(
            observations.where(AssessmentSource.assessment_as_of_date > day)
            .order_by(AssessmentSource.assessment_as_of_date, AssessmentSource.id)
            .limit(1)
        ).first()
        next_day = following.assessment_as_of_date if following else None
        successor = _version_at(session, property_id, next_day) if next_day else None
        end = old.observed_until if old else None
        if old:
            old.observed_until = day
            session.flush()
        if successor and successor is old and following and next_day:
            # A later unchanged membership still witnesses the old configuration.
            restored = PropertyAssessment(
                property_id=property_id,
                assessment_source_document_id=following.id,
                observed_from=next_day,
                observed_until=end,
                record_hash=successor.record_hash,
                **{
                    name: getattr(successor, name)
                    for name in AssessmentValues.model_fields
                },
            )
            session.add(restored)
        if successor and successor.record_hash == digest:
            successor.observed_from = day
            successor.assessment_source_document_id = source_id
            version = successor
        else:
            version = PropertyAssessment(
                property_id=property_id,
                assessment_source_document_id=source_id,
                observed_from=day,
                observed_until=next_day,
                record_hash=digest,
                **values.model_dump(),
            )
            session.add(version)
    if session.get(AssessmentObservation, (source_id, property_id)) is None:
        # The database initializes first/last seen; a worker clock may lag it.
        parcel.last_seen_at = max(parcel.last_seen_at, datetime.now(UTC))
        session.add(
            AssessmentObservation(
                assessment_source_document_id=source_id, property_id=property_id
            )
        )
    session.flush()
    return version


def publish_assessment_source(session: Session, source_id: int) -> bool:
    """Select a strictly newer successful county snapshot, atomically with staged changes."""
    # Serialize publishers even before the first current source exists. A separate
    # lock namespace avoids upgrading a table lock already held by a staged load.
    session.execute(
        text("SELECT pg_advisory_xact_lock(615699330, hashtext(:schema))"),
        {"schema": configured_schema(session.connection())},
    )
    candidate = session.get_one(AssessmentSource, source_id, populate_existing=True)
    if (
        candidate.processing_status != AssessmentStatus.PROCESSED
        or candidate.assessment_as_of_date is None
    ):
        raise ValueError("Only a successfully processed, dated dataset may publish")
    current = session.scalars(
        select(AssessmentSource)
        .where(AssessmentSource.is_current)
        .execution_options(populate_existing=True)
    ).one_or_none()
    if (
        current
        and current.assessment_as_of_date
        and candidate.assessment_as_of_date <= current.assessment_as_of_date
    ):
        return current.id == candidate.id
    if current:
        current.is_current = False
        session.flush()
    candidate.is_current = True
    session.flush()
    return True
