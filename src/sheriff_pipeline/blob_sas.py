"""Send container SAS requests over direct TLS without putting signed URLs in HTTPX logs."""

import http.client
import os
import re
from collections.abc import Iterator
from datetime import UTC, datetime
from random import uniform
from time import sleep
from urllib.parse import parse_qsl

import httpx


def _credential(account: str, minimum_seconds: int = 0) -> tuple[str, datetime]:
    """Validate the supported explicit SAS profile and preserve its wire encoding."""
    value = os.environ.get("AZURE_STORAGE_CONNECTION_STRING", "")
    if not value:
        raise OSError("Missing Azure Secret key AZURE_STORAGE_CONNECTION_STRING")
    try:
        if len(value) > 16384 or not re.fullmatch(r"[!-~]+", value):
            raise ValueError
        fields = dict(pair.split("=", 1) for pair in value.removesuffix(";").split(";"))
        if value.removesuffix(";").count(";") != 1 or fields.keys() != {
            "BlobEndpoint",
            "SharedAccessSignature",
        }:
            raise ValueError
        if (
            fields["BlobEndpoint"].removesuffix("/")
            != f"https://{account}.blob.core.windows.net"
        ):
            raise OSError("invalid archive SAS storage account or HTTPS endpoint")
        query = fields["SharedAccessSignature"]
        if re.search(r"[?#]|%(?![0-9A-Fa-f]{2})", query):
            raise ValueError
        pairs = parse_qsl(
            query, strict_parsing=True, keep_blank_values=True, max_num_fields=32
        )
        sas = dict(pairs)
        allowed = {
            "sv",
            "sr",
            "sp",
            "st",
            "se",
            "spr",
            "sig",
            "sip",
            "skoid",
            "sktid",
            "skt",
            "ske",
            "sks",
            "skv",
        }
        if (sas.get("sr"), sas.get("sp"), sas.get("spr")) != ("c", "rc", "https"):
            raise OSError(
                "invalid archive SAS scope, permissions or protocol: require sr=c sp=rc spr=https"
            )
        if (
            len(sas) != len(pairs)
            or not sas.keys() <= allowed
            or not all(v.isascii() and v.isprintable() and v for v in sas.values())
            or (sas["sr"], sas["sp"], sas["spr"]) != ("c", "rc", "https")
            or not sas["sig"]
            or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", sas["sv"])
            or sas["sv"] < "2023-11-03"
        ):
            raise ValueError
        now = datetime.now(UTC)
        end = datetime.fromisoformat(sas["se"])
        if end.tzinfo is None:
            raise ValueError
        if "ske" in sas:
            key_end = datetime.fromisoformat(sas["ske"])
            if key_end.tzinfo is None:
                raise ValueError
            end = min(end, key_end)
        if end <= now:
            raise OSError("invalid archive SAS: expired")
        if (end - now).total_seconds() < minimum_seconds:
            raise OSError("invalid archive SAS: insufficient remaining validity")
        if "st" in sas:
            start = datetime.fromisoformat(sas["st"])
            if start.tzinfo is not None and now < start:
                raise OSError("invalid archive SAS: not yet valid")
            if start.tzinfo is None:
                raise ValueError
        return query, end
    except (KeyError, ValueError):
        raise OSError(
            "Missing, invalid or inactive archive SAS connection string"
        ) from None


def credential_health(account: str, minimum_seconds: int = 0) -> dict[str, str | int]:
    """Describe effective SAS validity without returning signed fields."""
    _, end = _credential(account, minimum_seconds)
    seconds = int((end - datetime.now(UTC)).total_seconds())
    health = next(
        (f"below_{days}d" for days in (1, 7, 14, 30) if seconds < days * 86400),
        "healthy",
    )
    return {
        "auth_mode": "sas-connection-string",
        "expires_at": end.isoformat(),
        "remaining_seconds": seconds,
        "health": health,
    }


class _Body(httpx.SyncByteStream):
    def __init__(
        self,
        connection: http.client.HTTPSConnection,
        response: http.client.HTTPResponse,
    ) -> None:
        self.connection: http.client.HTTPSConnection = connection
        self.response: http.client.HTTPResponse = response

    def __iter__(self) -> Iterator[bytes]:
        try:
            while chunk := self.response.read(65536):
                yield chunk
        except (http.client.HTTPException, OSError, ValueError):
            raise OSError("Archive SAS response interrupted") from None

    def close(self) -> None:
        try:
            self.response.close()
        finally:
            self.connection.close()


class SasTransport(httpx.BaseTransport):
    """Sign only the direct TLS request. HTTPX sees an unsigned URL and safe metadata."""

    def __init__(self, account: str) -> None:
        self.account: str = account
        self.retries: int = 0

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        """Issue one non-redirecting request to the configured account."""
        for attempt in range(3):
            try:
                response = self._request(request)
            except ConnectionError:
                if attempt == 2 or request.method == "PUT":
                    raise
            else:
                if (
                    response.status_code not in (429, 500, 502, 503, 504)
                    or attempt == 2
                    or request.method == "PUT"
                ):
                    return response
                response.close()
            self.retries += 1
            sleep(2**attempt + uniform(0, 0.25))
        raise OSError("Archive retries exhausted")

    def _request(self, request: httpx.Request) -> httpx.Response:
        host = f"{self.account}.blob.core.windows.net"
        if (
            request.url.host != host
            or request.url.scheme != "https"
            or request.url.query
        ):
            raise OSError("Unexpected SAS destination")
        query, _ = _credential(self.account)
        connection = http.client.HTTPSConnection(host, timeout=60)
        connection.set_debuglevel(0)
        try:
            connection.request(
                request.method,
                request.url.raw_path.decode("ascii")
                + "?"
                + query
                + "&api-version="
                + request.headers["x-ms-version"],
                body=request.read() if request.method == "PUT" else None,
                headers=dict(request.headers),
            )
            response = connection.getresponse()
            # Neither redirects, service error bodies nor arbitrary metadata go to logs.
            headers: dict[str, str] = {}
            for name, pattern in {
                "etag": r'"?(?:0x)?[a-fA-F0-9]+"?',
                "x-ms-request-id": r"[0-9a-fA-F-]{36}",
                "x-ms-error-code": r"[A-Za-z]{1,80}",
                "content-length": r"[0-9]{1,20}",
                "content-encoding": r"[a-zA-Z0-9-]{1,32}",
            }.items():
                value = response.getheader(name)
                if value is not None and re.fullmatch(pattern, value):
                    headers[name] = value
                elif value is not None:
                    raise ValueError
            if request.method != "GET" or response.status != 200:
                response.close()
                connection.close()
                return httpx.Response(response.status, headers=headers)
            return httpx.Response(
                response.status, headers=headers, stream=_Body(connection, response)
            )
        except (http.client.HTTPException, OSError, ValueError):
            connection.close()
            raise ConnectionError("Archive SAS transport failure") from None
