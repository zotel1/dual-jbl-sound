"""Tests for read-only BlueZ MediaTransport1 diagnostics."""

from __future__ import annotations

import pytest

from tools.bluez_transport_diagnostics import (
    A2DP_SINK_UUID,
    A2DP_SOURCE_UUID,
    BlueZTransportCollector,
    TransportDiagnosticError,
    parse_snapshot,
    summarize,
)


def _objects(state: str = "active", delay: int | None = 42000) -> dict:
    """Build a sanitized ObjectManager fixture shaped like BlueZ 5.84."""
    source = "/org/bluez/hci0/dev_TEST/source"
    sink = "/org/bluez/hci0/dev_TEST/sink"
    source_props = {"Device": "/org/bluez/hci0/dev_TEST", "UUID": A2DP_SOURCE_UUID, "Codec": 0}
    sink_props = {"Device": "/org/bluez/hci0/dev_TEST", "UUID": A2DP_SINK_UUID, "Codec": 0}
    if delay is not None:
        source_props.update({"Delay": delay, "State": state})
        sink_props.update({"Delay": delay, "State": state})
    return {
        source: {"org.bluez.MediaTransport1": source_props},
        sink: {"org.bluez.MediaTransport1": sink_props},
    }


def test_parser_exposes_roles_state_codec_and_delay_without_paths() -> None:
    """Parse only documented transport properties into redacted observations."""
    snapshot = parse_snapshot(_objects())

    assert len(snapshot.transports) == 2
    assert {item.role for item in snapshot.transports} == {"a2dp-source", "a2dp-sink"}
    assert {item.delay_tenth_ms for item in snapshot.transports} == {42000}


def test_collector_uses_object_manager_provider_only() -> None:
    """Collect through an injected provider without any mutating operation."""
    calls: list[str] = []

    def provider() -> dict:
        """Record one ObjectManager read."""
        calls.append("GetManagedObjects")
        return _objects()

    snapshot = BlueZTransportCollector(provider).snapshot()

    assert calls == ["GetManagedObjects"]
    assert snapshot.object_manager_ok is True


def test_summary_counts_state_changes_and_delay_range() -> None:
    """Aggregate transitions and preserve the microsecond delay unit."""
    first = parse_snapshot(_objects("active", 42000))
    second = parse_snapshot(_objects("idle", 43000))
    summary = summarize("phone-dual", [first, second], 90.0)

    assert summary.transition_count == 2
    assert summary.identity_change_count == 0
    assert summary.state_counts["active"] == 2
    assert summary.state_counts["idle"] == 2
    assert summary.delay_min_tenth_ms == 42000
    assert summary.delay_max_tenth_ms == 43000
    assert summary.delay_coverage is True


def test_missing_delay_is_unknown_not_zero() -> None:
    """Do not invent delay telemetry when BlueZ omits a property."""
    first = parse_snapshot(_objects("active", None))
    second = parse_snapshot(_objects("active", None))
    summary = summarize("phone-internal", [first, second], 90.0)

    assert summary.delay_coverage is False
    assert summary.delay_min_tenth_ms is None
    assert summary.delay_max_tenth_ms is None


def test_identity_change_is_counted_without_exposing_identity() -> None:
    """Count transport replacement while keeping paths out of summary data."""
    first = parse_snapshot(_objects())
    changed = {
        "/org/bluez/hci0/dev_OTHER/source": {
            "org.bluez.MediaTransport1": {
                "Device": "/org/bluez/hci0/dev_OTHER",
                "UUID": A2DP_SOURCE_UUID,
                "Codec": 0,
                "State": "active",
                "Delay": 42000,
            }
        }
    }
    second = parse_snapshot(changed)
    summary = summarize("phone-sony", [first, second], 90.0)

    assert summary.identity_change_count == 3
    assert "/org/bluez" not in json_summary(summary)


def json_summary(summary: object) -> str:
    """Serialize summary fields for a privacy regression assertion."""
    return str(getattr(summary, "__dict__", summary))


def test_invalid_case_and_sample_count_fail_closed() -> None:
    """Require an allowlisted case and at least two samples."""
    sample = parse_snapshot(_objects())

    with pytest.raises(TransportDiagnosticError):
        summarize("arbitrary", [sample, sample], 90.0)
    with pytest.raises(TransportDiagnosticError):
        summarize("phone-dual", [sample], 90.0)
