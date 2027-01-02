"""Read-only aggregate diagnostics for BlueZ A2DP MediaTransport1 objects."""

from __future__ import annotations

import argparse
import json
import time
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

CASES = ("local-dual", "phone-internal", "phone-sony", "phone-dual")
A2DP_SOURCE_UUID = "0000110a-0000-1000-8000-00805f9b34fb"
A2DP_SINK_UUID = "0000110b-0000-1000-8000-00805f9b34fb"
TRANSPORT_INTERFACE = "org.bluez.MediaTransport1"


class TransportDiagnosticError(RuntimeError):
    """Represent a bounded read-only BlueZ diagnostic failure."""


@dataclass(frozen=True)
class TransportObservation:
    """Store one transport observation without exposing object paths."""

    identity: tuple[str, str]
    role: str | None
    state: str | None
    codec: int | None
    delay_tenth_ms: int | None


@dataclass(frozen=True)
class TransportSnapshot:
    """Store sanitized MediaTransport1 observations for one sample."""

    transports: tuple[TransportObservation, ...]
    object_manager_ok: bool


@dataclass(frozen=True)
class TransportSummary:
    """Aggregate transport state without object paths or private metadata."""

    case: str
    samples: int
    object_manager_coverage: bool
    transport_samples: int
    role_counts: dict[str, int]
    state_counts: dict[str, int]
    transition_count: int
    identity_change_count: int
    delay_coverage: bool
    delay_min_tenth_ms: int | None
    delay_max_tenth_ms: int | None
    duration_seconds: float


def _to_plain(value: Any) -> Any:
    """Convert dbus-python scalar/container values into plain Python values."""
    if isinstance(value, Mapping):
        return {str(key): _to_plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_to_plain(item) for item in value]
    if isinstance(value, (str, int, bool, float, bytes)) or value is None:
        return value
    return str(value)


class SystemBlueZObjectManager:
    """Read BlueZ's official ObjectManager without changing device state."""

    def __call__(self) -> Mapping[str, Mapping[str, Mapping[str, Any]]]:
        """Return one `GetManagedObjects` snapshot from the system bus."""
        try:
            import dbus
        except ImportError as error:
            raise TransportDiagnosticError("dbus-python is unavailable") from error
        try:
            bus = dbus.SystemBus()
            root = bus.get_object("org.bluez", "/")
            manager = dbus.Interface(root, "org.freedesktop.DBus.ObjectManager")
            return _to_plain(manager.GetManagedObjects())
        except Exception as error:
            raise TransportDiagnosticError("BlueZ ObjectManager read failed") from error


def _role(uuid: str | None) -> str | None:
    """Map only the documented A2DP UUIDs to redacted role labels."""
    if uuid == A2DP_SOURCE_UUID:
        return "a2dp-source"
    if uuid == A2DP_SINK_UUID:
        return "a2dp-sink"
    return None


def parse_snapshot(
    objects: Mapping[str, Mapping[str, Mapping[str, Any]]],
) -> TransportSnapshot:
    """Parse MediaTransport1 properties and reject ambiguous identity data."""
    observations: list[TransportObservation] = []
    for path, interfaces in objects.items():
        props = interfaces.get(TRANSPORT_INTERFACE)
        if not isinstance(path, str) or not isinstance(props, Mapping):
            continue
        uuid = props.get("UUID")
        device = props.get("Device")
        if not isinstance(uuid, str) or not isinstance(device, str):
            continue
        codec = props.get("Codec")
        delay = props.get("Delay")
        observations.append(
            TransportObservation(
                identity=(path, uuid),
                role=_role(uuid),
                state=props.get("State") if isinstance(props.get("State"), str) else None,
                codec=codec if type(codec) is int and codec >= 0 else None,
                delay_tenth_ms=delay if type(delay) is int and delay >= 0 else None,
            )
        )
    observations.sort(key=lambda item: item.identity)
    return TransportSnapshot(tuple(observations), True)


class BlueZTransportCollector:
    """Collect sanitized BlueZ transport snapshots through ObjectManager."""

    def __init__(
        self,
        provider: Callable[[], Mapping[str, Mapping[str, Mapping[str, Any]]]] | None = None,
    ) -> None:
        """Configure an injected provider or the system ObjectManager reader."""
        self._provider = provider or SystemBlueZObjectManager()

    def snapshot(self) -> TransportSnapshot:
        """Read one ObjectManager snapshot without acquiring transports."""
        objects = self._provider()
        if not isinstance(objects, Mapping):
            raise TransportDiagnosticError("BlueZ ObjectManager returned an invalid root")
        return parse_snapshot(objects)


def summarize(
    case: str,
    snapshots: Sequence[TransportSnapshot],
    duration_seconds: float,
) -> TransportSummary:
    """Aggregate states, transitions, roles, and documented delay values."""
    if case not in CASES or len(snapshots) < 2:
        raise TransportDiagnosticError("case is invalid or fewer than two samples were provided")
    states = Counter(
        observation.state or "unknown"
        for snapshot in snapshots
        for observation in snapshot.transports
    )
    roles = Counter(
        observation.role or "unknown"
        for snapshot in snapshots
        for observation in snapshot.transports
    )
    transitions = 0
    identity_changes = 0
    for previous, current in zip(snapshots, snapshots[1:], strict=False):
        before = {
            item.identity: (item.state, item.codec, item.delay_tenth_ms)
            for item in previous.transports
        }
        after = {
            item.identity: (item.state, item.codec, item.delay_tenth_ms)
            for item in current.transports
        }
        transitions += sum(before[key] != after[key] for key in before.keys() & after.keys())
        identity_changes += len(before.keys() ^ after.keys())
    delays = [
        item.delay_tenth_ms
        for snapshot in snapshots
        for item in snapshot.transports
        if item.delay_tenth_ms is not None
    ]
    delay_coverage = all(
        item.delay_tenth_ms is not None for snapshot in snapshots for item in snapshot.transports
    ) and bool(delays)
    return TransportSummary(
        case=case,
        samples=len(snapshots),
        object_manager_coverage=all(item.object_manager_ok for item in snapshots),
        transport_samples=sum(len(item.transports) for item in snapshots),
        role_counts=dict(roles),
        state_counts=dict(states),
        transition_count=transitions,
        identity_change_count=identity_changes,
        delay_coverage=delay_coverage,
        delay_min_tenth_ms=min(delays) if delays else None,
        delay_max_tenth_ms=max(delays) if delays else None,
        duration_seconds=duration_seconds,
    )


def run_diagnostic(case: str, seconds: int, interval: float) -> TransportSummary:
    """Run a bounded ObjectManager-only diagnostic session."""
    if case not in CASES or not 90 <= seconds <= 120 or not 0.2 <= interval <= 10:
        raise TransportDiagnosticError("case, duration, or interval is outside safe bounds")
    collector = BlueZTransportCollector()
    started = time.monotonic()
    snapshots: list[TransportSnapshot] = []
    while time.monotonic() - started < seconds:
        snapshots.append(collector.snapshot())
        time.sleep(interval)
    return summarize(case, snapshots, time.monotonic() - started)


def main() -> int:
    """Run the user-facing aggregate-only transport diagnostic."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", choices=CASES, required=True)
    parser.add_argument("--seconds", type=int, default=90)
    parser.add_argument("--interval", type=float, default=2.0)
    args = parser.parse_args()
    try:
        result = run_diagnostic(args.case, args.seconds, args.interval)
    except TransportDiagnosticError as error:
        print(f"transport diagnostic failed safely: {error}")
        return 1
    print(json.dumps(result.__dict__, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
