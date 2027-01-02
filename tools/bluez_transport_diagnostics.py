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
CASE_ROLES = {
    "local-dual": ("output-a", "output-b"),
    "phone-internal": ("phone",),
    "phone-sony": ("phone", "output-a"),
    "phone-dual": ("phone", "output-a", "output-b"),
}
A2DP_SOURCE_UUID = "0000110a-0000-1000-8000-00805f9b34fb"
A2DP_SINK_UUID = "0000110b-0000-1000-8000-00805f9b34fb"
TRANSPORT_INTERFACE = "org.bluez.MediaTransport1"
DEVICE_INTERFACE = "org.bluez.Device1"


class TransportDiagnosticError(RuntimeError):
    """Represent a bounded read-only BlueZ diagnostic failure."""


@dataclass(frozen=True)
class TransportObservation:
    """Store one selected transport without exposing object paths."""

    identity: tuple[str, str, str]
    device_role: str
    profile: str | None
    state: str | None
    codec: int | None
    delay_tenth_ms: int | None


@dataclass(frozen=True)
class TransportSnapshot:
    """Store selected MediaTransport1 observations for one sample."""

    transports: tuple[TransportObservation, ...]
    expected_roles: tuple[str, ...]
    missing_roles: tuple[str, ...]
    object_manager_ok: bool


@dataclass(frozen=True)
class TransportSummary:
    """Aggregate transport state without object paths or private metadata."""

    case: str
    samples: int
    object_manager_coverage: bool
    transport_samples: int
    missing_role_samples: dict[str, int]
    profile_counts: dict[str, int]
    state_counts: dict[str, int]
    state_transition_count: int
    codec_change_count: int
    delay_change_count: int
    identity_change_count: int
    delay_coverage_by_role: dict[str, bool]
    delay_ranges_by_role: dict[str, tuple[int | None, int | None]]
    duration_seconds: float


def _to_plain(value: Any) -> Any:
    """Convert dbus-python values into builtin values without retaining wrappers."""
    if value is None:
        return None
    if isinstance(value, Mapping):
        return {str(key): _to_plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_to_plain(item) for item in value]
    if isinstance(value, bool):
        return bool(value)
    if isinstance(value, int):
        return int(value)
    if isinstance(value, float):
        return float(value)
    if isinstance(value, str):
        return str(value)
    if isinstance(value, bytes):
        return bytes(value)
    return str(value)


class SystemBlueZObjectManager:
    """Read BlueZ's official ObjectManager without changing device state."""

    def __init__(self, timeout_seconds: float = 3.0) -> None:
        """Configure one finite D-Bus call timeout."""
        if not 0 < timeout_seconds <= 10:
            raise ValueError("timeout_seconds must be between 0 and 10")
        self._timeout_seconds = timeout_seconds

    def __call__(self) -> Mapping[str, Mapping[str, Mapping[str, Any]]]:
        """Return one `GetManagedObjects` snapshot from the system bus."""
        try:
            import dbus
        except ImportError as error:
            raise TransportDiagnosticError("system Python lacks dbus-python") from error
        try:
            bus = dbus.SystemBus()
            root = bus.get_object("org.bluez", "/")
            manager = dbus.Interface(root, "org.freedesktop.DBus.ObjectManager")
            result = manager.GetManagedObjects(timeout=self._timeout_seconds)
            return _to_plain(result)
        except Exception as error:
            raise TransportDiagnosticError("BlueZ ObjectManager read failed") from error


def _profile(uuid: str | None) -> str | None:
    """Map only known UUIDs to profile context, not application direction."""
    if uuid == A2DP_SOURCE_UUID:
        return "uuid-110a"
    if uuid == A2DP_SINK_UUID:
        return "uuid-110b"
    return None


def _select_devices(
    objects: Mapping[str, Mapping[str, Mapping[str, Any]]],
    selectors: Mapping[str, str],
    expected_roles: Sequence[str],
) -> dict[str, str | None]:
    """Resolve each explicit role to one Device1 path when it is present."""
    selected: dict[str, str | None] = {}
    for role in expected_roles:
        label = selectors.get(role)
        if not isinstance(label, str) or not label.strip():
            raise TransportDiagnosticError("selected device role is missing")
        matches = []
        for path, interfaces in objects.items():
            props = interfaces.get(DEVICE_INTERFACE, {})
            if not isinstance(props, Mapping):
                continue
            if props.get("Alias") == label or props.get("Name") == label:
                matches.append(path)
        if len(matches) > 1:
            raise TransportDiagnosticError("selected device role is absent or ambiguous")
        selected[role] = matches[0] if matches else None
    present = [path for path in selected.values() if path is not None]
    if len(set(present)) != len(present):
        raise TransportDiagnosticError("selected device roles resolve to duplicate devices")
    return selected


def parse_snapshot(
    objects: Mapping[str, Mapping[str, Mapping[str, Any]]],
    selectors: Mapping[str, str] | None = None,
    case: str = "phone-dual",
) -> TransportSnapshot:
    """Parse selected MediaTransport1 properties with explicit device roles."""
    if case not in CASES:
        raise TransportDiagnosticError("case is not allowed")
    expected_roles = CASE_ROLES[case]
    if not isinstance(objects, Mapping):
        raise TransportDiagnosticError("BlueZ ObjectManager root is invalid")
    selectors = selectors or {role: role for role in expected_roles}
    devices = _select_devices(objects, selectors, expected_roles)
    observations: list[TransportObservation] = []
    for path, interfaces in objects.items():
        props = interfaces.get(TRANSPORT_INTERFACE, {})
        if not isinstance(path, str) or not isinstance(props, Mapping):
            continue
        device = props.get("Device")
        uuid = props.get("UUID")
        if not isinstance(device, str) or not isinstance(uuid, str):
            continue
        roles = [
            role
            for role, device_path in devices.items()
            if device_path is not None and device_path == device
        ]
        if len(roles) != 1 or _profile(uuid) is None:
            continue
        codec = props.get("Codec")
        delay = props.get("Delay")
        state = props.get("State")
        observations.append(
            TransportObservation(
                identity=(path, device, uuid),
                device_role=roles[0],
                profile=_profile(uuid),
                state=state if isinstance(state, str) else None,
                codec=codec if type(codec) is int and codec >= 0 else None,
                delay_tenth_ms=delay if type(delay) is int and delay >= 0 else None,
            )
        )
    observations.sort(key=lambda item: item.identity)
    present_roles = {item.device_role for item in observations}
    return TransportSnapshot(
        transports=tuple(observations),
        expected_roles=tuple(expected_roles),
        missing_roles=tuple(role for role in expected_roles if role not in present_roles),
        object_manager_ok=True,
    )


class BlueZTransportCollector:
    """Collect selected BlueZ transport snapshots through ObjectManager."""

    def __init__(
        self,
        case: str,
        selectors: Mapping[str, str],
        provider: Callable[[], Mapping[str, Mapping[str, Mapping[str, Any]]]] | None = None,
    ) -> None:
        """Configure one allowlisted case and explicit device selectors."""
        if case not in CASES or set(selectors) != set(CASE_ROLES[case]):
            raise TransportDiagnosticError("device selectors do not match the case")
        self._case = case
        self._selectors = dict(selectors)
        self._provider = provider or SystemBlueZObjectManager()

    def snapshot(self) -> TransportSnapshot:
        """Read one ObjectManager snapshot without acquiring transports."""
        objects = self._provider()
        return parse_snapshot(objects, self._selectors, self._case)


def summarize(
    case: str,
    snapshots: Sequence[TransportSnapshot],
    duration_seconds: float,
) -> TransportSummary:
    """Aggregate states, changes, roles, and delay values by selected role."""
    if case not in CASES or len(snapshots) < 2:
        raise TransportDiagnosticError("case is invalid or fewer than two samples were provided")
    states = Counter(
        observation.state or "unknown"
        for snapshot in snapshots
        for observation in snapshot.transports
    )
    profiles = Counter(
        observation.profile or "unknown"
        for snapshot in snapshots
        for observation in snapshot.transports
    )
    state_changes = codec_changes = delay_changes = identity_changes = 0
    for previous, current in zip(snapshots, snapshots[1:], strict=False):
        before = {item.identity: item for item in previous.transports}
        after = {item.identity: item for item in current.transports}
        for key in before.keys() & after.keys():
            state_changes += before[key].state != after[key].state
            codec_changes += before[key].codec != after[key].codec
            delay_changes += before[key].delay_tenth_ms != after[key].delay_tenth_ms
        identity_changes += len(before.keys() ^ after.keys())
    ranges: dict[str, tuple[int | None, int | None]] = {}
    coverage: dict[str, bool] = {}
    for role in CASE_ROLES[case]:
        values = [
            item.delay_tenth_ms
            for snapshot in snapshots
            for item in snapshot.transports
            if item.device_role == role and item.delay_tenth_ms is not None
        ]
        complete = all(
            any(item.device_role == role for item in snapshot.transports)
            and all(
                item.delay_tenth_ms is not None
                for item in snapshot.transports
                if item.device_role == role
            )
            for snapshot in snapshots
        )
        coverage[role] = complete and bool(values)
        ranges[role] = (min(values), max(values)) if values else (None, None)
    missing = Counter(role for snapshot in snapshots for role in snapshot.missing_roles)
    return TransportSummary(
        case=case,
        samples=len(snapshots),
        object_manager_coverage=all(item.object_manager_ok for item in snapshots),
        transport_samples=sum(len(item.transports) for item in snapshots),
        missing_role_samples=dict(missing),
        profile_counts=dict(profiles),
        state_counts=dict(states),
        state_transition_count=state_changes,
        codec_change_count=codec_changes,
        delay_change_count=delay_changes,
        identity_change_count=identity_changes,
        delay_coverage_by_role=coverage,
        delay_ranges_by_role=ranges,
        duration_seconds=duration_seconds,
    )


def _selectors(values: Sequence[str]) -> dict[str, str]:
    """Parse role=exact-device-label arguments without printing labels."""
    result: dict[str, str] = {}
    for value in values:
        role, separator, label = value.partition("=")
        if not separator or role not in {"phone", "output-a", "output-b"} or not label:
            raise TransportDiagnosticError("device selectors must be role=label")
        if role in result:
            raise TransportDiagnosticError("device selector role is duplicated")
        result[role] = label
    return result


def run_diagnostic(
    case: str, selectors: Mapping[str, str], seconds: int, interval: float
) -> TransportSummary:
    """Run a bounded ObjectManager-only diagnostic session."""
    if case not in CASES or not 90 <= seconds <= 120 or not 0.2 <= interval <= 10:
        raise TransportDiagnosticError("case, duration, or interval is outside safe bounds")
    collector = BlueZTransportCollector(case, selectors)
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
    parser.add_argument("--device", action="append", required=True, help="role=exact Alias or Name")
    parser.add_argument("--seconds", type=int, default=90)
    parser.add_argument("--interval", type=float, default=2.0)
    args = parser.parse_args()
    try:
        result = run_diagnostic(args.case, _selectors(args.device), args.seconds, args.interval)
    except TransportDiagnosticError as error:
        print(f"transport diagnostic failed safely: {error}")
        return 1
    print(json.dumps(result.__dict__, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
