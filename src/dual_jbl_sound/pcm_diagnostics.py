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
    startup_queue_wait_calls: int
    startup_queue_wait_seconds: float
    post_start_queue_wait_calls: int
    post_start_queue_wait_seconds: float
    queue_empty_events: int
    queue_empty_episodes: int
    queue_current_bytes: int
    queue_dequeue_bytes: int
    queue_occupancy_samples: int
    queue_high_water_bytes: int
    producer_queue_wait_calls: int
    producer_queue_wait_seconds: float
    producer_queue_wait_max_seconds: float
    write_calls: int
    write_wait_calls: int
    write_wait_seconds: float
    write_total_seconds: float
    write_max_seconds: float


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
            "startup_queue_wait_calls": 0,
            "startup_queue_wait_seconds": 0.0,
            "post_start_queue_wait_calls": 0,
            "post_start_queue_wait_seconds": 0.0,
            "queue_empty_events": 0,
            "queue_empty_episodes": 0,
            "queue_current_bytes": 0,
            "queue_dequeue_bytes": 0,
            "queue_occupancy_samples": 0,
            "queue_high_water_bytes": 0,
            "producer_queue_wait_calls": 0,
            "producer_queue_wait_seconds": 0.0,
            "producer_queue_wait_max_seconds": 0.0,
            "write_calls": 0,
            "write_wait_calls": 0,
            "write_wait_seconds": 0.0,
            "write_total_seconds": 0.0,
            "write_max_seconds": 0.0,
        }
        self._queue_was_empty = False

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

    def record_queue_wait(self, duration: float, empty: bool, startup: bool = False) -> None:
        """Record a bounded consumer wait, classified as startup or streaming."""
        with self._lock:
            self._values["queue_wait_calls"] += 1
            self._values["queue_wait_seconds"] += duration
            phase = "startup" if startup else "post_start"
            self._values[f"{phase}_queue_wait_calls"] += 1
            self._values[f"{phase}_queue_wait_seconds"] += duration
            if empty:
                self._values["queue_empty_events"] += 1
                if not self._queue_was_empty:
                    self._values["queue_empty_episodes"] += 1
                self._queue_was_empty = True

    def record_producer_queue_wait(self, duration: float) -> None:
        """Record producer backpressure while the bounded queue is full."""
        with self._lock:
            self._values["producer_queue_wait_calls"] += 1
            self._values["producer_queue_wait_seconds"] += duration
            self._values["producer_queue_wait_max_seconds"] = max(
                self._values["producer_queue_wait_max_seconds"], duration
            )

    def record_queue_occupancy(self, size: int, dequeued: int = 0) -> None:
        """Record queue occupancy and bytes dequeued without retaining data."""
        with self._lock:
            self._values["queue_occupancy_samples"] += 1
            self._values["queue_current_bytes"] = size
            self._values["queue_high_water_bytes"] = max(
                self._values["queue_high_water_bytes"], size
            )
            self._values["queue_dequeue_bytes"] += dequeued
            if size:
                self._queue_was_empty = False

    def record_queue_size(self, size: int) -> None:
        """Record only the highest in-memory queue occupancy."""
        self.record_queue_occupancy(size)

    def record_output(self, size: int, duration: float, wait_seconds: float = 0.0) -> None:
        """Record accepted bytes, total write time, and actual capacity wait."""
        with self._lock:
            self._values["output_bytes"] += size
            self._values["write_calls"] += 1
            self._values["write_total_seconds"] += duration
            self._values["write_max_seconds"] = max(self._values["write_max_seconds"], duration)
            if wait_seconds > 0:
                self._values["write_wait_calls"] += 1
                self._values["write_wait_seconds"] += wait_seconds

    def snapshot(self) -> PcmDiagnosticsSnapshot:
        """Return one consistent immutable aggregate snapshot."""
        with self._lock:
            return PcmDiagnosticsSnapshot(**self._values)
