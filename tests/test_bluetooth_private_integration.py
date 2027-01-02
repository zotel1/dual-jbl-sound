"""Synthetic private-integration surrogate for Bluetooth input ownership."""

from __future__ import annotations

from dual_jbl_sound.bluetooth_input import (
    A2DP_SINK_UUID,
    BluetoothInputSession,
    BluetoothInputState,
)
from dual_jbl_sound.bluetooth_input_snapshot import RawBluetoothInputAdapter, TrustedRouteSnapshot
from dual_jbl_sound.pcm_bridge_types import BridgeTarget

DEVICE = "/device/phone"
TARGET = BridgeTarget("route-1", "owned-sink", "mono")
ROUTE = TrustedRouteSnapshot("owned-sink", 99, 900, "route-1")


class Owner:
    """Record cleanup for the route owned by the session."""

    def __init__(self) -> None:
        self.tokens: list[str] = []

    def stop_owned_input(self, token: str) -> None:
        """Record one exact cleanup token."""
        self.tokens.append(token)


class MutableRaw:
    """Provide mutable raw BlueZ and PipeWire surrogate snapshots."""

    def __init__(self) -> None:
        self.bluez = {
            DEVICE: {"org.bluez.Device1": {"Connected": True}},
            "/transport/1": {
                "org.bluez.MediaTransport1": {
                    "Device": DEVICE,
                    "UUID": A2DP_SINK_UUID,
                    "State": "active",
                }
            },
        }
        self.pipewire = self._graph()

    def read_bluez(self) -> dict:
        """Return the current BlueZ-shaped surrogate."""
        return self.bluez

    def read_pipewire(self) -> list[dict]:
        """Return the current pw-dump-shaped surrogate."""
        return self.pipewire

    def _graph(self) -> list[dict]:
        """Build one exact source, sink, port, and active-link graph."""
        objects = [
            {
                "id": 7,
                "type": "PipeWire:Interface:Node",
                "info": {
                    "props": {
                        "node.name": "phone-source",
                        "media.class": "Stream/Output/Audio",
                        "api.bluez5.profile": "a2dp-source",
                        "object.serial": 70,
                        "device.id": 50,
                    }
                },
            },
            {
                "id": 50,
                "type": "PipeWire:Interface:Device",
                "info": {
                    "props": {
                        "device.api": "bluez5",
                        "api.bluez5.path": DEVICE,
                        "object.serial": 500,
                    }
                },
            },
            {
                "id": 99,
                "type": "PipeWire:Interface:Node",
                "info": {
                    "props": {
                        "node.name": "owned-sink",
                        "media.class": "Audio/Sink",
                        "object.serial": 900,
                    }
                },
            },
        ]
        for port_id, node_id, direction, channel in (
            (10, 7, "output", "FL"),
            (11, 7, "output", "FR"),
            (20, 99, "input", "FL"),
            (21, 99, "input", "FR"),
        ):
            objects.append(
                {
                    "id": port_id,
                    "type": "PipeWire:Interface:Port",
                    "info": {
                        "direction": direction,
                        "props": {"node.id": node_id, "audio.channel": channel},
                    },
                }
            )
        for output, input_port in ((10, 20), (11, 21)):
            objects.append(
                {
                    "type": "PipeWire:Interface:Link",
                    "info": {
                        "state": "active",
                        "output-port-id": output,
                        "input-port-id": input_port,
                        "output-node-id": 7,
                        "input-node-id": 99,
                    },
                }
            )
        return objects


class BlueZReader:
    """Expose only the raw BlueZ side of the surrogate."""

    def __init__(self, raw: MutableRaw) -> None:
        """Store the mutable surrogate."""
        self.raw = raw

    def read(self) -> dict:
        """Return the current BlueZ snapshot."""
        return self.raw.read_bluez()


class PipeWireReader:
    """Expose only the raw PipeWire side of the surrogate."""

    def __init__(self, raw: MutableRaw) -> None:
        """Store the mutable surrogate."""
        self.raw = raw

    def read(self) -> list[dict]:
        """Return the current graph snapshot."""
        return self.raw.read_pipewire()


def test_surrogate_detects_loss_cleans_owned_route_and_requires_new_generation() -> None:
    """Exercise raw parsing, coordinator loss, cleanup, and explicit recovery."""
    raw = MutableRaw()
    owner = Owner()
    session = BluetoothInputSession(owner)
    selection = session.begin("Phone", DEVICE, "owned-sink", "route-1", "nonce-1", True)
    adapter = RawBluetoothInputAdapter(
        BlueZReader(raw),
        PipeWireReader(raw),
        TARGET,
        ROUTE,
        "phone-source",
        lambda target: target == TARGET,
    )
    coordinator = __import__(
        "dual_jbl_sound.bluetooth_input_adapter", fromlist=["BluetoothInputCoordinator"]
    ).BluetoothInputCoordinator(adapter, session)

    assert coordinator.refresh(selection).state is BluetoothInputState.ACTIVE
    raw.pipewire = []
    lost = coordinator.refresh(selection)

    assert lost.state is BluetoothInputState.LOST
    assert owner.tokens == ["route-1"]
    assert raw.bluez["/transport/1"]["org.bluez.MediaTransport1"]["State"] == "active"

    raw.pipewire = raw._graph()
    raw.bluez["/transport/2"] = raw.bluez.pop("/transport/1")
    next_target = BridgeTarget("route-2", "owned-sink", "mono")
    next_route = TrustedRouteSnapshot("owned-sink", 99, 900, "route-2")
    next_adapter = RawBluetoothInputAdapter(
        BlueZReader(raw),
        PipeWireReader(raw),
        next_target,
        next_route,
        "phone-source",
        lambda target: target == next_target,
    )
    coordinator = __import__(
        "dual_jbl_sound.bluetooth_input_adapter", fromlist=["BluetoothInputCoordinator"]
    ).BluetoothInputCoordinator(next_adapter, session)
    new = session.begin("Phone", DEVICE, "owned-sink", "route-2", "nonce-2", True)
    assert coordinator.refresh(new).state is BluetoothInputState.ACTIVE
