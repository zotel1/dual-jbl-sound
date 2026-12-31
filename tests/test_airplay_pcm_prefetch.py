"""Hermetic tests for bounded AirPlay PCM prefetching."""

from __future__ import annotations

import io
import threading

import pytest

from dual_jbl_sound.airplay_pcm_prefetch import PcmPrefetchError, PcmPrefetchSource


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


def test_prefetch_preserves_bytes_with_bounded_memory():
    """Preserve every byte while the queue remains within its configured cap."""
    payload = b"\x00\x01\x02\x03" * 8192
    source = PcmPrefetchSource(ChunkedSource(payload), max_bytes=16 * 1024)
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
    source = PcmPrefetchSource(InfiniteSource(), max_bytes=16 * 1024, join_timeout=1)
    source.start()
    source.wait_for_prefill(16 * 1024)

    source.stop()

    assert source._buffered <= 16 * 1024


def test_prefetch_producer_error_is_typed():
    """Expose producer failure to the consumer without raw thread exceptions."""
    source = PcmPrefetchSource(FailingSource())
    source.start()

    with pytest.raises(PcmPrefetchError, match="producer failed"):
        source.read()

    source.stop()
