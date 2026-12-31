"""Bounded in-memory PCM prefetching for the foreground AirPlay supervisor."""

from __future__ import annotations

import threading
import time
from collections import deque
from collections.abc import Callable
from typing import BinaryIO

from dual_jbl_sound.pcm_diagnostics import PcmStreamDiagnostics


class PcmPrefetchError(RuntimeError):
    """Represent a bounded PCM producer or cleanup failure."""


class PcmPrefetchSource:
    """Decouple a PCM producer from its consumer with bounded backpressure."""

    _READ_BYTES = 64 * 1024

    def __init__(
        self,
        source: BinaryIO,
        max_bytes: int = 64 * 1024,
        join_timeout: float = 1.0,
        health_check: Callable[[], None] | None = None,
        health_interval: float = 0.05,
        diagnostics: PcmStreamDiagnostics | None = None,
    ) -> None:
        """Configure finite memory and cleanup bounds for one source."""
        if (
            not 16 * 1024 <= max_bytes <= 256 * 1024
            or not 0 < join_timeout <= 10
            or not 0 < health_interval <= 1
        ):
            raise ValueError("PCM prefetch bounds are outside the safe range.")
        self._source = source
        self._max_bytes = max_bytes
        self._join_timeout = join_timeout
        self._health_check = health_check
        self._health_interval = health_interval
        self._diagnostics = diagnostics
        self._condition = threading.Condition()
        self._chunks: deque[bytes] = deque()
        self._buffered = 0
        self._stopped = threading.Event()
        self._eof = False
        self._error: BaseException | None = None
        self._thread: threading.Thread | None = None
        self._last_health = 0.0
        self._bytes_produced = 0
        self._bytes_consumed = 0

    def start(self) -> None:
        """Start the owned producer thread exactly once."""
        if self._thread is not None:
            raise PcmPrefetchError("PCM prefetch is already active.")
        self._thread = threading.Thread(target=self._produce, daemon=True)
        self._thread.start()

    def read(self, size: int = _READ_BYTES) -> bytes:
        """Return queued PCM, blocking only while the bounded producer runs."""
        if type(size) is not int or size <= 0:
            raise PcmPrefetchError("PCM prefetch read size is invalid.")
        while True:
            result: bytes | None = None
            with self._condition:
                if self._error is not None:
                    raise PcmPrefetchError("PCM prefetch producer failed safely.") from self._error
                if self._stopped.is_set():
                    return b""
                if self._chunks:
                    chunk = self._chunks.popleft()
                    data, remainder = chunk[:size], chunk[size:]
                    if remainder:
                        self._chunks.appendleft(remainder)
                    self._buffered -= len(data)
                    self._bytes_consumed += len(data)
                    if self._diagnostics:
                        self._diagnostics.record_queue_occupancy(self._buffered, dequeued=len(data))
                    self._condition.notify_all()
                    result = data
                elif self._eof:
                    result = b""
                else:
                    wait_started = self._diagnostics.now() if self._diagnostics else 0.0
                    self._condition.wait(timeout=min(0.05, self._health_interval))
                    if self._diagnostics:
                        empty = (
                            not self._chunks
                            and not self._eof
                            and self._error is None
                            and not self._stopped.is_set()
                        )
                        self._diagnostics.record_queue_wait(
                            self._diagnostics.now() - wait_started,
                            empty,
                            startup=False,
                        )
            if result is not None:
                self._health_if_due()
                return result
            self._health_if_due()

    def wait_for_prefill(self, min_bytes: int = 32 * 1024, timeout: float = 0.3) -> None:
        """Wait for bounded initial PCM or EOF while the consumer owns health checks."""
        if not 1 <= min_bytes <= self._max_bytes or not 0 < timeout <= 2:
            raise ValueError("PCM prefill bounds are outside the safe range.")
        deadline = time.monotonic() + timeout
        while True:
            with self._condition:
                if self._error is not None:
                    raise PcmPrefetchError("PCM prefetch producer failed safely.") from self._error
                if self._buffered >= min_bytes or self._eof:
                    return
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    if self._buffered:
                        return
                    raise PcmPrefetchError("PCM prefetch did not reach its bounded prefill.")
                wait_started = self._diagnostics.now() if self._diagnostics else 0.0
                self._condition.wait(timeout=min(0.05, remaining))
                if self._diagnostics:
                    empty = (
                        not self._chunks
                        and not self._eof
                        and self._error is None
                        and not self._stopped.is_set()
                    )
                    self._diagnostics.record_queue_wait(
                        self._diagnostics.now() - wait_started,
                        empty,
                        startup=True,
                    )
            self._health_if_due()

    def _health_if_due(self) -> None:
        """Run the consumer-thread health callback at a bounded cadence."""
        now = time.monotonic()
        if self._health_check is not None and now - self._last_health >= self._health_interval:
            self._health_check()
            self._last_health = now

    def set_health_check(self, health_check: Callable[[], None] | None) -> None:
        """Replace the consumer-thread health callback before streaming begins."""
        self._health_check = health_check

    @property
    def bytes_produced(self) -> int:
        """Return producer bytes observed without retaining PCM history."""
        return self._bytes_produced

    @property
    def bytes_consumed(self) -> int:
        """Return consumer bytes delivered without retaining PCM history."""
        return self._bytes_consumed

    def stop(self) -> None:
        """Stop and join the owned producer without discarding queued PCM."""
        self._stopped.set()
        with self._condition:
            self._condition.notify_all()
        if self._thread is not None:
            self._thread.join(timeout=self._join_timeout)
            if self._thread.is_alive():
                raise PcmPrefetchError("PCM prefetch producer did not stop safely.")

    def _produce(self) -> None:
        """Read source chunks into bounded memory with backpressure."""
        try:
            while not self._stopped.is_set():
                read_started = self._diagnostics.now() if self._diagnostics else 0.0
                chunk = self._source.read(min(self._READ_BYTES, self._max_bytes))
                if self._diagnostics:
                    self._diagnostics.record_input(
                        len(chunk) if isinstance(chunk, bytes) else 0,
                        self._diagnostics.now() - read_started,
                    )
                if not chunk:
                    with self._condition:
                        self._eof = True
                        self._condition.notify_all()
                    return
                if not isinstance(chunk, bytes):
                    raise PcmPrefetchError("PCM prefetch input must be binary data.")
                if len(chunk) > self._max_bytes:
                    raise PcmPrefetchError("PCM prefetch chunk exceeds its bounded capacity.")
                with self._condition:
                    while (
                        self._buffered + len(chunk) > self._max_bytes and not self._stopped.is_set()
                    ):
                        wait_started = self._diagnostics.now() if self._diagnostics else 0.0
                        self._condition.wait(timeout=0.1)
                        if self._diagnostics:
                            self._diagnostics.record_producer_queue_wait(
                                self._diagnostics.now() - wait_started
                            )
                    if self._stopped.is_set():
                        return
                    self._chunks.append(chunk)
                    self._buffered += len(chunk)
                    self._bytes_produced += len(chunk)
                    if self._diagnostics:
                        self._diagnostics.record_queue_occupancy(self._buffered)
                    self._condition.notify_all()
        except BaseException as error:
            with self._condition:
                if not self._stopped.is_set():
                    self._error = error
                self._eof = True
                self._condition.notify_all()
