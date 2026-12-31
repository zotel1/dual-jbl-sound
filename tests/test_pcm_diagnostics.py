"""Hermetic tests for aggregate PCM diagnostics."""

from __future__ import annotations

from dual_jbl_sound.pcm_diagnostics import PcmStreamDiagnostics


def test_diagnostics_uses_injected_clock_and_keeps_aggregates_consistent():
    """Build one immutable snapshot from counters without retaining samples."""
    now = 10.0
    diagnostics = PcmStreamDiagnostics(clock=lambda: now)
    diagnostics.record_input(352, 0.008)
    diagnostics.record_queue_wait(0.002, True, startup=True)
    diagnostics.record_queue_occupancy(4096)
    diagnostics.record_queue_occupancy(0, dequeued=352)
    diagnostics.record_producer_queue_wait(0.003)
    diagnostics.record_output(352, 0.001, 0.0005)

    snapshot = diagnostics.snapshot()

    assert snapshot.input_bytes == 352
    assert snapshot.output_bytes == 352
    assert snapshot.producer_read_calls == 1
    assert snapshot.queue_empty_events == 1
    assert snapshot.queue_empty_episodes == 1
    assert snapshot.queue_current_bytes == 0
    assert snapshot.startup_queue_wait_calls == 1
    assert snapshot.post_start_queue_wait_calls == 0
    assert snapshot.queue_dequeue_bytes == 352
    assert snapshot.queue_high_water_bytes == 4096
    assert snapshot.producer_queue_wait_calls == 1
    assert snapshot.write_wait_calls == 1
    assert snapshot.write_total_seconds == 0.001
