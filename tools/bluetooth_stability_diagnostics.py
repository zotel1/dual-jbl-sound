"""Read-only aggregate diagnostics for Bluetooth ingress comparisons."""

from __future__ import annotations

import argparse
import json
import subprocess
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

CASES = ("local-dual", "phone-internal", "phone-sony", "phone-dual")
_SOURCE_CASES = frozenset({"phone-internal", "phone-sony", "phone-dual"})
_TWO_OUTPUT_CASES = frozenset({"local-dual", "phone-dual"})


class DiagnosticError(RuntimeError):
    """Represent a bounded read-only diagnostic failure."""


@dataclass(frozen=True)
class StabilitySnapshot:
    """Store one sanitized observation without exposing runtime identities."""

    source_count: int
    source_identity: tuple[Any, ...] | None
    source_target: str | None
    active_destination_count: int
    topology_verified: bool
    topology_unknown_reason: str | None
    connected_bluetooth: int
    running_sinks: int
    default_sink: str | None
    error_counters: tuple[tuple[tuple[Any, ...], int], ...] | None


@dataclass(frozen=True)
class StabilitySummary:
    """Aggregate observations suitable for terminal or test output."""

    case: str
    samples: int
    source_present_samples: int
    source_disappearance_events: int
    source_identity_changes: int
    source_ambiguous_samples: int
    target_changes: int
    topology_changes: int
    topology_verified_samples: int
    topology_unknown_samples: int
    connected_min: int
    connected_max: int
    running_sink_min: int
    running_sink_max: int
    destination_coverage_min: int
    destination_coverage_max: int
    error_delta: int | None
    error_coverage: bool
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


def _connected_count(output: str) -> int:
    """Count connected Bluetooth rows without retaining their addresses/names."""
    return sum(line.startswith("Device ") for line in output.splitlines())


def _pw_top_errors(output: str, graph: list[dict[str, Any]]) -> dict[int, int] | None:
    """Parse pw-top ERR counters only for IDs present in the current graph."""
    lines = [line.split() for line in output.splitlines() if line.strip()]
    header = next((tokens for tokens in lines if "ID" in tokens and "ERR" in tokens), None)
    if header is None:
        return None
    id_column = header.index("ID")
    err_column = header.index("ERR")
    graph_ids = {
        row.get("id")
        for row in graph
        if type(row.get("id")) is int and _props(row).get("object.serial") is not None
    }
    counters: dict[int, int] = {}
    for tokens in lines[lines.index(header) + 1 :]:
        if len(tokens) <= max(id_column, err_column):
            continue
        try:
            node_id = int(tokens[id_column])
            errors = int(tokens[err_column])
        except ValueError:
            continue
        if node_id in graph_ids and errors >= 0:
            counters[node_id] = errors
    return counters or None


def _consecutive_changes(values: Sequence[Any]) -> int:
    """Count changes only across adjacent known observations."""
    changes = 0
    for previous, current in zip(values, values[1:], strict=False):
        if previous is not None and current is not None and previous != current:
            changes += 1
    return changes


def _allowed_destinations(case: str, destinations: Sequence[str]) -> tuple[str, ...]:
    """Validate the explicit destination count for one allowed diagnostic case."""
    if case not in CASES:
        raise DiagnosticError("case is not allowed")
    expected = 2 if case in _TWO_OUTPUT_CASES else 1
    result = tuple(destinations)
    if len(result) != expected or any(not item.strip() for item in result):
        raise DiagnosticError("case requires an explicit destination selection")
    if len(set(result)) != len(result):
        raise DiagnosticError("destinations must be distinct")
    return result


class BluetoothSnapshotCollector:
    """Collect sanitized Pulse, PipeWire, pw-top, and Bluetooth observations."""

    def __init__(
        self,
        runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    ) -> None:
        """Configure an injected process runner for hermetic tests."""
        self._runner = runner

    def snapshot(self, case: str, destinations: Sequence[str]) -> StabilitySnapshot:
        """Collect one observation and validate exact selected endpoints."""
        selected = _allowed_destinations(case, destinations)
        sinks = _rows(json_command(["/usr/bin/pactl", "-f", "json", "list", "sinks"], self._runner))
        inputs = _rows(
            json_command(["/usr/bin/pactl", "-f", "json", "list", "sink-inputs"], self._runner)
        )
        graph = _rows(json_command(["/usr/bin/pw-dump"], self._runner))
        connected = _connected_count(
            run_command(["/usr/bin/bluetoothctl", "devices", "Connected"], self._runner)
        )
        destination_rows = [row for row in sinks if row.get("description") in selected]
        descriptions = [row.get("description") for row in destination_rows]
        if len(destination_rows) != len(selected) or set(descriptions) != set(selected):
            raise DiagnosticError("selected destination is absent or ambiguous")
        destination_names = tuple(row.get("name") for row in destination_rows)
        if any(not isinstance(item, str) for item in destination_names) or len(
            set(destination_names)
        ) != len(selected):
            raise DiagnosticError("selected destination identity is absent or duplicated")
        destination_nodes = [
            row
            for row in graph
            if _props(row).get("node.name") in destination_names and type(row.get("id")) is int
        ]
        if len(destination_nodes) != len(selected) or len(
            {row["id"] for row in destination_nodes}
        ) != len(selected):
            raise DiagnosticError("selected destination node is absent or duplicated")
        destination_ids = {row["id"] for row in destination_nodes}
        sink_names_by_index = {
            row.get("index"): row.get("name")
            for row in sinks
            if type(row.get("index")) is int and isinstance(row.get("name"), str)
        }
        sources = [
            row
            for row in inputs
            if isinstance(row.get("properties"), dict)
            and row["properties"].get("api.bluez5.profile") == "a2dp-source"
        ]
        if case in _SOURCE_CASES and len(sources) != 1:
            raise DiagnosticError("Bluetooth source is absent or ambiguous")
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
            sink_names_by_index.get(source.get("sink"))
            if source and source.get("sink") is not None
            else None
        )
        source_node_ids = {
            row.get("id")
            for row in graph
            if _props(row).get("api.bluez5.profile") == "a2dp-source"
            and _props(row).get("media.class") in {"Stream/Output/Audio", "Audio/Source"}
            and source_serial is not None
            and str(_props(row).get("object.serial")) == str(source_serial)
            and type(row.get("id")) is int
        }
        source_node_id = next(iter(source_node_ids), None) if len(source_node_ids) == 1 else None
        active_links = [
            row
            for row in graph
            if row.get("type") == "PipeWire:Interface:Link"
            and row.get("info", {}).get("state") == "active"
        ]
        active_destination_ids = {
            row.get("info", {}).get("input-node-id")
            for row in active_links
            if row.get("info", {}).get("input-node-id") in destination_ids
            and (
                case == "local-dual" or row.get("info", {}).get("output-node-id") == source_node_id
            )
        }
        active_destination_count = len(active_destination_ids)
        direct_source_links = sum(
            row.get("info", {}).get("output-node-id") == source_node_id
            and row.get("info", {}).get("input-node-id") in destination_ids
            for row in active_links
        )
        selected_target = destination_names[0] if len(destination_names) == 1 else None
        target_matches = (
            source_target == selected_target if selected_target else source_target is not None
        )
        topology_verified = (
            case in {"phone-internal", "phone-sony"}
            and source_node_id is not None
            and target_matches
            and active_destination_count == 1
            and direct_source_links >= 2
        )
        reason = None if topology_verified else "exact-end-to-end-topology-unverified"
        pw_top = run_command(["/usr/bin/pw-top", "-b", "-n", "1"], self._runner)
        counters = _pw_top_errors(pw_top, graph)
        tracked_rows = [row for row in graph if row.get("id") in source_node_ids | destination_ids]
        error_counters = None
        if (
            counters is not None
            and tracked_rows
            and all(row.get("id") in counters for row in tracked_rows)
        ):
            error_counters = tuple(
                sorted(
                    (
                        (row.get("id"), _props(row).get("object.serial")),
                        counters[row["id"]],
                    )
                    for row in tracked_rows
                )
            )
        default = run_command(["/usr/bin/pactl", "get-default-sink"], self._runner).strip()
        running = sum(row.get("state") == "RUNNING" for row in sinks)
        return StabilitySnapshot(
            source_count=len(sources),
            source_identity=source_identity,
            source_target=source_target,
            active_destination_count=active_destination_count,
            topology_verified=topology_verified,
            topology_unknown_reason=reason,
            connected_bluetooth=connected,
            running_sinks=running,
            default_sink=default or None,
            error_counters=error_counters,
        )


def summarize(
    case: str,
    snapshots: Sequence[StabilitySnapshot],
    duration_seconds: float,
) -> StabilitySummary:
    """Aggregate snapshots without exposing identities or raw command output."""
    if not snapshots or case not in CASES:
        raise DiagnosticError("at least one snapshot and an allowed case are required")
    present = [item.source_count == 1 for item in snapshots]
    identities = [item.source_identity for item in snapshots]
    targets = [item.source_target for item in snapshots]
    topologies = [
        (item.active_destination_count, item.topology_verified, item.topology_unknown_reason)
        for item in snapshots
    ]
    known_counters = [item.error_counters for item in snapshots if item.error_counters is not None]
    error_delta = None
    error_coverage = len(known_counters) == len(snapshots) and len(snapshots) >= 2
    if error_coverage:
        deltas: list[int] = []
        for previous, current in zip(known_counters, known_counters[1:], strict=False):
            previous_map = dict(previous)
            current_map = dict(current)
            if previous_map.keys() != current_map.keys() or any(
                current_map[key] < previous_map[key] for key in previous_map
            ):
                error_coverage = False
                break
            deltas.append(sum(current_map[key] - previous_map[key] for key in previous_map))
        if error_coverage:
            error_delta = sum(deltas)
    return StabilitySummary(
        case=case,
        samples=len(snapshots),
        source_present_samples=sum(present),
        source_disappearance_events=sum(
            previous and not current
            for previous, current in zip(present, present[1:], strict=False)
        ),
        source_identity_changes=_consecutive_changes(identities),
        source_ambiguous_samples=sum(item.source_count > 1 for item in snapshots),
        target_changes=_consecutive_changes(targets),
        topology_changes=_consecutive_changes(topologies),
        topology_verified_samples=sum(item.topology_verified for item in snapshots),
        topology_unknown_samples=sum(not item.topology_verified for item in snapshots),
        connected_min=min(item.connected_bluetooth for item in snapshots),
        connected_max=max(item.connected_bluetooth for item in snapshots),
        running_sink_min=min(item.running_sinks for item in snapshots),
        running_sink_max=max(item.running_sinks for item in snapshots),
        destination_coverage_min=min(item.active_destination_count for item in snapshots),
        destination_coverage_max=max(item.active_destination_count for item in snapshots),
        error_delta=error_delta,
        error_coverage=error_coverage,
        default_changed=len({item.default_sink for item in snapshots}) > 1,
        duration_seconds=duration_seconds,
    )


def run_diagnostic(
    case: str, destinations: Sequence[str], seconds: int, interval: float
) -> StabilitySummary:
    """Run a bounded read-only diagnostic session and return aggregates."""
    selected = _allowed_destinations(case, destinations)
    if not 90 <= seconds <= 120 or not 0.2 <= interval <= 10:
        raise DiagnosticError("duration or interval is outside the safe bounds")
    collector = BluetoothSnapshotCollector()
    started = time.monotonic()
    snapshots: list[StabilitySnapshot] = []
    while time.monotonic() - started < seconds:
        snapshots.append(collector.snapshot(case, selected))
        time.sleep(interval)
    return summarize(case, snapshots, time.monotonic() - started)


def main() -> int:
    """Run the user-facing aggregate-only diagnostic command."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", choices=CASES, required=True)
    parser.add_argument("--destination", action="append", required=True)
    parser.add_argument("--seconds", type=int, default=90)
    parser.add_argument("--interval", type=float, default=2.0)
    args = parser.parse_args()
    try:
        result = run_diagnostic(args.case, args.destination, args.seconds, args.interval)
    except DiagnosticError as error:
        print(f"diagnostic failed safely: {error}")
        return 1
    print(json.dumps(result.__dict__, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
