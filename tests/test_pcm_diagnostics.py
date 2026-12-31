"""Hermetic tests for aggregate PCM diagnostics."""

from __future__ import annotations

from dual_jbl_sound.pcm_diagnostics import PcmStreamDiagnostics


def test_diagnostics_uses_injected_clock_and_keeps_aggregates_consistent():
    """Build one immutable snapshot from counters without retaining samples."""
    now = 10.0
    diagnostics = PcmStreamDiagnostics(clock=lambda: now)
    diagnostics.record_input(352, 0.008)
    diagnostics.record_queue_wait(0.002, True)
    diagnostics.record_queue_size(4096)
    diagnostics.record_output(352, 0.001, True)

    snapshot = diagnostics.snapshot()

    assert snapshot.input_bytes == 352
    assert snapshot.output_bytes == 352
    assert snapshot.producer_read_calls == 1
    assert snapshot.queue_empty_events == 1
    assert snapshot.queue_high_water_bytes == 4096
    assert snapshot.write_wait_calls == 1
