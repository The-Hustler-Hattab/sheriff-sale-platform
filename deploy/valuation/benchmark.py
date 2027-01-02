"""Offline parity check on a read-only, privately mounted disposable fixture."""

import json
from datetime import date
from pathlib import Path
from time import monotonic

from sheriff_avm.worker import Scorer, container_peak, generate, sha


def main() -> None:
    """Compare all eligible cents and eligibility decisions inside the CPU limit."""
    start = monotonic()
    folder = Path("/fixture")
    model = Scorer(folder / "inference.zip")
    model.smoke()
    rows = generate(folder, model, date(2026, 12, 27), [])
    result = sorted([r.model_dump(mode="json") for r in rows], key=lambda r: r["id"])
    if (
        sha(json.dumps(result, sort_keys=True).encode())
        != (folder / "reference.sha").read_text()
    ):
        raise ValueError("Windows/Linux output mismatch")
    peak = container_peak()
    if not peak:
        raise RuntimeError("Parity matched but the cgroup peak is unavailable")
    print(
        json.dumps(
            dict(
                count=len(rows),
                seconds=monotonic() - start,
                peak_bytes=peak,
                peak_mib=round(peak / 2**20, 2),
                estimated=sum(row.point is not None for row in rows),
                parity="exact",
            )
        )
    )


if __name__ == "__main__":
    main()
