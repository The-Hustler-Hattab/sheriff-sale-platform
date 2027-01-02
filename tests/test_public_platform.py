"""Publication boundary tests with synthetic records and isolated PostgreSQL schemas."""

import csv
from collections.abc import Callable
from io import BytesIO, StringIO
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from pydantic import ValidationError
from sqlalchemy import text
from sqlalchemy.engine import Engine

from sheriff_pipeline.database import Database
from sheriff_pipeline.postgres import configured_schema
from sheriff_pipeline.sqlite_import import migrate_sqlite
from sheriff_public import api, exports, queries
from sheriff_public.models import Card, ResearchDetail, Search


@pytest.mark.parametrize(
    "params",
    [
        {"bbox": "0,0,0,1"},
        {"bbox": "-81,NaN,-79,42"},
        {"bbox": "-80,40,1"},
        {"limit": 61},
        {"sort": "invalid"},
        {"month": "2027-13"},
        {"bedsMin": 4, "bedsMax": 2},
        {"previousFrom": "2027-01-01", "previousTo": "2026-01-01"},
        {"internal_notes": "yes"},
    ],
)
def test_query_validation(params: dict[str, object]) -> None:
    """Malformed filters fail before any query executes."""
    with pytest.raises(ValidationError):
        Search.model_validate(params)


def test_public_unavailability(monkeypatch: pytest.MonkeyPatch) -> None:
    """Absence of the dedicated credential cannot fall back to an ETL role."""
    monkeypatch.delenv("PUBLIC_DATABASE_URL", raising=False)
    with TestClient(api.create_app()) as client:
        assert client.get("/api/v1/listings").status_code == 503


@pytest.mark.postgres
def test_public_projection(
    postgres_database: Database,
    postgres_engine: Engine,
    schema_engines: Callable[[], Engine],
    original_sqlite: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Exercise the actual migration, row grain, calendar, privacy and null filters."""
    source = postgres_engine.dialect.identifier_preparer.quote_identifier(
        configured_schema(postgres_engine)
    )
    public = postgres_engine.dialect.identifier_preparer.quote_identifier(
        configured_schema(schema_engines())
    )
    private = postgres_engine.dialect.identifier_preparer.quote_identifier(
        configured_schema(schema_engines())
    )
    script = (
        (
            Path("deploy/public-platform/001-publication.sql").read_text()
            + Path("deploy/public-platform/002-experimental-benchmarks.sql").read_text()
            + Path("deploy/public-platform/003-benchmark-evidence.sql").read_text()
            + Path("deploy/public-platform/004-property-research.sql").read_text()
            + Path("deploy/public-platform/005-sale-notices.sql").read_text()
            + Path("deploy/public-platform/006-market-statistics.sql").read_text()
            + Path("deploy/public-platform/007-market-parcel-areas.sql").read_text()
            + Path("deploy/public-platform/008-market-listings.sql").read_text()
            + Path("deploy/public-platform/009-rolling-market.sql").read_text()
            + Path(
                "deploy/public-platform/010-estimated-recent-turnover.sql"
            ).read_text()
            + Path("deploy/public-platform/011-sheriff-sync.sql").read_text()
        )
        .replace("sheriff_sale_platform", source)
        .replace("sheriff_sale_public", public)
    )
    with postgres_engine.connect() as c:
        assert migrate_sqlite(original_sqlite, c, dry_run=False).ok
        c.exec_driver_sql(f"""INSERT INTO {source}.sale_properties
        (sale_record_id,property_address,municipality,parcel_ids) VALUES
        (200,'Synthetic Lane','Synthetic Borough','[]')""")
        # Reuse an older source as a result for the advertised case. Its private fields
        # and unexpected document URL must never appear in public responses.
        c.exec_driver_sql(
            f"""UPDATE {source}.source_documents SET document_type='RESULTS',is_current=true WHERE id=17"""
        )
        c.exec_driver_sql(
            f"""UPDATE {source}.sale_records SET sale_status='STAYED',comments='private fixture sentinel' WHERE id=100"""
        )
        c.exec_driver_sql(f"""UPDATE {source}.sale_records SET legal=
            jsonb_build_object('plaintiffs',jsonb_build_array('Example Bank','A Trust'),
            'defendants',jsonb_build_array('Doe, Jane','Doe, John'),
            'attorneys',jsonb_build_array('A Firm'),'comments','=1+2') WHERE id=200""")
        c.commit()
        c.exec_driver_sql(script, execution_options={"no_parameters": True})
        c.commit()
        # Exercise the real 001–011 dependency chain. Use the disposable test
        # principal for DDL compatibility. Role isolation has its own fixture.
        upgrade = (
            (
                Path("deploy/valuation/012-avm.sql").read_text()
                + "\n"
                + Path("deploy/valuation/013-avm-cache.sql").read_text()
            )
            .replace("sheriff_sale_public", public)
            .replace("sheriff_avm_private", private)
            .replace("TO sheriff_web", "TO CURRENT_USER")
            .replace("TO sheriff_avm", "TO CURRENT_USER")
            .replace(
                f"CREATE SCHEMA {private};", f"CREATE SCHEMA IF NOT EXISTS {private};"
            )
        )
        c.exec_driver_sql(upgrade, execution_options={"no_parameters": True})
        c.commit()
        assert (
            c.exec_driver_sql(
                f"SELECT count(*) FROM {public}.avm_release_listings"
            ).scalar_one()
            == c.exec_driver_sql(
                f"SELECT count(*) FROM {public}.rolling_market_listings"
            ).scalar_one()
        )
    for module in [api, queries, exports]:
        for name in [
            "LISTINGS",
            "CALENDAR",
            "ASSESSMENTS",
            "DEEDS",
            "RESEARCH_LISTINGS",
        ]:
            monkeypatch.setattr(
                module,
                name,
                public
                + "."
                + (
                    "rolling_market_listings"
                    if name in {"LISTINGS", "RESEARCH_LISTINGS"}
                    else name.lower()
                ),
            )
    monkeypatch.setattr(
        api, "MARKET_STATISTICS", public + ".market_quarterly_statistics"
    )
    monkeypatch.setattr(api, "MARKET_AREAS", public + ".listing_market_areas")
    with TestClient(api.create_app(postgres_engine)) as client:
        base = "/api/v1"
        for url in (
            "/market-overlay/tract",
            "/market/municipality/4200300724",
            "/listings/201/market",
        ):
            assert client.get(base + url).json() == []
        assert client.get(base + "/health").status_code == 200
        choices = client.get(base + "/filters").json()
        assert choices["status"] == ["STAYED"]
        assert choices["use"] == []
        assert "Synthetic Borough" in choices["municipality"]
        assert (
            client.get(base + "/auctions/latest").json()["auction_date"] == "2027-01-04"
        )
        assert client.get(base + "/auctions/2000-01-01").status_code == 404
        first = client.get(base + "/listings?limit=1").json()
        second = client.get(base + "/listings?page=2&limit=1").json()
        assert first["total"] == 2
        assert first["status_counts"] == second["status_counts"] == {"STAYED": 2}
        assert first["latest_record_update"]
        assert client.get(base + "/listings?status=all").json()["total"] == 2
        empty = client.get(base + "/listings?status=ACTIVE").json()
        assert empty["status_counts"] == {"STAYED": 2} and empty["total"] == 0
        assert first["items"][0]["listing_id"] != second["items"][0]["listing_id"]
        assert set(first["items"][0]) == (
            set(Card.model_fields) | set(Card.model_computed_fields)
        )
        assert (
            client.get(
                base + "/listings?plaintiff=trust&defendant=jane&attorney=firm"
            ).json()["total"]
            == 2
        )
        assert client.get(base + "/listings?plaintiff=absent").json()["total"] == 0
        endpoint = base + "/listings/export"
        for scope, search, selection, ids in [
            (
                "all",
                {"limit": 1},
                [],
                [first["items"][0]["listing_id"], second["items"][0]["listing_id"]],
            ),
            ("page", {"page": 2, "limit": 1}, [], [second["items"][0]["listing_id"]]),
            ("selected", {"month": "2025-01"}, [201], []),
            ("selected", {}, [201], [201]),
            ("selected", {"status": "active"}, [201], []),
            ("selected", {"status": "stayed"}, [201], [201]),
            ("selected", {"plaintiff": "absent"}, [201], []),
            (
                "selected",
                {"plaintiff": "Trust", "attorney": "firm", "defendant": "Jane"},
                [201],
                [201],
            ),
        ]:
            download = client.post(
                endpoint,
                json={
                    "format": "csv",
                    "scope": scope,
                    "search": search,
                    "selected": selection,
                },
            )
            assert download.status_code == 200 and download.content.startswith(
                b"\xef\xbb\xbf"
            )
            lines = list(csv.DictReader(StringIO(download.content.decode("utf-8-sig"))))
            assert [int(row["Listing ID"]) for row in lines] == ids
            assert all(row["Experimental market benchmark"] == "" for row in lines)
            assert all(
                row["Plaintiff names"] == "Example Bank | A Trust"
                and row["Comments"] == "'=1+2"
                for row in lines
            )
            assert "private fixture sentinel" not in download.text
        workbook = client.post(
            endpoint, json={"format": "xlsx", "scope": "selected", "selected": [201]}
        )
        assert workbook.status_code == 200
        book = load_workbook(BytesIO(workbook.content))
        assert book.sheetnames == [
            "Properties",
            "Summary",
            "Data Dictionary",
            "Methodology",
            "Legal Parties",
            "Neighborhood Statistics",
            "Associated Parcels",
        ]
        assert book["Properties"]["A2"].value == "201"
        assert book["Legal Parties"].max_row == 6
        assert book["Associated Parcels"].max_row == 3
        assert book["Properties"].freeze_panes == "A2"
        cells = {
            cell.value: book["Properties"].cell(2, column)
            for column, cell in enumerate(book["Properties"][1], 1)
        }
        assert cells["Comments"].data_type == "s" and cells["Comments"].value == "=1+2"
        assert (
            cells["Case caption"].value
            == "Example Bank | A Trust vs. Doe, Jane | Doe, John"
        )
        book.close()
        assert exports.safe_text("  =1+2") == "'  =1+2"
        assert exports.safe_text("0230K") == "0230K"
        result = client.get(base + "/listings/201")
        detail = result.json()
        assert set(detail) == (
            set(ResearchDetail.model_fields) | set(ResearchDetail.model_computed_fields)
        )
        assert len(detail["parcel_ids"]) == 2 and detail["property_id"] is None
        assert detail["assessed_value"] is None and detail["estimate"] is None
        assert detail["status"] == "STAYED" and detail["source_status"] == "COMPLETED"
        assert (
            detail["source_url"] is None
            and "private fixture sentinel" not in result.text
        )
        assert (
            client.get(base + "/listings?month=2027-01&q=230-K-12").json()["total"] == 1
        )
        assert client.get(base + "/listings?month=2025-01").json()["total"] == 0
        assert client.get(base + "/listings?bedsMin=0&bathsMin=0").json()["total"] == 0
        assert client.get(base + "/listings?bbox=-81,39,-79,42").json()["total"] == 0
        assert client.get(base + "/map/properties").json() == {
            "items": [],
            "truncated": False,
        }
        assert client.get(base + "/properties/9999").status_code == 404
        assert client.get(base + "/listings?q=%25").json()["total"] == 0
        assert client.get(base + "/listings?sort=bad").status_code == 422
        assert (
            client.get(base + "/listings?valued=false&q=Synthetic").json()["total"] == 1
        )
        # Add several statuses to the same public projection without changing
        # the migrated records, and repeat one ID to simulate join fan-out.
        with postgres_engine.begin() as c:
            c.exec_driver_sql(f"""CREATE VIEW {public}.facet_test AS
                SELECT x.*, now() AS updated_at FROM (VALUES
                (1,'ACTIVE','A',3,1.5,-80,40,100),
                (1,'ACTIVE','A',3,1.5,-80,40,100),
                (2,'STAYED','A',3,2,-80,40,200),
                (3,NULL,'A',4,1,-80,40,300),
                (4,'OTHER','B',1,1,-79,41,400),
                (5,'','A',1,1,-80,40,500)
                ) AS x(listing_id,status,municipality,bedrooms,bathrooms,
                       longitude,latitude,cost_and_tax_bid)""")
        with monkeypatch.context() as patch:
            patch.setattr(api, "LISTINGS", public + ".facet_test")
            for query, counts in [
                ("", {"ACTIVE": 1, "STAYED": 1, "UNKNOWN": 2, "OTHER": 1}),
                ("&municipality=a", {"ACTIVE": 1, "STAYED": 1, "UNKNOWN": 2}),
                ("&bedsMin=3&bathsMin=1.5", {"ACTIVE": 1, "STAYED": 1}),
                ("&bbox=-79.5,40.5,-78,42", {"OTHER": 1}),
                ("&caseCostMin=150&caseCostMax=250", {"STAYED": 1}),
                ("&municipality=absent", {}),
            ]:
                url = base + "/listings?month=all" + query
                result = client.get(url + "&status=POSTPONED").json()
                assert result["status_counts"] == counts and result["items"] == []
                for code, count in counts.items():
                    assert (
                        client.get(
                            base
                            + "/listings/count?month=all"
                            + query
                            + "&status="
                            + code
                        ).json()
                        == count
                    )
    with postgres_engine.begin() as c:
        c.execute(
            text(f"UPDATE {source}.source_documents SET is_current=false WHERE id=17")
        )
        c.exec_driver_sql(f"REFRESH MATERIALIZED VIEW {public}.occurrences")
        assert (
            c.exec_driver_sql(
                f"SELECT count(*) FROM {public}.occurrences WHERE status='STAYED'"
            ).scalar_one()
            == 0
        )
