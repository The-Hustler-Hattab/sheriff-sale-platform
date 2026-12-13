"""Run one authorized CLI job outside the Streamlit process."""

import json
import os
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

from admin.jobs import JobError, JobStatus, read_state, redact, save_state
from sheriff_pipeline.settings import load_settings


def _report(directory: Path) -> None:
    # CLI progress is written before its final JSON object. Parse that object
    # from the redacted output without reading arbitrarily large logs.
    path = directory / "job.log"
    if path.stat().st_size > 16_000_000:
        return
    body = path.read_text(encoding="utf-8")
    start = body.find("\n{")
    if body.startswith("{"):
        start = -1
    elif start < 0:
        return
    try:
        report, _ = json.JSONDecoder().raw_decode(body[start + 1 :])
    except ValueError:
        return
    if isinstance(report, dict):
        temporary = directory / "result.tmp"
        temporary.write_text(json.dumps(report, indent=2), encoding="utf-8")
        temporary.replace(directory / "result.json")


def run(directory: Path) -> int:
    """Capture sanitized CLI output and persist completion or a failure."""
    for _ in range(100):
        if (directory / "state.json").exists():
            break
        time.sleep(0.05)
    state = read_state(directory)
    settings = load_settings()
    result = 1
    try:
        argv = [
            sys.executable,
            "-u",
            "-c",
            "from sheriff_pipeline.cli import main; raise SystemExit(main())",
            *state.request.arguments(),
        ]
        with (
            (directory / "job.log").open("w", encoding="utf-8") as log,
            subprocess.Popen(
                argv,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            ) as child,
        ):
            if child.stdout is None:
                raise JobError("Unable to capture CLI output.")
            for line in child.stdout:
                log.write(redact(line, settings))
                log.flush()
            result = child.wait()
        _report(directory)
    except (OSError, ValueError, JobError) as exc:
        with (directory / "job.log").open("a", encoding="utf-8") as log:
            log.write(redact(str(exc), settings) + "\n")
    finally:
        state.exit_code = result
        state.status = JobStatus.SUCCEEDED if result == 0 else JobStatus.FAILED
        state.finished_at = datetime.now(UTC)
        save_state(directory, state)
    return result


if __name__ == "__main__":
    raise SystemExit(run(Path(sys.argv[1])))
