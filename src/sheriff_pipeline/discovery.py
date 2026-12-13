"""Discover public PDF links from the sheriff's page and WordPress media API."""

import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from urllib.parse import unquote, urljoin, urlsplit

import httpx
from bs4 import BeautifulSoup, Tag
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright
from pydantic import BaseModel, TypeAdapter, ValidationError

from sheriff_pipeline.domain import Candidate, DocumentType

SALE_PAGE = "https://sheriffalleghenycounty.com/sheriffs-sales/"
MEDIA_ENDPOINT = "/wp-json/wp/v2/media"
HEADINGS = ("h2", "h3", "h4", "h5", "h6")
MONTH = r"jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?"


class BrowserMode(StrEnum):
    """When rendered HTML should be fetched."""

    AUTO = "auto"
    ALWAYS = "always"
    NEVER = "never"


@dataclass
class Discovery:
    """Successful candidates and recoverable source errors."""

    candidates: dict[str, Candidate] = field(default_factory=dict)
    diagnostics: list[str] = field(default_factory=list)
    archive_available: bool | None = None

    def add(self, candidate: Candidate) -> None:
        """Merge hints and publication metadata for the same URL."""
        url = str(candidate.url)
        previous = self.candidates.get(url)
        if previous is not None:
            if candidate.kind == DocumentType.UNKNOWN:
                candidate.kind = previous.kind
            if candidate.published_at is None:
                candidate.published_at = previous.published_at
        self.candidates[url] = candidate


class MediaTitle(BaseModel):
    """WordPress public title response."""

    rendered: str


class MediaAttachment(BaseModel):
    """Public fields needed for archive discovery."""

    source_url: str
    title: MediaTitle
    slug: str
    date_gmt: datetime | None = None


MEDIA_PAGE = TypeAdapter(list[MediaAttachment])


def classify_label(label: str) -> DocumentType:
    """Identify report categories in a link label or attachment title."""
    label = " ".join(re.sub(r"[_–—-]", " ", label.casefold()).split())
    if re.search(
        r"\b(?:motion|form|packet|instructions?|order|rules|notice of)\b", label
    ):
        return DocumentType.UNKNOWN
    if re.search(r"\b(?:bid\s*lists?|bid\s+results|bidding\s+lists?)\b", label):
        return DocumentType.BID_LISTS
    if re.search(r"\bpostponements?\b|\bpostponed\s+sales?\b", label):
        return DocumentType.POSTPONEMENTS
    if re.search(r"\b(?:sales?\b.*\bresults?|results?\s+of\s+sales?)\b", label) or (
        re.search(rf"\b(?:{MONTH})\b", label) and re.search(r"\bresults?\b", label)
    ):
        return DocumentType.RESULTS
    if re.search(r"\bsales?\s+(?:lists?|listings?)\b", label):
        return DocumentType.LISTINGS
    return DocumentType.UNKNOWN


def official_url(url: str, base: str) -> bool:
    """Accept HTTPS URLs on the county origin used for discovery."""
    target, origin = urlsplit(url), urlsplit(base)
    return (
        target.scheme == origin.scheme == "https"
        and target.hostname == origin.hostname
        and target.port == origin.port
        and target.username is None
        and target.password is None
    )


def _pdf_candidate(href: str, base: str, kind: DocumentType) -> Candidate | None:
    url = urljoin(base, href.strip()).split("#", 1)[0]
    try:
        if official_url(url, base) and unquote(urlsplit(url).path).lower().endswith(
            ".pdf"
        ):
            return Candidate.model_validate({"url": url, "kind": kind})
    except ValueError:
        return None
    return None


def section_candidates(html: str, base: str) -> list[Candidate]:
    """Find PDF links under the sale information heading in static or rendered HTML."""
    soup = BeautifulSoup(html, "html.parser")
    heading_level: int | None = None
    kind = DocumentType.UNKNOWN
    candidates: list[Candidate] = []
    for tag in soup.find_all((*HEADINGS, "a")):
        if heading_level is None:
            if tag.name in HEADINGS and re.fullmatch(
                r"Results\s*&\s*Sale Information", tag.get_text(" ", strip=True), re.I
            ):
                heading_level = int(tag.name[1])
            continue
        if tag.name in HEADINGS:
            if int(tag.name[1]) <= heading_level:
                break
            kind = classify_label(tag.get_text(" ", strip=True))
            continue
        href = tag.get("href")
        if not isinstance(href, str):
            continue
        label = classify_label(tag.get_text(" ", strip=True))
        module = tag.find_parent(class_="et_pb_blurb")
        if isinstance(module, Tag) and (
            module_title := module.select_one(".et_pb_module_header")
        ):
            kind_hint = classify_label(module_title.get_text(" ", strip=True))
        else:
            kind_hint = kind
        candidate = _pdf_candidate(
            href, base, label if label != DocumentType.UNKNOWN else kind_hint
        )
        if candidate is not None:
            candidates.append(candidate)
    return candidates


def _render(page_url: str) -> str:
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            page.goto(page_url, wait_until="domcontentloaded", timeout=30_000)
            page.locator("a[href*='.pdf' i]").first.wait_for(
                state="attached", timeout=10_000
            )
            return page.content()
        finally:
            browser.close()


def _walk_media(client: httpx.Client, base: str, result: Discovery) -> None:
    endpoint = urljoin(base, MEDIA_ENDPOINT)
    page = 1
    while True:
        response = client.get(
            endpoint,
            params={
                "mime_type": "application/pdf",
                "per_page": 100,
                "page": page,
                "_fields": "source_url,title,slug,date_gmt",
            },
        )
        response.raise_for_status()
        for attachment in MEDIA_PAGE.validate_json(response.content):
            title = BeautifulSoup(attachment.title.rendered, "html.parser").get_text(
                " ", strip=True
            )
            kind = classify_label(title)
            if kind == DocumentType.UNKNOWN:
                kind = classify_label(attachment.slug)
            if kind == DocumentType.UNKNOWN:
                continue
            candidate = _pdf_candidate(attachment.source_url, base, kind)
            if candidate is None:
                continue
            if attachment.date_gmt is not None:
                candidate.published_at = attachment.date_gmt.replace(tzinfo=UTC)
            result.add(candidate)
        if page >= int(response.headers.get("X-WP-TotalPages", "1")):
            return
        page += 1


def discover(
    client: httpx.Client,
    page_url: str = SALE_PAGE,
    *,
    browser: BrowserMode = BrowserMode.AUTO,
    historical: bool = False,
) -> Discovery:
    """Discover current reports and optionally enumerate the public media archive."""
    result = Discovery()
    try:
        response = client.get(page_url)
        response.raise_for_status()
        for candidate in section_candidates(response.text, page_url):
            result.add(candidate)
    except httpx.HTTPError as exc:
        result.diagnostics.append(f"Sale page: {exc}")

    if browser == BrowserMode.ALWAYS or (
        browser == BrowserMode.AUTO and not result.candidates
    ):
        try:
            for candidate in section_candidates(_render(page_url), page_url):
                result.add(candidate)
        except PlaywrightError as exc:
            result.diagnostics.append(f"Chromium discovery: {exc}")

    if historical:
        try:
            _walk_media(client, page_url, result)
            result.archive_available = True
        except (httpx.HTTPError, ValidationError, ValueError) as exc:
            result.archive_available = False
            result.diagnostics.append(f"WordPress media archive unavailable: {exc}")
    if not result.candidates:
        result.diagnostics.append("No public sale report PDF links were discovered.")
    return result
