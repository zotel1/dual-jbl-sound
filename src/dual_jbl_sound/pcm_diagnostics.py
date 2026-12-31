"""Optional in-memory PCM timing and occupancy aggregates."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from threading import Lock


@dataclass(frozen=True)
class PcmDiagnosticsSnapshot:
    """Expose aggregate PCM counters without samples or endpoint identities."""

    input_bytes: int
    output_bytes: int
    producer_read_calls: int
    producer_read_seconds: float
    producer_max_read_seconds: float
    queue_wait_calls: int
    queue_wait_seconds: float
    queue_empty_events: int
    queue_high_water_bytes: int
    write_calls: int
    write_wait_calls: int
    write_wait_seconds: float


class PcmStreamDiagnostics:
    """Collect optional thread-safe PCM aggregates using an injected clock."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        """Configure one aggregate collector without retaining PCM data."""
        self._clock = clock
        self._lock = Lock()
        self._values = {
            "input_bytes": 0,
            "output_bytes": 0,
            "producer_read_calls": 0,
            "producer_read_seconds": 0.0,
            "producer_max_read_seconds": 0.0,
            "queue_wait_calls": 0,
            "queue_wait_seconds": 0.0,
            "queue_empty_events": 0,
            "queue_high_water_bytes": 0,
            "write_calls": 0,
            "write_wait_calls": 0,
            "write_wait_seconds": 0.0,
        }

    def now(self) -> float:
        """Return the injected monotonic time for duration measurements."""
        return self._clock()

    def record_input(self, size: int, duration: float) -> None:
        """Record one receiver read and its blocking duration."""
        with self._lock:
            self._values["input_bytes"] += size
            self._values["producer_read_calls"] += 1
            self._values["producer_read_seconds"] += duration
            self._values["producer_max_read_seconds"] = max(
                self._values["producer_max_read_seconds"], duration
            )

    def record_queue_wait(self, duration: float, empty: bool) -> None:
        """Record consumer waiting for prebuffer data and its empty state."""
        with self._lock:
            self._values["queue_wait_calls"] += 1
            self._values["queue_wait_seconds"] += duration
            if empty:
                self._values["queue_empty_events"] += 1

    def record_queue_size(self, size: int) -> None:
        """Record only the highest in-memory queue occupancy."""
        with self._lock:
            self._values["queue_high_water_bytes"] = max(
                self._values["queue_high_water_bytes"], size
            )

    def record_output(self, size: int, duration: float, waited: bool) -> None:
        """Record one consumer write and whether it waited for capacity."""
        with self._lock:
            self._values["output_bytes"] += size
            self._values["write_calls"] += 1
            if waited:
                self._values["write_wait_calls"] += 1
                self._values["write_wait_seconds"] += duration

    def snapshot(self) -> PcmDiagnosticsSnapshot:
        """Return one consistent immutable aggregate snapshot."""
        with self._lock:
            return PcmDiagnosticsSnapshot(**self._values)
