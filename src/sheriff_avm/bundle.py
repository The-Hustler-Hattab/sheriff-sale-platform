"""Immutable CPU inference package and create-only Azure transfer."""

import argparse
import hashlib
import json
import os
from datetime import date
from decimal import Decimal
from importlib import import_module
from pathlib import Path
from typing import Literal, Protocol
from zipfile import ZipFile, ZipInfo

import httpx
import numpy as np
from numpy.typing import NDArray
from pydantic import BaseModel

VERSION = "allegheny_residential_xgb_v1_bf6fcc73dfaa_105650729aa6"
REGISTRY = "a53213c5d0ecf091d12d97cc63829069c00894a75a7609bc363ecdbdfdf76177"
ROOT = Path("data/avm/thorough-v2")
FILES = ("point.ubj", "q80-0.ubj", "q80-1.ubj")
BLOB = f"https://sheriffsaleingest2026.blob.core.windows.net/models/allegheny-residential/{VERSION}/inference.zip"
PIN = "87d3961adc2eddee5df9aa4ed15a4292f9a6559d09cc3e851ea3a27f30537840"
type Matrix = NDArray[np.float64]


class Schema(BaseModel):
    """Only training-free parameters needed by the scorer."""

    version: str
    features: list[str]
    levels: dict[str, dict[str, int]]
    smear: float
    area: tuple[int, int]
    training_end: date
    method: Literal["quantile"]
    basis: Literal["nominal USD"]
    support: list[int]
    errors: list[float]
    median_error: float


def sha(data: bytes) -> str:
    """Return a hex SHA-256."""
    return hashlib.sha256(data).hexdigest()


def encode(data: object) -> bytes:
    """Canonical UTF-8 JSON."""
    return json.dumps(
        data, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode()


def package(path: Path) -> None:
    """Emit deterministic allowlisted files only from the reviewed registry."""
    registry = (ROOT / "registry.json").read_bytes()
    if sha(registry) != REGISTRY:
        raise ValueError("Unexpected registry")
    hashes = json.loads(registry)

    def checked(name: str) -> bytes:
        data = (ROOT / name).read_bytes()
        if sha(data) != hashes[name]:
            raise ValueError(name)
        return data

    frozen = json.loads(checked("frozen.json"))
    validation = json.loads(checked("validation.json"))
    cfg = Schema.model_validate(
        {
            **frozen,
            "version": VERSION,
            "support": validation["support"],
            "errors": [x["mdape"] for x in validation["errors"]],
            "median_error": validation["median_error"],
        }
    )
    files = {name: checked(name) for name in FILES}
    files["manifest.json"] = encode(cfg.model_dump(mode="json"))
    files["checksums.json"] = encode({k: sha(v) for k, v in files.items()})
    path.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(path, "x") as z:
        for name, data in files.items():
            entry = ZipInfo(name)
            entry.create_system = 3
            z.writestr(entry, data)


class Tree(Protocol):
    """Narrow native XGBoost interface."""

    def load_model(self, data: bytearray) -> None: ...
    def predict(self, matrix: object) -> object: ...


class Scorer:
    """Load verified model bytes without filesystem extraction."""

    schema: Schema
    trees: list[Tree]

    def __init__(self, path: Path) -> None:
        if path.stat().st_size > 32_000_000 or sha(path.read_bytes()) != PIN:
            raise ValueError("Package hash mismatch")
        self.trees = []
        with ZipFile(path) as z:
            hashes = json.loads(z.read("checksums.json"))
            for name in (*FILES, "manifest.json"):
                if sha(z.read(name)) != hashes[name]:
                    raise ValueError(name)
            self.schema = Schema.model_validate_json(z.read("manifest.json"))
            if self.schema.version != VERSION:
                raise ValueError("Wrong model")
            for name in FILES:
                tree: Tree = import_module("xgboost").Booster(params={"nthread": 1})
                tree.load_model(bytearray(z.read(name)))
                self.trees.append(tree)

    def predict(self, x: Matrix) -> Matrix:
        """Return point and enclosing 80 quantiles using Phase 5 rounding."""
        s = self.schema
        matrix = import_module("xgboost").DMatrix(
            x,
            feature_names=s.features,
            feature_types=["c" if k in s.levels else "q" for k in s.features],
            nthread=1,
        )
        p, lower, upper = [
            np.exp(np.asarray(t.predict(matrix), dtype=float)) for t in self.trees
        ]
        p = np.round(p * s.smear, 2)
        result = np.column_stack(
            (
                p,
                np.maximum(0.01, np.round(np.minimum(p, lower), 2)),
                np.round(np.maximum(p, upper), 2),
            )
        )
        if (
            not np.isfinite(result).all()
            or np.any(p <= 0)
            or np.any(result[:, 1] >= result[:, 2])
        ):
            raise ValueError("Invalid predictions")
        return result

    def smoke(self) -> list[str]:
        """Score a synthetic missing-value probe, never a property record."""
        result = [
            str(Decimal(str(v)))
            for v in self.predict(np.full((1, len(self.schema.features)), np.nan))[0]
        ]
        if result != ["379630.52", "90886.95", "493244.31"]:
            raise ValueError("Unexpected inference probe")
        return result


def transfer(path: Path, upload: bool) -> None:
    """Use a blob-scoped SAS. Do not propagate transport exception URLs."""
    key = "AVM_CREATE_SAS" if upload else "AVM_READ_SAS"
    token = os.environ.get(key, "").lstrip("?")
    if not token:
        raise ValueError("Missing " + key)
    try:
        if upload:
            Scorer(path).smoke()
            response = httpx.put(
                BLOB + "?" + token,
                content=path.read_bytes(),
                headers={
                    "If-None-Match": "*",
                    "x-ms-blob-type": "BlockBlob",
                    "x-ms-version": "2023-11-03",
                },
                timeout=90,
            )
            if response.status_code != 201:
                raise ValueError(f"Create failed {response.status_code}")
        else:
            with httpx.stream("GET", BLOB + "?" + token, timeout=90) as r:
                if r.status_code != 200:
                    raise ValueError(f"Download failed {r.status_code}")
                with path.open("xb") as out:
                    for chunk in r.iter_bytes():
                        if out.tell() + len(chunk) > 32000000:
                            raise ValueError("Oversized bundle")
                        out.write(chunk)
            Scorer(path).smoke()
    except httpx.HTTPError:
        raise RuntimeError("Azure transport failed") from None


def main() -> None:
    """Operator CLI, no implicit uploads."""
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["package", "verify", "upload", "download"])
    parser.add_argument("path", type=Path)
    parser.add_argument("--version", choices=[VERSION], required=True)
    parser.add_argument("--approve-upload", action="store_true")
    args = parser.parse_args()
    if args.action == "package":
        package(args.path)
    if args.action == "upload" and not args.approve_upload:
        parser.error("Upload approval required")
    if args.action in ("upload", "download"):
        transfer(args.path, args.action == "upload")
    print(
        json.dumps(
            dict(
                version=VERSION,
                digest=sha(args.path.read_bytes()),
                probe=Scorer(args.path).smoke(),
            )
        )
    )


if __name__ == "__main__":
    main()
