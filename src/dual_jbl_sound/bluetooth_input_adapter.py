"""Read-only adapters for correlating BlueZ and PipeWire Bluetooth input."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Protocol

from dual_jbl_sound.bluetooth_input import (
    A2DP_SINK_UUID,
    A2DP_SOURCE_UUID,
    BluetoothInputObservation,
    BluetoothInputSelection,
    BluetoothInputSession,
    BluetoothInputSnapshot,
    BluetoothTransportIdentity,
    PipeWireStreamIdentity,
)
from dual_jbl_sound.pcm_bridge_types import BridgeTarget


class BluetoothInputAdapterError(RuntimeError):
    """Represent malformed or unsafe read-only adapter data."""


@dataclass(frozen=True)
class BlueZTransportRecord:
    """Represent one allowlisted MediaTransport1 record from an injected reader."""

    device_path: str = field(repr=False)
    transport_path: str = field(repr=False)
    uuid: str = field(repr=False)
    state: str = field(repr=False)

    def __post_init__(self) -> None:
        """Validate transport identity fields without exposing them publicly."""
        if not all(
            isinstance(value, str) and value
            for value in (self.device_path, self.transport_path, self.uuid, self.state)
        ):
            raise ValueError("BlueZ transport record is incomplete.")
        if self.uuid not in {A2DP_SOURCE_UUID, A2DP_SINK_UUID}:
            raise ValueError("BlueZ transport is not A2DP.")


class BlueZTransportReader(Protocol):
    """Read selected BlueZ transports without changing Bluetooth state."""

    def read(self, device_path: str) -> tuple[BlueZTransportRecord, ...]:
        """Return fresh records for exactly one resolved Device1 path."""


@dataclass(frozen=True)
class PipeWireSourceRecord:
    """Represent one exact source stream and route graph snapshot."""

    device_path: str = field(repr=False)
    stream_name: str = field(repr=False)
    node_id: int = field(repr=False)
    object_serial: int = field(repr=False)
    media_class: str = field(repr=False)
    bluez_profile: str = field(repr=False)
    target_identity: str = field(repr=False)
    route_token: str = field(repr=False)
    active: bool = field(repr=False)
    route_active: bool = field(repr=False)
    stream_ports: tuple[int, int] = field(repr=False)
    sink_ports: tuple[int, int] = field(repr=False)
    links: tuple[tuple[int, int], ...] = field(repr=False)

    def __post_init__(self) -> None:
        """Validate the graph snapshot shape and numeric port identities."""
        if not all(
            isinstance(value, str) and value
            for value in (
                self.device_path,
                self.stream_name,
                self.media_class,
                self.bluez_profile,
                self.target_identity,
                self.route_token,
            )
        ):
            raise ValueError("PipeWire source record is incomplete.")
        if type(self.node_id) is not int or self.node_id < 0:
            raise ValueError("PipeWire node ID is invalid.")
        if type(self.object_serial) is not int or self.object_serial < 0:
            raise ValueError("PipeWire object serial is invalid.")
        if len(self.stream_ports) != 2 or len(self.sink_ports) != 2:
            raise ValueError("PipeWire source ports are invalid.")
        if any(type(port) is not int or port < 0 for port in self.stream_ports + self.sink_ports):
            raise ValueError("PipeWire source ports are invalid.")
        if any(
            not isinstance(link, tuple)
            or len(link) != 2
            or any(type(port) is not int or port < 0 for port in link)
            for link in self.links
        ):
            raise ValueError("PipeWire links are invalid.")


class PipeWireSourceReader(Protocol):
    """Read one exact PipeWire source graph without mutating links."""

    def read(self, target: BridgeTarget, stream_name: str) -> PipeWireSourceRecord | None:
        """Return a fresh owned source record or no unambiguous source."""


class BluetoothInputAdapter:
    """Transform fresh BlueZ and PipeWire snapshots into a safe domain observation."""

    def __init__(
        self,
        bluez: BlueZTransportReader,
        pipewire: PipeWireSourceReader,
        target: BridgeTarget,
        stream_name: str,
        route_validator: Callable[[BridgeTarget], bool],
    ) -> None:
        """Configure read-only providers and one exact owned route target."""
        if not target.route_handle or not target.sink_name or not target.mode:
            raise ValueError("Owned bridge target is incomplete.")
        if not isinstance(stream_name, str) or not stream_name:
            raise ValueError("PipeWire stream name is required.")
        self._bluez = bluez
        self._pipewire = pipewire
        self._target = target
        self._stream_name = stream_name
        self._route_validator = route_validator

    def read(self, selection: BluetoothInputSelection) -> BluetoothInputObservation | None:
        """Read one exact source observation or return none for absence/ambiguity."""
        try:
            if (
                selection.device_path == ""
                or selection.target_identity != self._target.sink_name
                or selection.route_token != self._target.route_handle
            ):
                return None
            if not self._route_validator(self._target):
                return None
            transports = self._bluez.read(selection.device_path)
            if len(transports) != 1:
                return None
            transport = transports[0]
            if transport.device_path != selection.device_path:
                return None
            source = self._pipewire.read(self._target, self._stream_name)
            if source is None or not self._valid_graph(selection, transport, source):
                return None
            if not self._route_validator(self._target):
                return None
            return BluetoothInputObservation(
                selection.device_selector,
                BluetoothTransportIdentity(
                    transport.device_path, transport.transport_path, transport.uuid
                ),
                transport.state,
                PipeWireStreamIdentity(
                    source.node_id,
                    source.object_serial,
                    source.device_path,
                    source.media_class,
                    source.bluez_profile,
                    source.target_identity,
                    source.route_token,
                    True,
                    source.active,
                ),
            )
        except BluetoothInputAdapterError:
            raise
        except Exception as error:
            raise BluetoothInputAdapterError("Bluetooth input snapshot is malformed.") from error

    def _valid_graph(
        self,
        selection: BluetoothInputSelection,
        transport: BlueZTransportRecord,
        source: PipeWireSourceRecord,
    ) -> bool:
        """Require exact source, route, ports, and two active stereo links."""
        expected_links = {
            (source.stream_ports[0], source.sink_ports[0]),
            (source.stream_ports[1], source.sink_ports[1]),
        }
        return (
            source.device_path == transport.device_path == selection.device_path
            and source.stream_name == self._stream_name
            and source.media_class == "Stream/Output/Audio"
            and source.bluez_profile == "a2dp-source"
            and source.target_identity == self._target.sink_name == selection.target_identity
            and source.route_token == self._target.route_handle == selection.route_token
            and source.route_active
            and source.active
            and len(source.links) == 2
            and set(source.links) == expected_links
        )


class BluetoothInputCoordinator:
    """Refresh the pure session from read-only providers and stop only its owner."""

    def __init__(self, adapter: BluetoothInputAdapter, session: BluetoothInputSession) -> None:
        """Configure one read-only adapter and one owned lifecycle session."""
        self._adapter = adapter
        self._session = session

    def refresh(self, selection: BluetoothInputSelection) -> BluetoothInputSnapshot:
        """Convert adapter absence or malformed data into fail-closed session loss."""
        try:
            observation = self._adapter.read(selection)
        except BluetoothInputAdapterError:
            observation = None
        return self._session.observe(selection, observation)

    def stop(self, selection: BluetoothInputSelection) -> BluetoothInputSnapshot:
        """Stop the current owned session using its exact selection token."""
        return self._session.stop(selection)
