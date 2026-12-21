"""Check the official advertisement before offering its link on a property report."""

from urllib.parse import urljoin

import httpx

from .research import official_document_url


def available_advertisement(url: str, client: httpx.Client) -> str | None:
    """Return a verified PDF URL, following only redirects to approved sheriff files."""
    candidate = official_document_url(url)
    try:
        for _ in range(4):
            if candidate is None:
                break
            with client.stream(
                "GET",
                candidate,
                headers={"Range": "bytes=0-7", "Accept-Encoding": "identity"},
                follow_redirects=False,
            ) as response:
                if response.has_redirect_location:
                    candidate = official_document_url(
                        urljoin(candidate, response.headers["location"])
                    )
                    continue
                if (
                    response.status_code in (200, 206)
                    and next(response.iter_bytes(5), b"") == b"%PDF-"
                ):
                    return candidate
                break
    except httpx.HTTPError:
        pass
    return None
