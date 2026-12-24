"""The only place that reads wall-clock time.

Simulated time drives every decision. The stopwatch measures how long real work took; that
duration is reported as latency and never fed back into a decision (D-008).
"""

import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime

from percolate.types import Lap


class SimClock:
    def __init__(self, start: datetime) -> None:
        if start.tzinfo is None:
            raise ValueError("SimClock needs a timezone-aware start time")
        self._now = start

    def now(self) -> datetime:
        return self._now

    def advance_to(self, when: datetime) -> None:
        if when < self._now:
            raise ValueError(f"simulated time cannot go back from {self._now} to {when}")
        self._now = when


class WallClock:
    def now(self) -> datetime:
        return datetime.now(UTC)


class LiveStopwatch:
    @contextmanager
    def measure(self) -> Iterator[Lap]:
        lap = Lap(source="live")
        start = time.perf_counter()
        try:
            yield lap
        finally:
            lap.seconds = time.perf_counter() - start + lap.replayed_s
            if lap.replayed_s:
                lap.source = "replayed"


class FixedStopwatch:
    """Reports the same duration every time, so tests can assert exact latencies."""

    def __init__(self, seconds: float) -> None:
        self._seconds = seconds

    @contextmanager
    def measure(self) -> Iterator[Lap]:
        yield Lap(source="fixed", seconds=self._seconds)
