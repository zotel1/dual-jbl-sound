"""Tests for aggregate-only Bluetooth stability diagnostics."""

from __future__ import annotations

import json
import subprocess

import pytest

from tools.bluetooth_stability_diagnostics import (
    BluetoothSnapshotCollector,
    DiagnosticError,
    StabilitySnapshot,
    summarize,
)


def _completed(args: list[str], **_: object) -> subprocess.CompletedProcess[str]:
    """Return a successful fake command result for one allowlisted command."""
    if args[0] == "/usr/bin/bluetoothctl":
        output = "Device AA:BB:CC:DD:EE:FF Phone\n"
    elif args[0] == "/usr/bin/pactl" and args[-1] == "sinks":
        output = json.dumps([{"name": "sink_a", "state": "RUNNING"}])
    elif args[0] == "/usr/bin/pactl" and args[-1] == "sink-inputs":
        output = json.dumps(
            [
                {
                    "index": 12,
                    "sink": 4,
                    "properties": {
                        "api.bluez5.profile": "a2dp-source",
                        "object.serial": "77",
                    },
                }
            ]
        )
    elif args[0] == "/usr/bin/pw-dump":
        output = json.dumps(
            [
                {
                    "id": 21,
                    "info": {
                        "props": {
                            "api.bluez5.profile": "a2dp-source",
                            "media.class": "Stream/Output/Audio",
                            "node.error": 2,
                        }
                    },
                },
                {
                    "type": "PipeWire:Interface:Link",
                    "info": {"output-node-id": 21},
                },
            ]
        )
    else:
        output = "sink_a\n"
    return subprocess.CompletedProcess(args, 0, stdout=output, stderr="")


def test_collector_sanitizes_source_and_topology() -> None:
    """Collect source, link, connectivity, sink, and error aggregates."""
    snapshot = BluetoothSnapshotCollector(_completed).snapshot()

    assert snapshot.source_count == 1
    assert snapshot.source_identity == (12, "77")
    assert snapshot.source_links == 1
    assert snapshot.source_link_errors == 2
    assert snapshot.connected_bluetooth == 1
    assert snapshot.running_sinks == 1


def test_collector_rejects_malformed_json() -> None:
    """Reject malformed read-only output instead of returning empty data."""

    def broken(args: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        """Return malformed JSON for a fake pactl call."""
        return subprocess.CompletedProcess(args, 0, stdout="not-json", stderr="")

    with pytest.raises(DiagnosticError):
        BluetoothSnapshotCollector(broken).snapshot()


def test_collector_marks_missing_source_serial_as_unknown() -> None:
    """Do not claim identity stability when the graph identity is incomplete."""

    def missing_serial(args: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        """Return the normal fixture without its source serial."""
        result = _completed(args, **kwargs)
        if args[0] == "/usr/bin/pactl" and args[-1] == "sink-inputs":
            payload = json.loads(result.stdout)
            del payload[0]["properties"]["object.serial"]
            result = subprocess.CompletedProcess(args, 0, json.dumps(payload), "")
        return result

    snapshot = BluetoothSnapshotCollector(missing_serial).snapshot()

    assert snapshot.source_count == 1
    assert snapshot.source_identity is None


def test_summary_counts_disappearance_and_changes() -> None:
    """Count source disappearance, target/topology changes, and defaults."""
    first = StabilitySnapshot(1, (1, "a"), "one", 2, 1, 2, 2, "default")
    second = StabilitySnapshot(0, None, None, 0, 3, 1, 1, "default")
    summary = summarize("phone-dual", [first, second], 90.0)

    assert summary.source_disappearance_events == 1
    assert summary.source_identity_changes == 0
    assert summary.target_changes == 0
    assert summary.topology_changes == 1
    assert summary.source_link_error_delta == 2
    assert summary.default_changed is False


def test_summary_requires_samples() -> None:
    """Reject an empty diagnostic session."""
    with pytest.raises(DiagnosticError):
        summarize("local-dual", [], 0.0)
