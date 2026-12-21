"""Real snapshot browser and export verification, enabled through RESEARCH_PREVIEW_URL."""

import csv
import os
from pathlib import Path
from urllib.parse import urlsplit

import httpx
import pytest
from openpyxl import load_workbook
from playwright.sync_api import expect, sync_playwright

from sheriff_public.models import ResearchDetail


@pytest.mark.skipif(
    not os.getenv("RESEARCH_PREVIEW_URL"),
    reason="Requires the loopback research publication",
)
def test_real_research_workflow(tmp_path: Path) -> None:
    """Verify SSR, copy/share, mobile layout, selection state and native workbook URLs."""
    origin = os.environ["RESEARCH_PREVIEW_URL"]
    folder = Path(os.getenv("RESEARCH_SAMPLE_DIR", str(tmp_path)))
    folder.mkdir(parents=True, exist_ok=True)
    with (
        httpx.Client(base_url=origin, timeout=60) as api,
        sync_playwright() as playwright,
    ):
        record = ResearchDetail.model_validate(api.get("/api/v1/listings/1").json())
        assert record.research_address == "6 MICHIGAN RD, PITTSBURGH, PA 15235"
        assert record.research_parcel_id == "0230K00012000000"
        assert "Property research" in api.get("/listing/1").text
        browser = playwright.chromium.launch(
            channel="msedge",
            args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader"],
        )
        context = browser.new_context(
            viewport={"width": 1440, "height": 960},
            permissions=["clipboard-read", "clipboard-write"],
        )
        page = context.new_page()
        contacts: list[str] = []
        page.on("request", lambda req: contacts.append(req.url))
        page.goto(origin + "/listing/1")
        research = page.get_by_role("region", name="Property research")
        for link in record.research_links:
            if link.url:
                button = research.get_by_role("link", name=link.label, exact=False)
                expect(button).to_have_attribute("href", link.url)
                expect(button).to_have_attribute("rel", "noopener noreferrer external")
        research.screenshot(path=str(folder / "research-desktop.png"))
        page.set_viewport_size({"width": 390, "height": 844})
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
        research.screenshot(path=str(folder / "research-mobile.png"))
        page.set_viewport_size({"width": 1440, "height": 960})
        research.get_by_role("button", name="Copy parcel ID").click()
        expect(research).to_contain_text("Parcel ID copied")
        assert (
            page.evaluate("navigator.clipboard.readText()") == record.research_parcel_id
        )
        research.get_by_role("button", name="Copy address").click()
        assert (
            page.evaluate("navigator.clipboard.readText()") == record.research_address
        )
        page.evaluate(
            "Object.defineProperty(navigator,'share',{configurable:true,value:async data=>{window.sharedProperty=data.url}})"
        )
        research.get_by_role("button", name="Share property").click()
        assert page.evaluate("window.sharedProperty") == origin + "/listing/1"
        assert not any(
            urlsplit(u).hostname
            in {
                "www.zillow.com",
                "www.redfin.com",
                "www.google.com",
                "realestate.alleghenycounty.us",
            }
            for u in contacts
        )
        page.set_viewport_size({"width": 1440, "height": 960})
        page.goto(origin + "/sheriff-sales?month=2027-01&bedsMin=2")
        entry = page.locator("#record-1")
        page.get_by_role("checkbox").first.check()
        url = page.url
        entry.get_by_role("button", name="Research tools").focus()
        page.keyboard.press("Enter")
        expect(entry.get_by_role("link", name="Street View")).to_be_visible()
        page.keyboard.press("Escape")
        expect(entry.get_by_role("button", name="Research tools")).to_be_focused()
        assert page.url == url and page.get_by_role("checkbox").first.is_checked()
        browser.close()
        samples = {}
        for fmt in ["csv", "xlsx"]:
            response = api.post(
                "/api/v1/listings/export",
                json={"format": fmt, "scope": "selected", "selected": [1, 2]},
            )
            response.raise_for_status()
            path = folder / ("property-research." + fmt)
            path.write_bytes(response.content)
            samples[fmt] = path
        with samples["csv"].open(encoding="utf-8-sig", newline="") as stream:
            lines = list(csv.DictReader(stream))
        assert [r["Listing ID"] for r in lines] == ["1", "2"]
        assert lines[0]["County Property Records URL"].endswith(
            record.research_parcel_id
        )
        assert lines[1]["Street View URL"] == ""
        for provider, name in (
            ("zillow", "Zillow"),
            ("redfin", "Redfin"),
            ("realtor", "Realtor.com"),
            ("homes", "Homes.com"),
        ):
            # Verified provider links can be added or retired between publications.
            link = next(
                item for item in record.research_links if item.provider == provider
            )
            assert lines[0][name + " link type"] == link.link_type.value
            assert lines[0][name + " URL"] == link.url
            assert lines[1][name + " link type"] == "address_search"
            assert lines[1][name + " URL"].startswith("https://www.google.com/search?")
        book = load_workbook(samples["xlsx"])
        sheet = book["Properties"]
        headers = [c.value for c in sheet[1]]
        for name in [
            "Zillow URL",
            "County Property Records URL",
            "Street View URL",
            "FEMA Flood Map URL",
        ]:
            cell = sheet.cell(2, headers.index(name) + 1)
            assert (
                cell.hyperlink
                and cell.hyperlink.target == lines[0][name]
                and cell.data_type == "s"
            )
        assert sheet.cell(3, headers.index("Street View URL") + 1).value is None
        lookup = sheet.cell(3, headers.index("Zillow URL") + 1)
        assert lookup.hyperlink and lookup.hyperlink.target == lines[1]["Zillow URL"]
        book.close()
