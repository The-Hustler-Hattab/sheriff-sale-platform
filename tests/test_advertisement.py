"""Regression coverage for missing and soft-404 advertisement URLs."""

import httpx
import pytest

from sheriff_public.documents import available_advertisement


@pytest.mark.parametrize(
    ("status", "payload", "visible"),
    [
        (200, b"%PDF-1.7", True),
        (206, b"%PDF-1.4", True),
        (200, b"<html>No Results Found</html>", False),
        (404, b"Not found", False),
    ],
)
def test_advertisement(status: int, payload: bytes, visible: bool) -> None:
    """Only successful responses containing PDF bytes expose the advertisement."""
    url = "https://sheriffalleghenycounty.com/wp-content/uploads/example.pdf"
    with httpx.Client(
        transport=httpx.MockTransport(
            lambda req: httpx.Response(status, content=payload)
        )
    ) as client:
        assert available_advertisement(url, client) == (url if visible else None)
