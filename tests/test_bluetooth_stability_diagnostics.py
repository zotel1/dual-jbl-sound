"""Tests for aggregate-only Bluetooth stability diagnostics."""

from __future__ import annotations

import json
import subprocess
from typing import Any

import pytest

from tools.bluetooth_stability_diagnostics import (
    BluetoothSnapshotCollector,
    DiagnosticError,
    StabilitySnapshot,
    summarize,
)


def _payloads(
    *,
    source: bool = True,
    links: list[dict[str, Any]] | None = None,
    pw_top: str = "ID ERR\n21 2\n31 0\n32 1\n",
) -> dict[str, str]:
    """Build production-shaped fake snapshots without exposing them in output."""
    sinks = json.dumps(
        [
            {"index": 4, "name": "sink_a", "description": "Output A", "state": "RUNNING"},
            {"index": 5, "name": "sink_b", "description": "Output B", "state": "RUNNING"},
        ]
    )
    inputs = json.dumps(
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
        if source
        else []
    )
    graph: list[dict[str, Any]] = [
        {
            "id": 21,
            "info": {
                "props": {
                    "api.bluez5.profile": "a2dp-source",
                    "media.class": "Stream/Output/Audio",
                    "object.serial": "77",
                }
            },
        },
        {"id": 31, "info": {"props": {"node.name": "sink_a", "object.serial": "31"}}},
        {"id": 32, "info": {"props": {"node.name": "sink_b", "object.serial": "32"}}},
    ]
    if links is None:
        links = [
            {
                "type": "PipeWire:Interface:Link",
                "info": {"state": "active", "output-node-id": 21, "input-node-id": 31},
            },
            {
                "type": "PipeWire:Interface:Link",
                "info": {"state": "active", "output-node-id": 21, "input-node-id": 32},
            },
        ]
    graph.extend(links)
    return {
        "sinks": sinks,
        "sink-inputs": inputs,
        "pw-dump": json.dumps(graph),
        "pw-top": pw_top,
        "default": "sink_a\n",
        "bluetooth": "Device AA:BB:CC:DD:EE:FF Phone\n",
    }


def _runner(payloads: dict[str, str]):
    """Return a fixed fake runner for the collector's allowlisted commands."""

    def run(args: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        """Return one sanitized fixture by command suffix."""
        if args[0] == "/usr/bin/pactl" and args[-1] == "sinks":
            output = payloads["sinks"]
        elif args[0] == "/usr/bin/pactl" and args[-1] == "sink-inputs":
            output = payloads["sink-inputs"]
        elif args[0] == "/usr/bin/pw-dump":
            output = payloads["pw-dump"]
        elif args[0] == "/usr/bin/pw-top":
            output = payloads["pw-top"]
        elif args[0] == "/usr/bin/bluetoothctl":
            output = payloads["bluetooth"]
        else:
            output = payloads["default"]
        return subprocess.CompletedProcess(args, 0, stdout=output, stderr="")

    return run


def test_collector_does_not_promote_dual_links_to_end_to_end_proof() -> None:
    """Keep dual topology unknown when the owned combine path is not visible."""
    snapshot = BluetoothSnapshotCollector(_runner(_payloads())).snapshot(
        "phone-dual", ("Output A", "Output B")
    )

    assert snapshot.source_count == 1
    assert snapshot.source_identity == (12, "77")
    assert snapshot.active_destination_count == 2
    assert snapshot.topology_verified is False
    assert snapshot.error_counters is not None


def test_collector_verifies_single_destination_with_two_exact_links() -> None:
    """Verify a direct phone-to-one-output path only with exact active links."""
    links = [
        {
            "type": "PipeWire:Interface:Link",
            "info": {"state": "active", "output-node-id": 21, "input-node-id": 31},
        },
        {
            "type": "PipeWire:Interface:Link",
            "info": {"state": "active", "output-node-id": 21, "input-node-id": 31},
        },
    ]
    snapshot = BluetoothSnapshotCollector(_runner(_payloads(links=links))).snapshot(
        "phone-sony", ("Output A",)
    )

    assert snapshot.active_destination_count == 1
    assert snapshot.topology_verified is True


def test_local_case_requires_explicit_outputs_without_bluetooth_source() -> None:
    """Validate a local dual topology without inventing a Bluetooth source."""
    payloads = _payloads(source=False)
    runner = _runner(payloads)
    snapshot = BluetoothSnapshotCollector(runner).snapshot("local-dual", ("Output A", "Output B"))

    assert snapshot.source_count == 0
    assert snapshot.source_identity is None
    assert snapshot.active_destination_count == 2
    assert snapshot.topology_verified is False


def test_inactive_or_wrong_destination_links_are_unverified() -> None:
    """Reject links that are inactive or terminate outside selected sinks."""
    links = [
        {
            "type": "PipeWire:Interface:Link",
            "info": {"state": "negotiating", "output-node-id": 21, "input-node-id": 31},
        },
        {
            "type": "PipeWire:Interface:Link",
            "info": {"state": "active", "output-node-id": 21, "input-node-id": 99},
        },
    ]
    snapshot = BluetoothSnapshotCollector(_runner(_payloads(links=links))).snapshot(
        "phone-dual", ("Output A", "Output B")
    )

    assert snapshot.active_destination_count == 0
    assert snapshot.topology_verified is False
    assert snapshot.topology_unknown_reason is not None


def test_source_serial_mismatch_is_unverified() -> None:
    """Reject a graph node whose serial does not match the observed source."""
    payloads = _payloads()
    graph = json.loads(payloads["pw-dump"])
    graph[0]["info"]["props"]["object.serial"] = "different"
    payloads["pw-dump"] = json.dumps(graph)

    snapshot = BluetoothSnapshotCollector(_runner(payloads)).snapshot(
        "phone-dual", ("Output A", "Output B")
    )

    assert snapshot.source_count == 1
    assert snapshot.source_identity == (12, "77")
    assert snapshot.topology_verified is False
    assert snapshot.active_destination_count == 0


def test_two_links_to_one_destination_do_not_cover_dual() -> None:
    """Do not treat repeated links to one sink as two-output coverage."""
    links = [
        {
            "type": "PipeWire:Interface:Link",
            "info": {"state": "active", "output-node-id": 21, "input-node-id": 31},
        },
        {
            "type": "PipeWire:Interface:Link",
            "info": {"state": "active", "output-node-id": 21, "input-node-id": 31},
        },
    ]
    snapshot = BluetoothSnapshotCollector(_runner(_payloads(links=links))).snapshot(
        "phone-dual", ("Output A", "Output B")
    )

    assert snapshot.active_destination_count == 1
    assert snapshot.topology_verified is False


def test_duplicate_destination_description_fails_closed() -> None:
    """Reject duplicate display descriptions rather than collapsing a mapping."""
    payloads = _payloads()
    sinks = json.loads(payloads["sinks"])
    sinks[1]["description"] = "Output A"
    payloads["sinks"] = json.dumps(sinks)

    with pytest.raises(DiagnosticError):
        BluetoothSnapshotCollector(_runner(payloads)).snapshot(
            "phone-dual", ("Output A", "Output B")
        )


def test_missing_pw_top_counter_is_unknown_not_zero() -> None:
    """Do not turn missing pw-top coverage into a false zero-error result."""
    snapshot = BluetoothSnapshotCollector(_runner(_payloads(pw_top="ID ERR\n21 2\n"))).snapshot(
        "phone-dual", ("Output A", "Output B")
    )

    assert snapshot.error_counters is None


def test_invalid_case_or_destination_selection_fails_closed() -> None:
    """Reject arbitrary labels and wrong destination counts before collection."""
    collector = BluetoothSnapshotCollector(_runner(_payloads()))

    with pytest.raises(DiagnosticError):
        collector.snapshot("arbitrary", ("Output A",))
    with pytest.raises(DiagnosticError):
        collector.snapshot("phone-dual", ("Output A",))


def test_summary_reports_positive_delta_only_with_full_coverage() -> None:
    """Correlate counters by stable identity and mark incomplete coverage."""
    first = StabilitySnapshot(1, (1, "a"), "one", 2, True, None, 2, 2, "default", (((1, "a"), 2),))
    second = StabilitySnapshot(1, (1, "a"), "one", 2, True, None, 2, 2, "default", (((1, "a"), 5),))
    summary = summarize("phone-dual", [first, second], 90.0)

    assert summary.error_delta == 3
    assert summary.error_coverage is True
    assert summary.topology_changes == 0

    unknown = StabilitySnapshot(1, (1, "a"), "one", 2, True, None, 2, 2, "default", None)
    incomplete = summarize("phone-dual", [first, unknown], 90.0)
    assert incomplete.error_delta is None
    assert incomplete.error_coverage is False

    reset = StabilitySnapshot(1, (1, "a"), "one", 2, True, None, 2, 2, "default", (((1, "a"), 1),))
    reset_summary = summarize("phone-dual", [first, reset], 90.0)
    assert reset_summary.error_delta is None
    assert reset_summary.error_coverage is False

    partial_reset = StabilitySnapshot(
        1,
        (1, "a"),
        "one",
        2,
        True,
        None,
        2,
        2,
        "default",
        (((1, "a"), 1),),
    )
    partial_summary = summarize("phone-dual", [first, partial_reset], 90.0)
    assert partial_summary.error_delta is None
    assert partial_summary.error_coverage is False

    multi_first = StabilitySnapshot(
        1,
        (1, "a"),
        "one",
        2,
        True,
        None,
        2,
        2,
        "default",
        (((1, "a"), 2), ((2, "b"), 9)),
    )
    multi_reset = StabilitySnapshot(
        1,
        (1, "a"),
        "one",
        2,
        True,
        None,
        2,
        2,
        "default",
        (((1, "a"), 3), ((2, "b"), 1)),
    )
    multi_summary = summarize("phone-dual", [multi_first, multi_reset], 90.0)
    assert multi_summary.error_delta is None
    assert multi_summary.error_coverage is False


def test_summary_requires_samples() -> None:
    """Reject an empty diagnostic session."""
    with pytest.raises(DiagnosticError):
        summarize("local-dual", [], 0.0)
