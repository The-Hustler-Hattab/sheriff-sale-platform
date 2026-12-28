"""Fail-closed publisher tests. All writes use the isolated disposable target."""

import os
from uuid import UUID

import pytest

from sheriff_pipeline.valuations.ml.local_copy import local
from sheriff_pipeline.valuations.ml.publish_local import stage, switch


def test_refuse_remote_target() -> None:
    """Runtime isolation must survive untrusted command-line values."""
    with pytest.raises(ValueError):
        local("llc")


@pytest.mark.skipif(
    not os.getenv("AVM_DISPOSABLE"), reason="Requires provisioned avm_test"
)
def test_release_rollback() -> None:
    """Verify restoration and stale input suppression without committing fixture changes."""
    db = local("avm_test")
    with db.connect() as c:
        c.exec_driver_sql("set local search_path=sheriff_sale_public,pg_catalog")
        active = c.exec_driver_sql("select run_id from benchmark_channel").scalar_one()
        query = "select estimate from avm_listings where listing_id=1"
        point = c.exec_driver_sql(query).scalar_one()
        assert point is not None
        switch(c, None)
        assert c.exec_driver_sql(query).scalar_one() is None
        switch(c, active)
        assert c.exec_driver_sql(query).scalar_one() == point
        with pytest.raises(ValueError):
            switch(c, UUID(int=0))
        c.exec_driver_sql(
            "update benchmark_runs set validated=true where id=%s", (active,)
        )
        assert c.exec_driver_sql(query).scalar_one() is None
        with pytest.raises(ValueError):
            switch(c, active)
        c.rollback()
    with pytest.raises(ValueError, match="Changed property inputs"), db.begin() as c:
        c.exec_driver_sql("set local search_path=sheriff_sale_public,pg_catalog")
        c.exec_driver_sql(
            "update rolling_market_listings set bedrooms=99 where listing_id=1"
        )
        assert c.exec_driver_sql(query).scalar_one() is None
        stage(c)
    with db.connect() as c:
        assert (
            c.exec_driver_sql(
                "select estimate from sheriff_sale_public.avm_listings where listing_id=1"
            ).scalar_one()
            == point
        )
