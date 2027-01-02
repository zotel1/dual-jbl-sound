"""Pure parsers for raw BlueZ and PipeWire Bluetooth input snapshots."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

from dual_jbl_sound.bluetooth_input import A2DP_SINK_UUID, BluetoothInputSelection
from dual_jbl_sound.bluetooth_input_adapter import (
    BluetoothInputAdapter,
    BlueZTransportRecord,
    PipeWireSourceRecord,
)
from dual_jbl_sound.pcm_bridge_types import BridgeTarget

DEVICE_INTERFACE = "org.bluez.Device1"
TRANSPORT_INTERFACE = "org.bluez.MediaTransport1"


class BluetoothSnapshotError(ValueError):
    """Represent malformed, ambiguous, or stale raw graph data."""


class RawBlueZReader(Protocol):
    """Read one raw ObjectManager-shaped BlueZ snapshot."""

    def read(self) -> Mapping[str, Mapping[str, Mapping[str, Any]]]:
        """Return a fresh raw BlueZ snapshot."""


class RawPipeWireReader(Protocol):
    """Read one raw pw-dump-shaped PipeWire snapshot."""

    def read(self) -> Sequence[Mapping[str, Any]]:
        """Return a fresh raw PipeWire graph snapshot."""


@dataclass(frozen=True)
class TrustedRouteSnapshot:
    """Carry route sink identity supplied by an already validated owner."""

    sink_name: str = field(repr=False)
    sink_id: int = field(repr=False)
    sink_serial: int = field(repr=False)
    route_token: str = field(repr=False)

    def __post_init__(self) -> None:
        """Validate the trusted route values without exposing them in repr."""
        if not all(
            isinstance(value, str) and value for value in (self.sink_name, self.route_token)
        ):
            raise ValueError("Trusted route snapshot is incomplete.")
        if type(self.sink_id) is not int or self.sink_id < 0:
            raise ValueError("Trusted sink ID is invalid.")
        if type(self.sink_serial) is not int or self.sink_serial < 0:
            raise ValueError("Trusted sink serial is invalid.")


def _props(item: Mapping[str, Any]) -> Mapping[str, Any]:
    """Return one pw-dump object's property map."""
    info = item.get("info")
    if not isinstance(info, Mapping) or not isinstance(info.get("props"), Mapping):
        raise BluetoothSnapshotError("PipeWire object properties are malformed.")
    return info["props"]


def _typed_id(value: Any, message: str) -> int:
    """Validate a non-negative builtin integer graph identity."""
    if type(value) is not int or value < 0:
        raise BluetoothSnapshotError(message)
    return value


def _port_direction(info: Mapping[str, Any], props: Mapping[str, Any]) -> str:
    """Normalize real PipeWire input/output and legacy in/out directions."""
    info_value = info.get("direction")
    props_value = props.get("port.direction")
    normalized = {"input": "in", "output": "out"}.get(info_value, info_value)
    fallback = {"input": "in", "output": "out"}.get(props_value, props_value)
    if normalized is not None and fallback is not None and normalized != fallback:
        raise BluetoothSnapshotError("Bluetooth port directions disagree.")
    if normalized not in {"in", "out"} and fallback not in {"in", "out"}:
        raise BluetoothSnapshotError("Bluetooth port direction is unknown.")
    return normalized if normalized in {"in", "out"} else fallback


def _connected(value: Any) -> bool:
    """Accept builtin and normalized dbus-python Boolean true values only."""
    if type(value) is bool:
        return value
    return type(value).__name__ == "Boolean" and bool(value)


def parse_bluez_objects(
    objects: Mapping[str, Mapping[str, Mapping[str, Any]]], device_path: str
) -> BlueZTransportRecord:
    """Resolve one connected Device1 and its unique local A2DP transport."""
    device = objects.get(device_path)
    if not isinstance(device, Mapping):
        raise BluetoothSnapshotError("Selected Bluetooth device is absent.")
    device_props = device.get(DEVICE_INTERFACE)
    if not isinstance(device_props, Mapping) or not _connected(device_props.get("Connected")):
        raise BluetoothSnapshotError("Selected Bluetooth device is not connected.")
    matches: list[BlueZTransportRecord] = []
    for path, interfaces in objects.items():
        if not isinstance(path, str) or not isinstance(interfaces, Mapping):
            continue
        props = interfaces.get(TRANSPORT_INTERFACE)
        if not isinstance(props, Mapping):
            continue
        if props.get("Device") != device_path or props.get("UUID") != A2DP_SINK_UUID:
            continue
        if not isinstance(props.get("State"), str):
            raise BluetoothSnapshotError("Bluetooth transport state is malformed.")
        matches.append(BlueZTransportRecord(device_path, path, A2DP_SINK_UUID, props["State"]))
    if len(matches) != 1:
        raise BluetoothSnapshotError("Selected Bluetooth A2DP transport is absent or ambiguous.")
    return matches[0]


def parse_pipewire_objects(
    objects: Sequence[Mapping[str, Any]],
    device_path: str,
    stream_name: str,
    route: TrustedRouteSnapshot,
) -> PipeWireSourceRecord:
    """Resolve one exact Bluetooth source, owned sink, ports, and active links."""
    if not isinstance(objects, Sequence) or isinstance(objects, (str, bytes)):
        raise BluetoothSnapshotError("PipeWire snapshot is malformed.")
    nodes = [item for item in objects if str(item.get("type", "")).endswith(":Node")]
    devices = [item for item in objects if str(item.get("type", "")).endswith(":Device")]
    source_nodes = [
        item
        for item in nodes
        if _props(item).get("node.name") == stream_name
        and _props(item).get("media.class") == "Stream/Output/Audio"
        and _props(item).get("api.bluez5.profile") == "a2dp-source"
    ]
    if len(source_nodes) != 1:
        raise BluetoothSnapshotError("Bluetooth source node is absent or ambiguous.")
    source = source_nodes[0]
    source_props = _props(source)
    source_id = _typed_id(source.get("id"), "Bluetooth source node ID is invalid.")
    source_serial = _typed_id(
        source_props.get("object.serial"), "Bluetooth source serial is invalid."
    )
    device_id = _typed_id(source_props.get("device.id"), "Bluetooth source device ID is invalid.")
    matching_devices = [
        item
        for item in devices
        if item.get("id") == device_id
        and _props(item).get("device.api") == "bluez5"
        and _props(item).get("api.bluez5.path") == device_path
        and _typed_id(_props(item).get("object.serial"), "Bluetooth Device serial is invalid.") >= 0
    ]
    if len(matching_devices) != 1:
        raise BluetoothSnapshotError("Bluetooth source Device join is absent or ambiguous.")
    sinks = [
        item
        for item in nodes
        if item.get("id") == route.sink_id
        and _props(item).get("node.name") == route.sink_name
        and _props(item).get("media.class") == "Audio/Sink"
        and _typed_id(_props(item).get("object.serial"), "Owned sink serial is invalid.")
        == route.sink_serial
    ]
    if len(sinks) != 1:
        raise BluetoothSnapshotError("Owned route sink is absent or ambiguous.")
    sink_id = route.sink_id
    stream_ports = _ports_for_node(objects, source_id, "out")
    sink_ports = _ports_for_node(objects, sink_id, "in")
    expected = {(stream_ports[0], sink_ports[0]), (stream_ports[1], sink_ports[1])}
    links = _active_links(objects, set(stream_ports + sink_ports), source_id, sink_id)
    if len(links) != 2 or set(links) != expected:
        raise BluetoothSnapshotError("Bluetooth source links are absent or unsafe.")
    return PipeWireSourceRecord(
        device_path,
        stream_name,
        source_id,
        source_serial,
        "Stream/Output/Audio",
        "a2dp-source",
        route.sink_name,
        route.route_token,
        True,
        True,
        stream_ports,
        sink_ports,
        links,
    )


def _ports_for_node(
    objects: Sequence[Mapping[str, Any]], node_id: int, direction: str
) -> tuple[int, int]:
    """Resolve one distinct FL and FR port pair for a node."""
    found: dict[str, int] = {}
    for item in objects:
        if not str(item.get("type", "")).endswith(":Port"):
            continue
        info = item.get("info")
        if not isinstance(info, Mapping):
            raise BluetoothSnapshotError("Bluetooth port info is malformed.")
        props = _props(item)
        actual_direction = _port_direction(info, props)
        if props.get("node.id") != node_id or actual_direction != direction:
            continue
        channel = props.get("audio.channel")
        if channel not in {"FL", "FR"} or channel in found:
            raise BluetoothSnapshotError("Bluetooth channel ports are ambiguous.")
        found[channel] = _typed_id(item.get("id"), "Bluetooth port ID is invalid.")
    if set(found) != {"FL", "FR"} or len(set(found.values())) != 2:
        raise BluetoothSnapshotError("Bluetooth channel ports are incomplete.")
    return found["FL"], found["FR"]


def _active_links(
    objects: Sequence[Mapping[str, Any]],
    ports: set[int],
    source_node_id: int,
    sink_node_id: int,
) -> tuple[tuple[int, int], ...]:
    """Return exactly active links touching the source or owned sink ports."""
    links: list[tuple[int, int]] = []
    for item in objects:
        if not str(item.get("type", "")).endswith(":Link"):
            continue
        info = item.get("info")
        if not isinstance(info, Mapping):
            raise BluetoothSnapshotError("Bluetooth link info is malformed.")
        output = _typed_id(info.get("output-port-id"), "Bluetooth link output is invalid.")
        input_port = _typed_id(info.get("input-port-id"), "Bluetooth link input is invalid.")
        output_node = _typed_id(
            info.get("output-node-id"), "Bluetooth link output node is invalid."
        )
        input_node = _typed_id(info.get("input-node-id"), "Bluetooth link input node is invalid.")
        state = info.get("state")
        if {output, input_port} & ports:
            if state != "active":
                raise BluetoothSnapshotError("Bluetooth graph link state is not active.")
            if output_node != source_node_id or input_node != sink_node_id:
                raise BluetoothSnapshotError("Bluetooth graph link endpoints are unsafe.")
            links.append((output, input_port, output_node, input_node))
    return tuple((output, input_port) for output, input_port, _, _ in sorted(links))


class RawBluetoothInputAdapter:
    """Adapt raw injected snapshots through the existing read-only adapter."""

    def __init__(
        self,
        bluez: RawBlueZReader,
        pipewire: RawPipeWireReader,
        target: BridgeTarget,
        route: TrustedRouteSnapshot,
        stream_name: str,
        route_validator: Callable[[BridgeTarget], bool],
    ) -> None:
        """Configure raw readers and one trusted route snapshot."""
        if route.sink_name != target.sink_name or route.route_token != target.route_handle:
            raise ValueError("Trusted route does not match bridge target.")
        self._bluez = bluez
        self._pipewire = pipewire
        self._route = route
        self._target = target
        self._stream_name = stream_name
        self._validator = route_validator

    def read(self, selection: BluetoothInputSelection):
        """Parse fresh raw snapshots and return a domain observation or none."""
        try:
            if selection.device_path == "":
                return None
            if not self._validator(self._target):
                return None
            transport = parse_bluez_objects(self._bluez.read(), selection.device_path)
            source = parse_pipewire_objects(
                self._pipewire.read(), selection.device_path, self._stream_name, self._route
            )
            if not self._validator(self._target):
                return None
            adapter = BluetoothInputAdapter(
                _RecordReader(transport),
                _RecordReader(source),
                self._target,
                self._stream_name,
                lambda _: True,
            )
            return adapter.read(selection)
        except Exception:
            return None


class _RecordReader:
    """Provide one already-parsed record through the adapter reader protocol."""

    def __init__(self, record: object) -> None:
        """Store one record for a single adapter conversion."""
        self._record = record

    def read(self, *args: object):
        """Return the injected parsed record."""
        return (self._record,) if isinstance(self._record, BlueZTransportRecord) else self._record
