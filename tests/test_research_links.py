"""Situs normalization, authorized navigation and private mapping lifecycle tests."""

from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
from sqlalchemy.engine import Engine

from sheriff_pipeline import research_links as jobs
from sheriff_pipeline.postgres import configured_schema
from sheriff_public.research import (
    Kind,
    Site,
    full_address,
    resolve,
    verified_id,
)


def example(**changes: object) -> Site:
    """Isolated representative situs with distinct postal city and municipality."""
    fields: dict[str, object] = {
        "listing_id": 123,
        "property_id": 7,
        "county_parid": "0230K00012000000",
        "parcel_ids": ["230-K-12"],
        "address": "15 North O'Brien Road, Apt 02-B",
        "zip_code": "01523-0123",
        "postal_city": "Postal City",
        "latitude": 40.45,
        "longitude": -79.93,
    }
    return Site.model_validate(fields | changes)


def test_search_address_and_units() -> None:
    """Preserve subpremise and identifiers, use only the published postal city."""
    s = example()
    assert full_address(s) == "15 N O'BRIEN RD Unit 02-B, Postal City, PA 01523-0123"
    assert (
        full_address(example(zip_code=None))
        == "15 N O'BRIEN RD Unit 02-B, Postal City, PA"
    )
    assert (
        full_address(example(postal_city=None))
        == "15 N O'BRIEN RD Unit 02-B, PA 01523-0123"
    )
    assert (
        full_address(example(address="12 Main St #04"))
        == "12 MAIN ST Unit 04, Postal City, PA 01523-0123"
    )
    for address in [
        "Main St",
        "VACANT LAND",
        "1 Main St AND 2 Oak St",
        "25-27 Main St",
        "24 Main St - Defendant X",
        "15 Main St; other",
        "0 Main Rd",
    ]:
        assert full_address(example(address=address)) is None
    assert full_address(example(parcel_ids=["01", "02"])) is None


def test_navigation_and_flags(monkeypatch: pytest.MonkeyPatch) -> None:
    """Coordinate order, homepage semantics, direct verified URLs and opt outs."""
    nav = resolve(example())
    links = {link.provider: link for link in nav.links}
    assert nav.parcel_id == "0230K00012000000"
    assert parse_qs(urlsplit(links["county_records"].url or "").query)["ID"] == [
        nav.parcel_id
    ]
    assert parse_qs(urlsplit(links["google_maps"].url or "").query)["query"] == [
        "40.4500000,-79.9300000"
    ]
    assert parse_qs(urlsplit(links["address_search"].url or "").query)["q"] == [
        nav.full_address
    ]
    for key, domain in {
        "homes": "homes.com",
        "zillow": "zillow.com",
        "redfin": "redfin.com",
        "realtor": "realtor.com",
    }.items():
        link = links[key]
        assert link.link_type == Kind.ADDRESS and not link.verified
        dest = urlsplit(link.url or "")
        assert dest.netloc == "www.google.com" and dest.path == "/search"
        assert parse_qs(dest.query)["q"] == [f"{domain} {nav.full_address}"]
    parcel = resolve(example(address=None)).links[0]
    assert parcel.link_type == Kind.PARCEL and not parcel.verified
    assert '"0230K00012000000"' in parse_qs(urlsplit(parcel.url or "").query)["q"][0]
    absent = resolve(example(address=None, property_id=None)).links[0]
    assert absent.url is None and absent.link_type == Kind.UNAVAILABLE
    invalid = resolve(example(verified_urls={"zillow": "https://www.zillow.com/"}))
    assert (
        next(link for link in invalid.links if link.provider == "zillow").link_type
        == Kind.ADDRESS
    )
    for coords in [(None, None), (-79.9, 40.4), (41, -79.9), (float("nan"), -79.9)]:
        by_provider = {
            link.provider: link
            for link in resolve(example(latitude=coords[0], longitude=coords[1])).links
        }
        assert (
            by_provider["google_maps"].link_type == Kind.ADDRESS
            and by_provider["google_satellite"].url is None
        )
    url = "https://www.zillow.com/homedetails/Example-PA/123_zpid/"
    by_provider = {
        link.provider: link
        for link in resolve(example(verified_urls={"zillow": url})).links
    }
    assert by_provider["zillow"].verified and by_provider["zillow"].url == url
    assert all(
        not link.verified
        for link in resolve(
            example(property_id=None, verified_urls={"zillow": url})
        ).links
    )
    monkeypatch.setenv("ZILLOW_ENABLED", "false")
    assert (
        next(link for link in resolve(example()).links if link.provider == "zillow").url
        is None
    )


@pytest.mark.parametrize(
    ("p", "url", "expected"),
    [
        ("zillow", "https://www.zillow.com/homedetails/Test-St/123_zpid/", "123"),
        ("homes", "https://www.homes.com/property/test-st/abc789/", "abc789"),
        (
            "realtor",
            "https://www.realtor.com/realestateandhomes-detail/Test_PA_M12345-67890",
            "12345-67890",
        ),
        ("redfin", "https://www.redfin.com/PA/Test/123-Test-St/home/12345", "12345"),
    ],
)
def test_authorized_patterns(p: str, url: str, expected: str) -> None:
    """Keep provider identifiers distinct from county parcel keys."""
    assert verified_id(p, url) == expected
    for invalid in [
        url + "?next=elsewhere",
        url.replace("https:", "http:"),
        url.replace("www.", "other."),
        url.replace("www.", "name@www."),
        "javascript:alert(1)",
        url.replace("/Test", "/%2e%2e/Test") if "/Test" in url else url + "#fragment",
    ]:
        with pytest.raises(ValueError):
            verified_id(p, invalid)


@pytest.mark.postgres
def test_private_registry(
    postgres_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One active mapping per provider and parcel, retaining every superseded record."""
    ns = '"' + configured_schema(postgres_engine) + '"'
    monkeypatch.setattr(jobs, "PRIVATE", ns)
    monkeypatch.setattr(jobs, "OCCURRENCES", ns + ".occurrences")
    script = (
        Path("deploy/public-platform/004-property-research.sql")
        .read_text()
        .split("CREATE VIEW")[0]
        .replace("BEGIN;", "")
        .replace("sheriff_sale_platform", ns)
    )
    with postgres_engine.begin() as c:
        c.exec_driver_sql("CREATE SCHEMA " + ns)
        c.exec_driver_sql(script)
        c.exec_driver_sql(
            "CREATE TABLE occurrences AS SELECT 7 property_id,'0230K00012000000' county_parid UNION ALL SELECT 8,'0230K00012000001'"
        )
        base = jobs.Mapping(
            property_id=7,
            county_parid="0230K00012000000",
            provider="zillow",
            url="https://www.zillow.com/homedetails/Test/123_zpid/",
            verification_source="Isolated test reference",
            match_method="manual",
            verified_at=datetime.now(UTC),
        )
        assert jobs.save(c, base) == "verified"
        assert jobs.save(c, base) == "unchanged"
        with pytest.raises(ValueError, match="conflicts"):
            jobs.save(
                c,
                base.model_copy(
                    update={"property_id": 8, "county_parid": "0230K00012000001"}
                ),
            )
        new = base.model_copy(
            update={"url": "https://www.zillow.com/homedetails/Test/888_zpid/"}
        )
        with pytest.raises(ValueError, match="differs"):
            jobs.save(c, new)
        assert jobs.save(c, new, True) == "verified"
        assert jobs.save(c, new.model_copy(update={"is_active": False})) == "disabled"
        event = c.exec_driver_sql(
            "SELECT message::jsonb ->> 'verification_source' FROM research_operations WHERE action='disable'"
        ).scalar_one()
        assert event == new.verification_source
        assert (
            c.exec_driver_sql(
                "SELECT count(*) FROM property_external_links WHERE retired_at IS NOT NULL"
            ).scalar_one()
            == 2
        )
