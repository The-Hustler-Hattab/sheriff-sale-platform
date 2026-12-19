"""Permanent transaction architecture regressions on a disposable database."""

from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from alembic import command
from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from sheriff_pipeline.postgres import (
    alembic_config,
    application_relation,
    checked_connection,
    upgrade_schema,
)
from sheriff_pipeline.transactions.models import (
    Eligibility,
    Processing,
    PropertyTransaction,
    Resolution,
    TransactionParcel,
    TransactionSource,
    TransactionSourceRow,
)
from sheriff_pipeline.transactions.services import (
    business_fingerprint,
    classify,
    identity_candidates,
)


def test_transaction_event_grains(postgres_engine: Engine) -> None:
    """Preserve revisions and repeat events while keeping one shared deed price."""
    with checked_connection(postgres_engine) as conn:
        upgrade_schema(conn)
        upgrade_schema(conn)
    with Session(postgres_engine) as session, session.begin():
        source = TransactionSource(
            dataset_id="county",
            resource_id="combined",
            source_url="https://example.test",
            original_filename="sales.csv",
            storage_path="raw/sales.csv",
            content_hash="a" * 64,
            file_size=100,
            downloaded_at=datetime.now(UTC),
            status=Processing.PROCESSED,
        )
        session.add(source)
        session.flush()
        event = PropertyTransaction(
            jurisdiction="Allegheny",
            deed_book="001",
            deed_page="002",
            sale_date=date(2020, 1, 1),
            consideration=Decimal("180000.00"),
            resolution=Resolution.PROVISIONAL,
            current_source_id=source.id,
        )
        session.add(event)
        session.flush()
        row = TransactionSourceRow(
            source_id=source.id,
            ordinal=1,
            fingerprint=business_fingerprint({"PARID": "001"}),
            original_parid="001",
            original_fields={"PARID": "001"},
            transaction_id=event.id,
            deed_book="001",
            deed_page="002",
            validation_code="H",
            validation_description="MULTI-PARCEL SALE",
        )
        session.add(row)
        for parid in ("001", "002", "003"):
            session.add(
                TransactionParcel(
                    transaction_id=event.id,
                    original_parid=parid,
                    status=Resolution.UNRESOLVED,
                )
            )
        session.flush()
        classify(
            session, row, Eligibility.REVIEW, "bundle", "v1", ["dictionary unavailable"]
        )
        classify(
            session, row, Eligibility.EXCLUDED, "shared consideration", "v2", ["bundle"]
        )
        assert identity_candidates(session, row, "Allegheny") == [event]
        relation = application_relation(
            session.connection(), "multiparcel_transactions"
        )
        assert session.execute(
            text(f"SELECT sum(consideration),sum(parcel_count) FROM {relation}")
        ).one() == (Decimal("180000.00"), 3)
        history = application_relation(
            session.connection(), "property_transaction_history"
        )
        assert (
            session.scalar(
                text(
                    f"SELECT count(*) FROM {history} WHERE allocated_consideration IS NOT NULL"
                )
            )
            == 0
        )
        with pytest.raises(IntegrityError), session.begin_nested():
            session.add(
                TransactionSourceRow(
                    source_id=source.id,
                    ordinal=1,
                    fingerprint="b" * 64,
                    original_parid="001",
                    original_fields={},
                )
            )
            session.flush()
        with pytest.raises(IntegrityError), session.begin_nested():
            session.add(
                TransactionParcel(
                    transaction_id=event.id,
                    original_parid="004",
                    status=Resolution.UNRESOLVED,
                    allocated_consideration=Decimal("180000"),
                )
            )
            session.flush()
        session.add(
            PropertyTransaction(
                jurisdiction="Allegheny",
                deed_book="001",
                deed_page="002",
                sale_date=date(2021, 1, 1),
                consideration=Decimal("190000.15"),
                resolution=Resolution.CONFLICTING,
                current_source_id=source.id,
            )
        )
        session.flush()
        assert len(identity_candidates(session, row, "Allegheny")) == 2
        decisions = application_relation(
            session.connection(), "transaction_classifications"
        )
        assert session.scalar(text(f"SELECT count(*) FROM {decisions}")) == 2
        overlap = TransactionSource(
            dataset_id="county",
            resource_id="annual",
            source_url="https://example.test/annual",
            original_filename="annual.csv",
            storage_path="raw/annual.csv",
            content_hash="b" * 64,
            file_size=101,
            downloaded_at=datetime.now(UTC),
            status=Processing.PROCESSED,
        )
        session.add(overlap)
        session.flush()
        corrected = TransactionSourceRow(
            source_id=overlap.id,
            ordinal=1,
            fingerprint=business_fingerprint({"PARID": "001", "SALECODE": "0"}),
            original_parid="001",
            original_fields={"PARID": "001", "SALECODE": "0"},
            transaction_id=event.id,
            recording_date=date(2020, 2, 1),
            validation_code="0",
            validation_description="VALID SALE",
        )
        session.add(corrected)
        session.flush()
        assert identity_candidates(session, corrected, "Allegheny") == []
        classify(
            session,
            corrected,
            Eligibility.REVIEW,
            "corrected observation needs validation",
            "v3",
            ["bundle", "dictionary unavailable"],
        )
        assert session.scalar(text(f"SELECT count(*) FROM {decisions}")) == 3
        assert row.validation_code == "H"
        parcel = (
            session.query(TransactionParcel)
            .filter_by(transaction_id=event.id, original_parid="001")
            .one()
        )
        parcel.allocated_consideration = Decimal("60000.15")
        parcel.allocation_evidence = "Synthetic allocation evidence"
        session.flush()
        session.expire(parcel)
        assert parcel.allocated_consideration == Decimal("60000.15")
    with checked_connection(postgres_engine) as conn:
        config = alembic_config()
        config.attributes["connection"] = conn
        command.downgrade(config, "0004_enrichment")
        upgrade_schema(conn)


def test_fingerprint_ignores_reload_identifier() -> None:
    """CKAN row identity is excluded while business corrections change the hash."""
    assert business_fingerprint(
        {"_id": "1", "PRICE": "180000"}
    ) == business_fingerprint({"_id": "99", "PRICE": "180000"})
    assert business_fingerprint({"PRICE": "180000"}) != business_fingerprint(
        {"PRICE": "180001"}
    )
