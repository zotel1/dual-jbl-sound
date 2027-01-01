"""Read-only aggregate diagnostics for Bluetooth ingress comparisons."""

from __future__ import annotations

import argparse
import json
import subprocess
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any


class DiagnosticError(RuntimeError):
    """Represent a bounded read-only diagnostic failure."""


@dataclass(frozen=True)
class StabilitySnapshot:
    """Store one sanitized observation without exposing runtime identities."""

    source_count: int
    source_identity: tuple[Any, ...] | None
    source_target: str | None
    source_links: int
    source_link_errors: int
    connected_bluetooth: int
    running_sinks: int
    default_sink: str | None


@dataclass(frozen=True)
class StabilitySummary:
    """Aggregate observations suitable for terminal or test output."""

    case: str
    samples: int
    source_present_samples: int
    source_disappearance_events: int
    source_identity_changes: int
    target_changes: int
    topology_changes: int
    connected_min: int
    connected_max: int
    running_sink_min: int
    running_sink_max: int
    source_link_error_delta: int
    default_changed: bool
    duration_seconds: float


def run_command(
    args: Sequence[str],
    runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> str:
    """Run one allowlisted read-only command without shell expansion."""
    try:
        result = runner(
            list(args),
            capture_output=True,
            check=False,
            shell=False,
            text=True,
            timeout=3.0,
        )
    except (OSError, subprocess.TimeoutExpired, UnicodeError) as error:
        raise DiagnosticError("read-only diagnostic command failed") from error
    if result.returncode != 0 or not isinstance(result.stdout, str):
        raise DiagnosticError("read-only diagnostic command failed")
    return result.stdout


def json_command(
    args: Sequence[str],
    runner: Callable[..., subprocess.CompletedProcess[str]],
) -> Any:
    """Run one fixed JSON command and reject malformed output safely."""
    try:
        return json.loads(run_command(args, runner))
    except json.JSONDecodeError as error:
        raise DiagnosticError("read-only diagnostic JSON was invalid") from error


def _rows(value: Any) -> list[dict[str, Any]]:
    """Return only object rows from a JSON list, rejecting other roots."""
    if not isinstance(value, list) or any(not isinstance(row, dict) for row in value):
        raise DiagnosticError("read-only diagnostic JSON shape was invalid")
    return value


def _props(row: dict[str, Any]) -> dict[str, Any]:
    """Read a bounded PipeWire properties object."""
    value = row.get("info", {}).get("props", {})
    return value if isinstance(value, dict) else {}


def _error_value(row: dict[str, Any]) -> int:
    """Extract an exposed nonnegative node error counter, if present."""
    props = _props(row)
    for key in ("node.error", "node.errors", "error"):
        value = props.get(key)
        if type(value) is int and value >= 0:
            return value
    return 0


def _connected_count(output: str) -> int:
    """Count connected Bluetooth rows without retaining their addresses/names."""
    return sum(line.startswith("Device ") for line in output.splitlines())


class BluetoothSnapshotCollector:
    """Collect sanitized Pulse, PipeWire, and Bluetooth observations."""

    def __init__(
        self,
        runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    ) -> None:
        """Configure an injected process runner for hermetic tests."""
        self._runner = runner

    def snapshot(self, previous: StabilitySnapshot | None = None) -> StabilitySnapshot:
        """Collect one observation and derive only aggregate-safe fields."""
        sinks = _rows(json_command(["/usr/bin/pactl", "-f", "json", "list", "sinks"], self._runner))
        inputs = _rows(
            json_command(["/usr/bin/pactl", "-f", "json", "list", "sink-inputs"], self._runner)
        )
        graph = _rows(json_command(["/usr/bin/pw-dump"], self._runner))
        connected = _connected_count(
            run_command(["/usr/bin/bluetoothctl", "devices", "Connected"], self._runner)
        )
        sources = [
            row
            for row in inputs
            if isinstance(row.get("properties"), dict)
            and row["properties"].get("api.bluez5.profile") == "a2dp-source"
        ]
        source = sources[0] if len(sources) == 1 else None
        source_props = source.get("properties", {}) if source else {}
        source_index = source.get("index") if source else None
        source_serial = source_props.get("object.serial") if source else None
        source_identity = (
            (source_index, str(source_serial))
            if type(source_index) is int and source_serial is not None
            else None
        )
        source_target = (
            str(source.get("sink")) if source and source.get("sink") is not None else None
        )
        source_node_ids = {
            row.get("id")
            for row in graph
            if _props(row).get("api.bluez5.profile") == "a2dp-source"
            and _props(row).get("media.class") in {"Stream/Output/Audio", "Audio/Source"}
        }
        links = [
            row
            for row in graph
            if row.get("type") == "PipeWire:Interface:Link"
            and row.get("info", {}).get("output-node-id") in source_node_ids
        ]
        errors = sum(_error_value(row) for row in graph if row.get("id") in source_node_ids)
        default = run_command(["/usr/bin/pactl", "get-default-sink"], self._runner).strip()
        running = sum(row.get("state") == "RUNNING" for row in sinks)
        return StabilitySnapshot(
            source_count=len(sources),
            source_identity=source_identity,
            source_target=source_target,
            source_links=len(links),
            source_link_errors=errors,
            connected_bluetooth=connected,
            running_sinks=running,
            default_sink=default or None,
        )


def summarize(
    case: str,
    snapshots: Sequence[StabilitySnapshot],
    duration_seconds: float,
) -> StabilitySummary:
    """Aggregate snapshots without exposing identities or raw command output."""
    if not snapshots:
        raise DiagnosticError("at least one diagnostic snapshot is required")
    present = [item.source_count == 1 for item in snapshots]
    identities = [item.source_identity for item in snapshots if item.source_identity is not None]
    targets = [item.source_target for item in snapshots if item.source_target is not None]
    topologies = [(item.source_links, item.source_target) for item in snapshots]
    return StabilitySummary(
        case=case,
        samples=len(snapshots),
        source_present_samples=sum(present),
        source_disappearance_events=sum(
            present[index - 1] and not current for index, current in enumerate(present) if index
        ),
        source_identity_changes=sum(
            identities[index - 1] != item for index, item in enumerate(identities) if index
        ),
        target_changes=sum(
            targets[index - 1] != item for index, item in enumerate(targets) if index
        ),
        topology_changes=sum(
            topologies[index - 1] != item for index, item in enumerate(topologies) if index
        ),
        connected_min=min(item.connected_bluetooth for item in snapshots),
        connected_max=max(item.connected_bluetooth for item in snapshots),
        running_sink_min=min(item.running_sinks for item in snapshots),
        running_sink_max=max(item.running_sinks for item in snapshots),
        source_link_error_delta=max(item.source_link_errors for item in snapshots)
        - min(item.source_link_errors for item in snapshots),
        default_changed=len({item.default_sink for item in snapshots}) > 1,
        duration_seconds=duration_seconds,
    )


def run_diagnostic(case: str, seconds: int, interval: float) -> StabilitySummary:
    """Run a bounded read-only diagnostic session and return aggregates."""
    if not case or not 90 <= seconds <= 120 or not 0.2 <= interval <= 10:
        raise DiagnosticError("case, seconds, or interval is outside the safe bounds")
    collector = BluetoothSnapshotCollector()
    started = time.monotonic()
    snapshots: list[StabilitySnapshot] = []
    while time.monotonic() - started < seconds:
        snapshots.append(collector.snapshot(snapshots[-1] if snapshots else None))
        time.sleep(interval)
    return summarize(case, snapshots, time.monotonic() - started)


def main() -> int:
    """Run the user-facing aggregate-only diagnostic command."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", required=True)
    parser.add_argument("--seconds", type=int, default=90)
    parser.add_argument("--interval", type=float, default=2.0)
    args = parser.parse_args()
    try:
        result = run_diagnostic(args.case, args.seconds, args.interval)
    except DiagnosticError as error:
        print(f"diagnostic failed safely: {error}")
        return 1
    print(json.dumps(result.__dict__, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
