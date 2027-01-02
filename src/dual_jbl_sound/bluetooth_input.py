"""Fail-closed Bluetooth input session state machine.

This module contains no Bluetooth, D-Bus, PipeWire, or subprocess access. It
only correlates fresh observations supplied by an infrastructure adapter and
asks an injected owner to stop the route it owns when that correlation fails.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Protocol

A2DP_SOURCE_UUID = "0000110a-0000-1000-8000-00805f9b34fb"
A2DP_SINK_UUID = "0000110b-0000-1000-8000-00805f9b34fb"


class BluetoothInputError(RuntimeError):
    """Represent an invalid selection, observation, or owned cleanup failure."""


class BluetoothInputState(StrEnum):
    """Represent the lifecycle of one explicitly selected Bluetooth input."""

    WAITING = "waiting"
    ACTIVE = "active"
    LOST = "lost"
    STOPPED = "stopped"


@dataclass(frozen=True)
class BluetoothTransportIdentity:
    """Identify one observed MediaTransport1 instance in memory only."""

    device_path: str = field(repr=False)
    transport_path: str = field(repr=False)
    uuid: str = field(repr=False)

    def __post_init__(self) -> None:
        """Reject incomplete transport identities."""
        if not all(isinstance(value, str) and value for value in self.__dict__.values()):
            raise ValueError("Bluetooth transport identity is incomplete.")


@dataclass(frozen=True)
class PipeWireStreamIdentity:
    """Identify one observed PipeWire source stream and its owned target."""

    node_id: int = field(repr=False)
    object_serial: int = field(repr=False)
    device_path: str = field(repr=False)
    media_class: str = field(repr=False)
    bluez_profile: str = field(repr=False)
    target_identity: str = field(repr=False)
    route_token: str = field(repr=False)
    owned_by_session: bool = field(repr=False)
    active: bool = field(repr=False)

    def __post_init__(self) -> None:
        """Validate numeric identity and exact ownership fields."""
        if type(self.node_id) is not int or self.node_id < 0:
            raise ValueError("PipeWire node ID is invalid.")
        if type(self.object_serial) is not int or self.object_serial < 0:
            raise ValueError("PipeWire object serial is invalid.")
        if not all(
            isinstance(value, str) and value
            for value in (
                self.device_path,
                self.media_class,
                self.bluez_profile,
                self.target_identity,
                self.route_token,
            )
        ):
            raise ValueError("PipeWire stream ownership is incomplete.")
        if self.media_class != "Stream/Output/Audio":
            raise ValueError("PipeWire stream class is not an audio output stream.")
        if self.bluez_profile != "a2dp-source":
            raise ValueError("PipeWire stream is not an A2DP source stream.")


@dataclass(frozen=True)
class BluetoothInputObservation:
    """Combine one fresh A2DP transport and its exact PipeWire stream."""

    device_selector: str
    transport: BluetoothTransportIdentity
    transport_state: str
    stream: PipeWireStreamIdentity

    def __post_init__(self) -> None:
        """Validate the selected device label and observable transport state."""
        if not isinstance(self.device_selector, str) or not self.device_selector.strip():
            raise ValueError("Bluetooth device selector is required.")
        if self.transport.uuid not in {A2DP_SOURCE_UUID, A2DP_SINK_UUID}:
            raise ValueError("Bluetooth input requires an A2DP transport.")
        if self.transport_state not in {"active", "idle", "pending", "unknown"}:
            raise ValueError("Bluetooth transport state is not supported.")


@dataclass(frozen=True)
class BluetoothInputSelection:
    """Bind a user selection to one route generation and owned target."""

    device_selector: str = field(repr=False)
    device_path: str = field(repr=False)
    target_identity: str = field(repr=False)
    route_token: str = field(repr=False)
    generation: int
    nonce: str = field(repr=False)
    route_owned: bool = False

    def __post_init__(self) -> None:
        """Validate the non-persistent selection token and route binding."""
        if not isinstance(self.device_selector, str) or not self.device_selector.strip():
            raise ValueError("Bluetooth device selector is required.")
        if not all(
            isinstance(value, str) and value
            for value in (self.device_path, self.target_identity, self.route_token, self.nonce)
        ):
            raise ValueError("Bluetooth input selection is incomplete.")
        if type(self.generation) is not int or self.generation < 1:
            raise ValueError("Bluetooth input generation is invalid.")


@dataclass(frozen=True)
class BluetoothInputSnapshot:
    """Expose safe lifecycle state without transport or PipeWire identities."""

    state: BluetoothInputState
    generation: int
    cleanup_confirmed: bool
    error: str | None


class OwnedBluetoothRoute(Protocol):
    """Stop only the route token owned by the current input session."""

    def stop_owned_input(self, route_token: str) -> None:
        """Stop the exact owned route or raise without claiming success."""


class BluetoothInputSession:
    """Correlate Bluetooth and PipeWire observations with fail-closed recovery."""

    def __init__(self, owner: OwnedBluetoothRoute) -> None:
        """Create an idle session around one injected route owner."""
        self._owner = owner
        self._state = BluetoothInputState.STOPPED
        self._selection: BluetoothInputSelection | None = None
        self._identity: tuple[str, str, str, int, int, str, str] | None = None
        self._used_sources: set[tuple[str, str, str, int, int]] = set()
        self._cleanup_confirmed = True
        self._error: str | None = None

    def begin(
        self,
        device_selector: str,
        device_path: str,
        target_identity: str,
        route_token: str,
        nonce: str,
        route_owned: bool,
    ) -> BluetoothInputSelection:
        """Begin a new waiting generation without touching Bluetooth or audio."""
        if self._state is BluetoothInputState.ACTIVE:
            raise BluetoothInputError("Cannot replace an active Bluetooth input session.")
        if self._state is BluetoothInputState.LOST and not self._cleanup_confirmed:
            raise BluetoothInputError("Cleanup must be confirmed before recovery.")
        if (
            self._state is BluetoothInputState.WAITING
            and self._selection
            and self._selection.route_owned
        ):
            raise BluetoothInputError("Cannot replace a waiting session that owns a route.")
        if not route_owned:
            raise BluetoothInputError("Bluetooth input requires a confirmed owned route.")
        if self._selection is not None and nonce == self._selection.nonce:
            raise BluetoothInputError("Bluetooth input recovery requires a new nonce.")
        generation = 1 if self._selection is None else self._selection.generation + 1
        selection = BluetoothInputSelection(
            device_selector,
            device_path,
            target_identity,
            route_token,
            generation,
            nonce,
            route_owned,
        )
        self._selection = selection
        self._identity = None
        self._state = BluetoothInputState.WAITING
        self._cleanup_confirmed = False
        self._error = None
        return selection

    def observe(
        self,
        selection: BluetoothInputSelection,
        observation: BluetoothInputObservation | None,
    ) -> BluetoothInputSnapshot:
        """Apply one fresh observation, stopping only this route on loss."""
        if not self._is_current(selection):
            return self.snapshot()
        valid = observation is not None and self._matches(selection, observation)
        identity = self._observation_identity(observation) if observation else None
        source_identity = self._source_identity(observation) if observation else None
        if self._state is BluetoothInputState.WAITING:
            if valid and source_identity not in self._used_sources:
                self._identity = identity
                self._used_sources.add(source_identity)
                self._state = BluetoothInputState.ACTIVE
                self._error = None
            elif valid:
                self._error = "Bluetooth source identity was already used."
            elif not valid:
                self._error = "Bluetooth input is waiting for an exact active source."
            return self.snapshot()
        if self._state is BluetoothInputState.ACTIVE and (identity != self._identity or not valid):
            self._lose_owned_route("Bluetooth input identity or ownership changed.")
        return self.snapshot()

    def observe_many(
        self,
        selection: BluetoothInputSelection,
        observations: tuple[BluetoothInputObservation, ...],
    ) -> BluetoothInputSnapshot:
        """Reject ambiguous source observations instead of selecting one."""
        if len(observations) != 1:
            return self.observe(selection, None)
        return self.observe(selection, observations[0])

    def stop(self, selection: BluetoothInputSelection) -> BluetoothInputSnapshot:
        """Stop the owned route and report failure if cleanup is not confirmed."""
        if not self._is_current(selection):
            raise BluetoothInputError("Stale Bluetooth input selection cannot stop the session.")
        if self._state is BluetoothInputState.STOPPED:
            self._state = BluetoothInputState.STOPPED
            self._cleanup_confirmed = True
            return self.snapshot()
        if self._state is BluetoothInputState.LOST and self._cleanup_confirmed:
            self._state = BluetoothInputState.STOPPED
            return self.snapshot()
        try:
            self._owner.stop_owned_input(self._selection.route_token)  # type: ignore[union-attr]
        except Exception as error:
            self._state = BluetoothInputState.LOST
            self._cleanup_confirmed = False
            self._error = "Owned Bluetooth route cleanup failed."
            raise BluetoothInputError(self._error) from error
        self._state = BluetoothInputState.STOPPED
        self._cleanup_confirmed = True
        self._error = None
        return self.snapshot()

    def snapshot(self) -> BluetoothInputSnapshot:
        """Return lifecycle state without exposing private identities or tokens."""
        generation = self._selection.generation if self._selection else 0
        return BluetoothInputSnapshot(self._state, generation, self._cleanup_confirmed, self._error)

    def _is_current(self, selection: BluetoothInputSelection) -> bool:
        """Check generation and nonce before accepting a callback."""
        return self._selection == selection

    @staticmethod
    def _matches(
        selection: BluetoothInputSelection, observation: BluetoothInputObservation
    ) -> bool:
        """Require exact device, active source, stream, and route ownership."""
        stream = observation.stream
        return (
            observation.device_selector == selection.device_selector
            and observation.transport.device_path == selection.device_path
            and observation.transport_state == "active"
            and stream.media_class == "Stream/Output/Audio"
            and stream.bluez_profile == "a2dp-source"
            and stream.device_path == observation.transport.device_path
            and stream.target_identity == selection.target_identity
            and stream.route_token == selection.route_token
            and stream.owned_by_session
            and stream.active
        )

    @staticmethod
    def _observation_identity(
        observation: BluetoothInputObservation,
    ) -> tuple[str, str, str, int, int, str, str]:
        """Build the complete in-memory source identity for one observation."""
        transport = observation.transport
        stream = observation.stream
        return (
            transport.device_path,
            transport.transport_path,
            transport.uuid,
            stream.node_id,
            stream.object_serial,
            stream.target_identity,
            stream.route_token,
        )

    @staticmethod
    def _source_identity(
        observation: BluetoothInputObservation,
    ) -> tuple[str, str, str, int, int]:
        """Build the transport and source-node identity independent of route token."""
        transport = observation.transport
        stream = observation.stream
        return (
            transport.device_path,
            transport.transport_path,
            transport.uuid,
            stream.node_id,
            stream.object_serial,
        )

    def _lose_owned_route(self, message: str) -> None:
        """Stop only the current route and preserve failure when cleanup fails."""
        try:
            self._owner.stop_owned_input(self._selection.route_token)  # type: ignore[union-attr]
        except Exception as error:
            self._cleanup_confirmed = False
            self._error = "Owned Bluetooth route cleanup failed."
            self._state = BluetoothInputState.LOST
            raise BluetoothInputError(self._error) from error
        self._cleanup_confirmed = True
        self._error = message
        self._state = BluetoothInputState.LOST
