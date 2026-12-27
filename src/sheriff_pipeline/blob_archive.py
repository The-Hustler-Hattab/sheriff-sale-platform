"""Create-only Azure Block Blob storage with explicit authentication."""

import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email.utils import format_datetime
from pathlib import Path
from time import monotonic
from uuid import UUID

import httpx
from pydantic import BaseModel, Field, SecretStr, ValidationError

from sheriff_pipeline.blob_sas import SasTransport
from sheriff_pipeline.domain import DocumentType
from sheriff_pipeline.storage import MAX_PDF_BYTES, verify_bytes


class _AccessToken(BaseModel):
    access_token: SecretStr = Field(min_length=1)
    expires_in: int = Field(gt=0)


@dataclass(frozen=True)
class AccessTokenFile:
    """Read one raw bearer token per request, including the verification GET."""

    path: Path

    def token(self, client: httpx.Client) -> SecretStr:
        """Read a bounded ASCII bearer value without echoing malformed input."""
        try:
            with self.path.open("rb") as source:
                raw = source.read(65537)
        except OSError:
            raise OSError("Archive access-token file unavailable") from None
        value = raw.removesuffix(b"\n").removesuffix(b"\r")
        if len(raw) > 65536 or not re.fullmatch(rb"[A-Za-z0-9._~+/-]+=*", value):
            raise OSError("Invalid archive access-token file")
        return SecretStr(value.decode("ascii"))


@dataclass
class FederatedIdentity:
    """Acquire Azure Storage access tokens from a projected workload identity."""

    tenant: UUID
    client_id: UUID
    assertion_file: Path
    _token: SecretStr | None = field(default=None, init=False, repr=False)
    _refresh_at: float = field(default=0, init=False, repr=False)

    def token(self, client: httpx.Client) -> SecretStr:
        """Exchange the projected assertion and cache the expiring access token."""
        if self._token is None or monotonic() >= self._refresh_at:
            try:
                assertion = self.assertion_file.read_text(encoding="ascii").strip()
            except (OSError, UnicodeError):
                raise OSError("Archive workload assertion unavailable") from None
            response = client.post(
                f"https://login.microsoftonline.com/{self.tenant}/oauth2/v2.0/token",
                data={
                    "grant_type": "client_credentials",
                    "client_id": str(self.client_id),
                    "scope": "https://storage.azure.com/.default",
                    "client_assertion_type": "urn:ietf:params:oauth:client-assertion-type:jwt-bearer",
                    "client_assertion": assertion,
                },
            )
            if response.status_code != 200:
                raise OSError(
                    f"Archive token exchange failed (HTTP {response.status_code})"
                )
            try:
                token = _AccessToken.model_validate_json(response.content)
            except ValidationError:
                raise OSError("Invalid archive token response") from None
            self._token = token.access_token
            self._refresh_at = monotonic() + max(0, token.expires_in - 60)
        return self._token


@dataclass
class BlobArchive:
    """Store portable PDF keys in one private Azure public-cloud container."""

    account: str
    container: str
    auth: FederatedIdentity | AccessTokenFile | SasTransport = field(repr=False)
    transport: httpx.BaseTransport | None = field(default=None, repr=False)

    requests: int = field(default=0, init=False)
    objects_uploaded: int = field(default=0, init=False)
    objects_reused: int = field(default=0, init=False)
    objects_downloaded: int = field(default=0, init=False)
    bytes_uploaded: int = field(default=0, init=False)
    bytes_downloaded: int = field(default=0, init=False)
    verification_failures: int = field(default=0, init=False)
    authentication_failures: int = field(default=0, init=False)
    verified_etag: str | None = field(default=None, init=False)
    verified_key: Path | None = field(default=None, init=False)

    def __post_init__(self) -> None:
        if not re.fullmatch(r"[a-z0-9]{3,24}", self.account) or not (
            re.fullmatch(r"[a-z0-9][a-z0-9-]{1,61}[a-z0-9]", self.container)
            and "--" not in self.container
        ):
            raise ValueError("Invalid Azure archive account or container")

    def object_uri(self, key: Path, digest: str) -> str:
        """Return the unsigned URI of an allowed immutable object."""
        if not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise ValueError("Invalid SHA-256")
        name = key.as_posix().replace(chr(92), "/")
        parts = name.split("/")
        if re.fullmatch(
            r"reports/sheriff-sync/\d{4}/\d{2}/\d{2}/[0-9a-f-]{36}\.json", name
        ) or re.fullmatch(
            r"probes/sheriff-sync/[0-9a-f-]{36}/" + re.escape(digest) + r"\.pdf", name
        ):
            return (
                f"https://{self.account}.blob.core.windows.net/{self.container}/{name}"
            )
        if not (
            re.fullmatch(r"[0-9a-f]{64}", digest)
            and parts[:2] == ["raw", "sheriff-sales"]
            and (
                parts[2:-2] == ["_undated"]
                or re.fullmatch(r"[0-9]{4}/(?:0[1-9]|1[0-2])", "/".join(parts[2:-2]))
            )
            and parts[-2] in set(DocumentType)
            and parts[-1] == f"{digest}.pdf"
        ):
            raise ValueError("Blob key must be a content-addressed sheriff PDF path")
        return f"https://{self.account}.blob.core.windows.net/{self.container}/{name}"

    def _headers(self, client: httpx.Client) -> dict[str, str]:
        self.requests += 1
        headers = {
            "x-ms-version": "2023-11-03",
            "x-ms-date": format_datetime(datetime.now(UTC), usegmt=True),
            "Accept-Encoding": "identity",
        }

        if not isinstance(self.auth, SasTransport):
            headers["Authorization"] = (
                f"Bearer {self.auth.token(client).get_secret_value()}"
            )
        return headers

    def _client(self) -> httpx.Client:
        transport = self.auth if isinstance(self.auth, SasTransport) else self.transport
        return httpx.Client(transport=transport, timeout=60)

    def head(self, key: Path, digest: str) -> tuple[str, str | None]:
        """Get a known blob's ETag and service request ID for probe evidence."""
        url = self.object_uri(key, digest)
        try:
            with self._client() as client:
                response = client.head(url, headers=self._headers(client))
        except httpx.HTTPError:
            raise OSError("Archive metadata transport failure") from None
        self._check_status(response)
        if response.status_code != 200:
            raise OSError(f"Archive metadata failed (HTTP {response.status_code})")
        etag = response.headers.get("etag")
        if not isinstance(etag, str) or not etag:
            raise ValueError("Missing archive ETag")
        return etag, response.headers.get("x-ms-request-id")

    def _check_status(self, response: httpx.Response) -> None:
        if response.status_code in (401, 403):
            self.authentication_failures += 1
            raise OSError(
                f"Archive authorization denied (HTTP {response.status_code}). Check signed container and permissions"
            )
        if response.status_code == 404:
            if response.headers.get("x-ms-error-code") == "BlobNotFound":
                raise FileNotFoundError("Archive blob is missing")
            if response.headers.get("x-ms-error-code") == "ContainerNotFound":
                raise OSError("Archive container does not exist")

    def read(self, key: Path, digest: str, size: int) -> bytes:
        """Stream bounded original bytes and compare both database integrity fields."""
        url = self.object_uri(key, digest)
        if not 0 <= size <= MAX_PDF_BYTES:
            raise ValueError("Invalid tracked PDF size")
        try:
            with (
                self._client() as client,
                client.stream("GET", url, headers=self._headers(client)) as response,
            ):
                self._check_status(response)
                if response.status_code != 200:
                    raise OSError(f"Archive read failed (HTTP {response.status_code})")
                length = response.headers.get("content-length")
                if (length is not None and int(length) != size) or response.headers.get(
                    "content-encoding", "identity"
                ) != "identity":
                    self.verification_failures += 1
                    raise ValueError("Stored PDF size or encoding mismatch")
                data = bytearray()
                for chunk in response.iter_bytes(chunk_size=65536):
                    if len(data) + len(chunk) > size:
                        self.verification_failures += 1
                        raise ValueError("Stored PDF exceeds expected size")
                    data.extend(chunk)
                self.objects_downloaded += 1
                self.bytes_downloaded += len(data)
                try:
                    verified = verify_bytes(bytes(data), digest, size)
                except ValueError:
                    self.verification_failures += 1
                    raise
                self.verified_etag = response.headers.get("etag")
                self.verified_key = key
                return verified
        except httpx.HTTPError:
            raise OSError("Archive read transport failure") from None

    def put(self, key: Path, data: bytes, digest: str) -> None:
        """Create conditionally; verify the stored bytes after success or a race."""
        url = self.object_uri(key, digest)
        verify_bytes(data, digest, len(data))
        if isinstance(self.auth, SasTransport):
            # Create-only SAS can be denied a PUT on an existing name.
            try:
                self.read(key, digest, len(data))
            except FileNotFoundError:
                pass
            else:
                self.objects_reused += 1
                return
        try:
            with self._client() as client:
                headers = self._headers(client)
                headers.update(
                    {
                        "If-None-Match": "*",
                        "x-ms-blob-type": "BlockBlob",
                        "Content-Type": "application/json"
                        if key.suffix == ".json"
                        else "application/pdf",
                    }
                )
                response = client.put(url, headers=headers, content=data)
                self._check_status(response)
                existing = (
                    response.status_code,
                    response.headers.get("x-ms-error-code"),
                ) in {(409, "BlobAlreadyExists"), (412, "ConditionNotMet")}
                if response.status_code == 201:
                    self.objects_uploaded += 1
                    self.bytes_uploaded += len(data)
                elif existing:
                    self.objects_reused += 1
                if response.status_code != 201 and not existing:
                    raise OSError(
                        f"Archive create failed (HTTP {response.status_code})"
                    )
        except httpx.HTTPError:
            raise OSError("Archive write transport failure") from None
        self.read(key, digest, len(data))
