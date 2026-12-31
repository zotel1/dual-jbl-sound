"""Hermetic tests for bounded AirPlay PCM prefetching."""

from __future__ import annotations

import io
import threading
import time

import pytest

from dual_jbl_sound.airplay_pcm_prefetch import PcmPrefetchError, PcmPrefetchSource
from dual_jbl_sound.pcm_diagnostics import PcmStreamDiagnostics


class ChunkedSource(io.BytesIO):
    """Return finite PCM in bounded producer-sized pieces."""

    def read(self, size: int = -1) -> bytes:
        """Return at most one 4 KiB producer chunk."""
        return super().read(min(size, 4096))


class InfiniteSource:
    """Produce PCM indefinitely until the prefetcher is stopped."""

    def read(self, size: int = -1) -> bytes:
        """Return one bounded synthetic PCM chunk."""
        del size
        return b"\x00\x01\x02\x03" * 1024


class FailingSource:
    """Raise one deterministic producer error."""

    def read(self, size: int = -1) -> bytes:
        """Fail without producing audio."""
        del size
        raise RuntimeError("synthetic producer failure")


class OversizedSource:
    """Ignore the requested size to exercise the queue capacity guard."""

    def read(self, size: int = -1) -> bytes:
        """Return one chunk larger than the configured queue."""
        del size
        return b"\x00" * (32 * 1024)


class StepClock:
    """Advance deterministically whenever a diagnostic measurement is taken."""

    def __init__(self) -> None:
        """Start the synthetic measurement clock at zero."""
        self.value = 0.0

    def __call__(self) -> float:
        """Advance by one millisecond and return the new time."""
        self.value += 0.001
        return self.value


def test_prefetch_preserves_bytes_with_bounded_memory():
    """Preserve every byte while the queue remains within its configured cap."""
    payload = b"\x00\x01\x02\x03" * 8192
    diagnostics = PcmStreamDiagnostics(clock=StepClock())
    source = PcmPrefetchSource(ChunkedSource(payload), max_bytes=16 * 1024, diagnostics=diagnostics)
    source.start()
    source.wait_for_prefill(4096)
    received = bytearray()
    while True:
        chunk = source.read(4096)
        if not chunk:
            break
        received.extend(chunk)
        assert source._buffered <= 16 * 1024
    source.stop()

    assert bytes(received) == payload
    assert source.bytes_produced == len(payload)
    assert source.bytes_consumed == len(payload)
    snapshot = diagnostics.snapshot()
    assert snapshot.input_bytes == len(payload)
    assert snapshot.producer_read_seconds > 0
    assert snapshot.queue_dequeue_bytes == len(payload)
    assert snapshot.queue_wait_calls == (
        snapshot.startup_queue_wait_calls + snapshot.post_start_queue_wait_calls
    )


def test_prefetch_health_runs_on_consumer_thread():
    """Keep health callbacks out of the producer thread to avoid lock contention."""
    calls: list[int] = []
    source = PcmPrefetchSource(
        io.BytesIO(b"\x00\x01\x02\x03"),
        health_check=lambda: calls.append(threading.get_ident()),
    )
    source.start()
    assert source.read() == b"\x00\x01\x02\x03"
    source.stop()

    assert calls and all(call == threading.get_ident() for call in calls)


def test_prefetch_stop_unblocks_a_full_queue():
    """Stop a producer waiting on a full bounded queue without dropping success data."""
    diagnostics = PcmStreamDiagnostics()
    source = PcmPrefetchSource(
        InfiniteSource(), max_bytes=16 * 1024, join_timeout=1, diagnostics=diagnostics
    )
    source.start()
    source.wait_for_prefill(16 * 1024)

    deadline = time.monotonic() + 1
    while diagnostics.snapshot().producer_queue_wait_calls == 0:
        if time.monotonic() >= deadline:
            raise AssertionError("producer did not reach bounded backpressure")
        time.sleep(0.005)

    source.stop()

    assert source._buffered <= 16 * 1024
    assert source.read() == b""
    assert diagnostics.snapshot().producer_queue_wait_calls >= 1


def test_prefetch_returns_partial_data_at_prefill_deadline():
    """Do not turn a short producer pause into a false prefill failure."""
    source = PcmPrefetchSource(io.BytesIO(b"\x00\x01\x02\x03"), max_bytes=16 * 1024)
    source.start()

    source.wait_for_prefill(min_bytes=16 * 1024, timeout=0.01)

    assert source.read() == b"\x00\x01\x02\x03"
    source.stop()


def test_prefetch_producer_error_is_typed():
    """Expose producer failure to the consumer without raw thread exceptions."""
    source = PcmPrefetchSource(FailingSource())
    source.start()

    with pytest.raises(PcmPrefetchError, match="producer failed"):
        source.read()

    source.stop()


def test_prefetch_rejects_oversized_producer_chunk():
    """Reject a producer chunk that could make bounded backpressure impossible."""
    source = PcmPrefetchSource(OversizedSource(), max_bytes=16 * 1024)
    source.start()

    with pytest.raises(PcmPrefetchError, match="producer failed"):
        source.read()

    source.stop()
