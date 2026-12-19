"""Small ingestion-only resource sampler without dashboard or analytics imports."""

from collections.abc import Iterator
from contextlib import contextmanager
from threading import Event, Thread

import psutil


@contextmanager
def measured(report: dict[str, object]) -> Iterator[None]:
    """Sample application RSS every 50ms through all phases, excluding server RSS."""
    process = psutil.Process()
    stop = Event()
    peak = process.memory_info().rss

    def sample() -> None:
        nonlocal peak
        while not stop.wait(0.05):
            peak = max(peak, process.memory_info().rss)

    thread = Thread(target=sample, daemon=True)
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join()
        report["peak_application_rss_bytes"] = max(peak, process.memory_info().rss)
        report["rss_sample_interval_seconds"] = 0.05
