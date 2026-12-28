"""Opt-in end-to-end verification against the December 2026 development snapshot."""

import csv
import os
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

import httpx
import pytest
from openpyxl import load_workbook
from playwright.sync_api import expect, sync_playwright

from sheriff_public.models import Detail, Page


@pytest.mark.skipif(
    not os.getenv("VALUATION_PREVIEW_URL"),
    reason="Requires the real local development preview",
)
def test_browser_downloads(tmp_path: Path) -> None:
    """Reopen both downloads and reconcile the displayed filters, order and point."""
    root = os.environ["VALUATION_PREVIEW_URL"].rstrip("/")
    destination = Path(os.getenv("VALUATION_SAMPLE_DIR", str(tmp_path)))
    destination.mkdir(parents=True, exist_ok=True)
    with (
        httpx.Client(base_url=root, timeout=45) as client,
        sync_playwright() as playwright,
    ):
        browser = playwright.chromium.launch(
            channel="msedge",
            args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader"],
        )
        page = browser.new_page(
            viewport={"width": 1440, "height": 940}, accept_downloads=True
        )
        page.goto(root + "/sheriff-sales")
        expect(page.get_by_label("Auction month")).to_be_enabled()
        card = page.locator("#record-1")
        detail = Detail.model_validate(client.get("/api/v1/listings/1").json())
        assert detail.estimate and detail.lower_bound and detail.upper_bound
        avm = os.getenv("AVM_BROWSER") == "1"
        expect(card).to_contain_text(f"${detail.estimate:,.0f}" if avm else "$371,000")
        if avm:
            expect(card).to_contain_text(detail.model_version or "missing model")
            page.screenshot(path=destination / "desktop.png")
        card.get_by_role("link", name="6 Michigan Rd", exact=True).click()
        section = page.locator(".value-box")
        expect(section).to_contain_text(
            "Experimental model-derived range" if avm else "Historical error range"
        )
        expect(section).to_contain_text(
            f"${detail.lower_bound:,.0f}" if avm else "$101,629"
        )
        section.scroll_into_view_if_needed()
        section.screenshot(path=str(destination / "supported-benchmark.png"))
        missing = Detail.model_validate(client.get("/api/v1/listings/35").json())
        assert missing.estimate is None and missing.estimate_reason == (
            "invalid_area" if avm else "missing_living_area"
        )
        page.goto(root + "/listing/35")
        expect(page.locator(".value-box")).to_contain_text("finished living area")
        page.goto(root + "/sheriff-sales")
        page.get_by_label("Auction month").select_option("2026-12")
        page.get_by_label("Minimum bedrooms").select_option("3")
        page.get_by_role("button", name="More filters").click()
        page.get_by_role("group", name="Market estimate ($)", exact=True).get_by_label(
            "Minimum"
        ).fill("250000")
        page.get_by_label("Historical range").select_option("true")
        page.get_by_role("button", name="Apply filters").click()
        page.get_by_label("Sort results").select_option("estimate")
        page.wait_for_url("**/*sort=estimate*")
        params = dict(parse_qsl(urlsplit(page.url).query))
        assert (
            params["month"] == "2026-12"
            and params["valueMin"] == "250000"
            and params["bedsMin"] == "3"
        )
        search = Page.model_validate(
            client.get("/api/v1/listings", params=params).json()
        )
        assert search.total > 0
        ids = [str(r.listing_id) for r in search.items]
        expect(page.locator(".property-card").first).to_have_attribute(
            "id", "record-" + ids[0]
        )
        page.get_by_role("checkbox").first.check()
        page.get_by_role("button", name="Download results").click()
        dialog = page.get_by_role("dialog", name="Download property data")
        expect(dialog).to_contain_text(str(search.total) + " matching records")
        dialog.screenshot(path=str(destination / "download-dialog.png"))
        for fmt in ["xlsx", "csv"]:
            dialog.get_by_label("File format").select_option(fmt)
            with page.expect_download(timeout=60000) as transfer:
                dialog.get_by_role(
                    "button", name="Download " + fmt.upper(), exact=True
                ).click()
            path = destination / ("december-filtered." + fmt)
            transfer.value.save_as(str(path))
            if fmt == "xlsx":
                book = load_workbook(path)
                rows = list(book["Properties"].values)
                headers = list(rows[0])
                assert len(rows) - 1 == search.total
                assert [r[0] for r in rows[1 : 1 + len(ids)]] == ids
                assert rows[1][headers.index("Experimental market benchmark")] == float(
                    search.items[0].estimate or 0
                )
                assert isinstance(rows[1][headers.index("Verified county PARID")], str)
                assert isinstance(rows[1][headers.index("ZIP code")], str)
                book.close()
            else:
                with path.open(encoding="utf-8-sig", newline="") as handle:
                    lines = list(csv.DictReader(handle))
                assert len(lines) == search.total
                assert [r["Listing ID"] for r in lines[: len(ids)]] == ids
        dialog.get_by_label("Include").select_option("selected")
        with page.expect_download() as transfer:
            dialog.get_by_role("button", name="Download CSV", exact=True).click()
        one = tmp_path / "selected.csv"
        transfer.value.save_as(str(one))
        with one.open(encoding="utf-8-sig", newline="") as handle:
            assert [r["Listing ID"] for r in csv.DictReader(handle)] == ids[:1]
        dialog.get_by_role("button", name="Cancel").click()
        assert dict(parse_qsl(urlsplit(page.url).query)) == params
        browser.close()
