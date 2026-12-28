"""Generate the private, disposable Linux parity fixture outside the model bundle."""

import csv
import json
from decimal import Decimal
from pathlib import Path

from .bundle import ROOT, Scorer, sha
from .prepare import inputs
from .worker import Result


def main() -> None:
    """Project reviewed inputs and hash the independent reference predictions."""
    home = Path("data/avm/release54")
    target = home / "parity"
    target.mkdir(exist_ok=True)
    Scorer(home / "inference.zip").smoke()
    (target / "inference.zip").write_bytes((home / "inference.zip").read_bytes())
    subjects, sales = inputs(target)
    (target / "subjects").write_bytes(subjects)
    (target / "sales").write_bytes(sales)
    reference = ROOT / "shadow.csv"
    if (
        sha(reference.read_bytes())
        != "004dd1bddf088933ecd92cd51e791efd7504f5f74895736c8bf61cd0f13ff899"
    ):
        raise ValueError("Unexpected reference")
    with reference.open(newline="", encoding="utf8") as stream:
        rows = [
            Result(
                id=int(r["property_id"]),
                point=Decimal(r["estimate"]) if r["estimate"] else None,
                lo=Decimal(r["lower"]) if r["lower"] else None,
                hi=Decimal(r["upper"]) if r["upper"] else None,
                reason=r["reason"] or None,
                quality=r["evidence"],
                n=int(r["comp_count"]) if r["comp_count"] else None,
            )
            for r in csv.DictReader(stream)
        ]
    digest = sha(
        json.dumps(
            [r.model_dump(mode="json") for r in sorted(rows, key=lambda x: x.id)],
            sort_keys=True,
        ).encode()
    )
    (target / "reference.sha").write_text(digest)


if __name__ == "__main__":
    main()
