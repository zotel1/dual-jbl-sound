"""Tests for the read-only Bluetooth input adapter and coordinator."""

from __future__ import annotations

from dataclasses import replace

import pytest

from dual_jbl_sound.bluetooth_input import BluetoothInputSession, BluetoothInputState
from dual_jbl_sound.bluetooth_input_adapter import (
    A2DP_SOURCE_UUID,
    BluetoothInputAdapter,
    BluetoothInputAdapterError,
    BluetoothInputCoordinator,
    BlueZTransportRecord,
    PipeWireSourceRecord,
)
from dual_jbl_sound.pcm_bridge_types import BridgeTarget

TARGET = BridgeTarget("route-token", "owned-sink", "mono")


class FakeBlueZ:
    """Return injected transport records."""

    def __init__(self, records: tuple[BlueZTransportRecord, ...]) -> None:
        self.records = records
        self.paths: list[str] = []

    def read(self, device_path: str) -> tuple[BlueZTransportRecord, ...]:
        """Record the exact path and return current records."""
        self.paths.append(device_path)
        return self.records


class FakePipeWire:
    """Return an injected source graph snapshot."""

    def __init__(self, source: PipeWireSourceRecord | None) -> None:
        self.source = source
        self.calls: list[tuple[BridgeTarget, str]] = []

    def read(self, target: BridgeTarget, stream_name: str) -> PipeWireSourceRecord | None:
        """Record the target and stream name without mutating links."""
        self.calls.append((target, stream_name))
        return self.source


class FakeOwner:
    """Record route cleanup requests."""

    def __init__(self) -> None:
        self.tokens: list[str] = []

    def stop_owned_input(self, route_token: str) -> None:
        """Record one exact route token."""
        self.tokens.append(route_token)


def transport(path: str = "/transport/1", state: str = "active") -> BlueZTransportRecord:
    """Build one selected A2DP transport record."""
    return BlueZTransportRecord("/device/phone", path, A2DP_SOURCE_UUID, state)


def source(**changes: object) -> PipeWireSourceRecord:
    """Build one exact stereo source graph fixture."""
    record = PipeWireSourceRecord(
        "/device/phone",
        "phone-source",
        7,
        70,
        "Stream/Output/Audio",
        "a2dp-source",
        "owned-sink",
        "route-token",
        True,
        True,
        (10, 11),
        (20, 21),
        ((10, 20), (11, 21)),
    )
    return replace(record, **changes)


def adapter(
    bluez: FakeBlueZ | None = None,
    pipewire: FakePipeWire | None = None,
    route_ok: bool = True,
) -> BluetoothInputAdapter:
    """Build the adapter with hermetic providers."""
    return BluetoothInputAdapter(
        bluez or FakeBlueZ((transport(),)),
        pipewire or FakePipeWire(source()),
        TARGET,
        "phone-source",
        lambda target: route_ok and target == TARGET,
    )


def begin(owner: FakeOwner):
    """Begin one route-owned selection for tests."""
    return BluetoothInputSession(owner).begin(
        "Phone", "/device/phone", "owned-sink", "route-token", "nonce-1", True
    )


def test_read_transforms_exact_bluez_and_pipewire_records() -> None:
    """Produce the domain observation only from exact owned graph evidence."""
    selection = begin(FakeOwner())
    current = adapter().read(selection)

    assert current is not None
    assert current.transport.uuid == A2DP_SOURCE_UUID
    assert current.stream.node_id == 7
    assert current.stream.object_serial == 70


def test_missing_or_ambiguous_transport_returns_no_observation() -> None:
    """Do not choose among missing or multiple selected transports."""
    selection = begin(FakeOwner())
    missing = adapter(bluez=FakeBlueZ(())).read(selection)
    ambiguous = adapter(bluez=FakeBlueZ((transport(), transport("/transport/2")))).read(selection)

    assert missing is None
    assert ambiguous is None


def test_wrong_device_path_cannot_match_same_display_selection() -> None:
    """Require Device1 path correlation, not a display label."""
    selection = begin(FakeOwner())
    wrong = adapter(
        bluez=FakeBlueZ(
            (BlueZTransportRecord("/device/other", "/transport/1", A2DP_SOURCE_UUID, "active"),)
        )
    ).read(selection)

    assert wrong is None


def test_graph_requires_exact_two_links_and_owned_target() -> None:
    """Reject one link, an extra link, or a changed target without mutation."""
    selection = begin(FakeOwner())
    one_link = adapter(pipewire=FakePipeWire(source(links=((10, 20),)))).read(selection)
    extra_link = adapter(pipewire=FakePipeWire(source(links=((10, 20), (11, 21), (10, 21))))).read(
        selection
    )
    wrong_target = adapter(pipewire=FakePipeWire(source(target_identity="other-sink"))).read(
        selection
    )

    assert one_link is None
    assert extra_link is None
    assert wrong_target is None


def test_graph_requires_source_class_profile_and_active_route() -> None:
    """Do not treat a generic or stale PipeWire node as Bluetooth input."""
    selection = begin(FakeOwner())
    wrong_class = adapter(pipewire=FakePipeWire(source(media_class="Audio/Source"))).read(selection)
    wrong_profile = adapter(pipewire=FakePipeWire(source(bluez_profile="a2dp-sink"))).read(
        selection
    )
    inactive = adapter(pipewire=FakePipeWire(source(route_active=False))).read(selection)

    assert wrong_class is None
    assert wrong_profile is None
    assert inactive is None


def test_route_validator_is_called_before_graph_read() -> None:
    """Refuse a stale route without inspecting or adopting a graph."""
    pipewire = FakePipeWire(source())
    selection = begin(FakeOwner())

    result = adapter(pipewire=pipewire, route_ok=False).read(selection)

    assert result is None
    assert pipewire.calls == []


def test_coordinator_turns_source_loss_into_owned_cleanup() -> None:
    """A read-only adapter loss drives the session to lost and stops only owned route."""
    owner = FakeOwner()
    session = BluetoothInputSession(owner)
    selection = session.begin(
        "Phone", "/device/phone", "owned-sink", "route-token", "nonce-1", True
    )
    coordinator = BluetoothInputCoordinator(adapter(), session)
    assert coordinator.refresh(selection).state is BluetoothInputState.ACTIVE

    coordinator._adapter._pipewire.source = None
    result = coordinator.refresh(selection)

    assert result.state is BluetoothInputState.LOST
    assert owner.tokens == ["route-token"]


def test_malformed_provider_data_is_safe_and_typed() -> None:
    """Convert provider type failures into safe adapter errors."""

    class BadBlueZ:
        """Return malformed data."""

        def read(self, device_path: str) -> tuple[BlueZTransportRecord, ...]:
            """Raise a provider shape error."""
            raise TypeError("private provider details")

    selection = begin(FakeOwner())
    with pytest.raises(BluetoothInputAdapterError):
        BluetoothInputAdapter(
            BadBlueZ(), FakePipeWire(source()), TARGET, "phone-source", lambda _: True
        ).read(selection)
