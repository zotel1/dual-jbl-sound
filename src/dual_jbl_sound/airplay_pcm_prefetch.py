"""Bounded in-memory PCM prefetching for the foreground AirPlay supervisor."""

from __future__ import annotations

import threading
from collections import deque
from typing import BinaryIO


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
    ) -> None:
        """Configure finite memory and cleanup bounds for one source."""
        if not 16 * 1024 <= max_bytes <= 256 * 1024 or not 0 < join_timeout <= 10:
            raise ValueError("PCM prefetch bounds are outside the safe range.")
        self._source = source
        self._max_bytes = max_bytes
        self._join_timeout = join_timeout
        self._condition = threading.Condition()
        self._chunks: deque[bytes] = deque()
        self._buffered = 0
        self._stopped = threading.Event()
        self._eof = False
        self._error: BaseException | None = None
        self._thread: threading.Thread | None = None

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
        with self._condition:
            while not self._chunks and not self._eof and self._error is None:
                self._condition.wait(timeout=0.1)
            if self._error is not None:
                raise PcmPrefetchError("PCM prefetch producer failed safely.") from self._error
            if not self._chunks:
                return b""
            chunk = self._chunks.popleft()
            data, remainder = chunk[:size], chunk[size:]
            if remainder:
                self._chunks.appendleft(remainder)
            self._buffered -= len(data)
            self._condition.notify_all()
            return data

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
                chunk = self._source.read(self._READ_BYTES)
                if not chunk:
                    with self._condition:
                        self._eof = True
                        self._condition.notify_all()
                    return
                if not isinstance(chunk, bytes):
                    raise PcmPrefetchError("PCM prefetch input must be binary data.")
                with self._condition:
                    while (
                        self._buffered + len(chunk) > self._max_bytes
                        and not self._stopped.is_set()
                    ):
                        self._condition.wait(timeout=0.1)
                    if self._stopped.is_set():
                        return
                    self._chunks.append(chunk)
                    self._buffered += len(chunk)
                    self._condition.notify_all()
        except BaseException as error:
            with self._condition:
                if not self._stopped.is_set():
                    self._error = error
                self._eof = True
                self._condition.notify_all()
