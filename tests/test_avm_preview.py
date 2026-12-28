"""Opt-in reconciliation of real AVM rows on the isolated Docker preview."""

import os
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import httpx
import pytest
from playwright.sync_api import expect, sync_playwright
from sqlalchemy import create_engine

from sheriff_pipeline.valuations.ml.local_copy import local
from sheriff_public.models import Detail


@pytest.mark.skipif(
    os.getenv("AVM_BROWSER") != "1", reason="Requires local AVM Docker snapshot"
)
def test_avm_preview() -> None:
    """Check 24 cards, detail pages, database values, suppressed records and map popup."""
    release = os.getenv("AVM_RELEASE_TEST") == "1"
    root = "http://127.0.0.1:3054" if release else "http://localhost:3000"
    folder = Path("data/avm/screens54" if release else "data/avm/screens")
    folder.mkdir(exist_ok=True)
    engine = (
        create_engine("postgresql+psycopg2://sheriff_web@127.0.0.1:55497/postgres")
        if release
        else local("avm_local")
    )
    view = "avm_release_listings" if release else "avm_listings"
    with engine.connect() as db:
        db.exec_driver_sql("set local sheriff.experimental='on'")
        rows = db.exec_driver_sql(f"""select listing_id,property_id,estimate,lower_bound,upper_bound,model_version,evidence_quality,comp_count,estimate_reason,municipality,living_area
        from sheriff_sale_public.{view} where auction_date=(select max(auction_date) from sheriff_sale_public.calendar where advertised)
        order by listing_id limit 24""").all()
    assert len(rows) == 24 and len({r.municipality for r in rows}) > 3
    assert len({r.living_area for r in rows}) > 10
    assert any(r.estimate is None for r in rows)
    with httpx.Client(base_url=root, timeout=30) as client, sync_playwright() as pw:
        assert client.get("/api/v1/health").json()["status"] == "ok"
        browser = pw.chromium.launch(
            channel="msedge",
            args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader"],
        )
        page = browser.new_page(viewport={"width": 1440, "height": 960})
        page.goto(root + "/sheriff-sales")
        expect(page.get_by_label("Auction month")).to_be_enabled()
        for r in rows:
            item = Detail.model_validate(
                client.get(f"/api/v1/listings/{r.listing_id}").json()
            )
            assert (
                item.property_id,
                item.estimate,
                item.lower_bound,
                item.upper_bound,
                item.model_version,
                item.evidence_quality,
                item.comp_count,
                item.estimate_reason,
            ) == tuple(r[1:9])
            card = page.locator(f"#record-{r.listing_id}")
            expect(card).to_be_visible()
            if r.estimate:
                for value in [r.estimate, r.lower_bound, r.upper_bound]:
                    expect(card).to_contain_text(
                        f"${value.quantize(Decimal('1'), rounding=ROUND_HALF_UP):,}"
                    )
                expect(card).to_contain_text(r.model_version)
            else:
                expect(card).to_contain_text(
                    "verified county parcel"
                    if not r.property_id
                    else "residential model"
                    if r.estimate_reason == "unsupported_class"
                    else "living area"
                )
        page.set_viewport_size({"width": 390, "height": 844})
        page.reload()
        expect(page.locator("#record-1 .avm")).to_be_visible()
        page.locator("#record-1").scroll_into_view_if_needed()
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
        page.screenshot(path=folder / "mobile.png")
        page.set_viewport_size({"width": 1440, "height": 960})
        page.goto(root + "/listing/1")
        expect(page.locator(".value-box")).to_contain_text(rows[0].model_version)
        canvas = page.locator(".detail-map canvas.maplibregl-canvas")
        canvas.scroll_into_view_if_needed()
        for _ in range(8):
            canvas.click()
            if page.locator(".map-preview .avm").count():
                break
            page.wait_for_timeout(800)
        expect(page.locator(".map-preview")).to_contain_text(rows[0].model_version)
        page.locator(".detail-map").scroll_into_view_if_needed()
        marker_map = canvas.bounding_box()
        preview = page.locator(".map-preview").bounding_box()
        assert marker_map and preview
        assert preview["y"] >= marker_map["y"] + marker_map["height"]
        page.screenshot(path=folder / "map.png")
        browser.close()
