"""Describe one synthetic PDF offline or verify it from the approved worker pod."""

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from uuid import UUID

from sheriff_pipeline.blob_archive import BlobArchive
from sheriff_pipeline.domain import DocumentType
from sheriff_pipeline.settings import ArchiveBackend, Settings
from sheriff_pipeline.storage import archive_key

ACCOUNT = "sheriffsaleingest2026"
CONTAINER = "ingestion"


def synthetic_pdf(run_id: UUID) -> bytes:
    """Build a one-page PDF containing only the public probe identifier."""
    stream = f"BT /F1 10 Tf 10 40 Td (Sheriff archive probe {run_id}) Tj ET".encode()
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Count 1 /Kids [3 0 R] >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 400 80] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        f"<< /Length {len(stream)} >>\nstream\n".encode() + stream + b"\nendstream",
    ]
    pdf = bytearray(b"%PDF-1.4\n")
    offsets: list[int] = []
    for i, obj in enumerate(objects, start=1):
        offsets.append(len(pdf))
        pdf.extend(f"{i} 0 obj\n".encode() + obj + b"\nendobj\n")
    start = len(pdf)
    pdf.extend(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode())
    for offset in offsets:
        pdf.extend(f"{offset:010} 00000 n \n".encode())
    pdf.extend(
        f"trailer\n<< /Root 1 0 R /Size {len(objects) + 1} >>\nstartxref\n{start}\n%%EOF\n".encode()
    )
    return bytes(pdf)


def etag(archive: BlobArchive, key: Path, digest: str) -> str:
    """Observe the service ETag using the adapter's authenticated GET endpoint."""
    value, request_id = archive.head(key, digest)
    print(
        json.dumps(
            {
                "operation": "HEAD",
                "status": 200,
                "request_id": request_id,
                "etag": value,
            }
        ),
        flush=True,
    )
    return value


def main() -> int:
    """Default to a local description. Remote phases require an approved digest."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_id", type=UUID)
    parser.add_argument(
        "--phase", choices=("describe", "create", "duplicate"), default="describe"
    )
    parser.add_argument("--prior-etag")
    args = parser.parse_args()
    data = synthetic_pdf(args.run_id)
    digest = hashlib.sha256(data).hexdigest()
    key = archive_key(digest, DocumentType.UNKNOWN, None)
    print(
        json.dumps(
            {
                "phase": args.phase,
                "run_id": str(args.run_id),
                "account": ACCOUNT,
                "container": CONTAINER,
                "key": key.as_posix(),
                "size": len(data),
                "sha256": digest,
            }
        ),
        flush=True,
    )
    if args.phase == "describe":
        return 0
    if (
        os.environ.get("APPROVED_PROBE_SHA256") != digest
        or os.environ.get("POD_NAMESPACE") != "sheriff-sale"
    ):
        raise ValueError("Unapproved probe target")
    settings = Settings()
    if settings.archive_backend != ArchiveBackend.AZURE or (
        settings.blob_account,
        settings.blob_container,
    ) != (ACCOUNT, CONTAINER):
        raise ValueError("Unexpected archive backend or probe target")
    archive = settings.blob_archive()
    if args.phase == "create":
        try:
            archive.read(key, digest, len(data))
        except FileNotFoundError:
            print("PASS initial GET returned BlobNotFound", flush=True)
        else:
            raise ValueError("Initial key already exists")
    else:
        if not args.prior_etag or etag(archive, key, digest) != args.prior_etag:
            raise ValueError("Object changed before duplicate")
    print("BEGIN archive put and integrity verification", flush=True)
    archive.put(key, data, digest)
    if archive.read(key, digest, len(data)) != data:
        raise ValueError("Readback mismatch")
    observed = etag(archive, key, digest)
    if args.phase == "create":
        return subprocess.run(
            [
                sys.executable,
                "-B",
                __file__,
                str(args.run_id),
                "--phase",
                "duplicate",
                "--prior-etag",
                observed,
            ],
            check=False,
        ).returncode
    if observed != args.prior_etag:
        raise ValueError("Duplicate changed the object")
    print(
        "PASS production-scope create, verified readback and fresh-process duplicate",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        # Never include a token, service response body, environment or traceback.
        status = re.search(r"\(HTTP ([1-5][0-9]{2})\)", str(exc))
        detail = f" HTTP {status[1]}" if status else ""
        print(
            f"FAIL {type(exc).__name__}{detail}; inspect the last completed phase",
            file=sys.stderr,
        )
        sys.exit(1)
