"""Tests for raw BlueZ and PipeWire Bluetooth snapshot parsers."""

from __future__ import annotations

import pytest

from dual_jbl_sound.bluetooth_input import A2DP_SINK_UUID, BluetoothInputSelection
from dual_jbl_sound.bluetooth_input_snapshot import (
    BluetoothSnapshotError,
    RawBluetoothInputAdapter,
    TrustedRouteSnapshot,
    parse_bluez_objects,
    parse_pipewire_objects,
)
from dual_jbl_sound.pcm_bridge_types import BridgeTarget

DEVICE = "/device/phone"
TARGET = BridgeTarget("route-token", "owned-sink", "mono")
ROUTE = TrustedRouteSnapshot("owned-sink", 99, 900, "route-token")


def bluez_objects(*, uuid: str = A2DP_SINK_UUID, connected: bool = True) -> dict:
    """Build a raw ObjectManager-shaped BlueZ fixture."""
    return {
        DEVICE: {"org.bluez.Device1": {"Connected": connected}},
        "/transport/1": {
            "org.bluez.MediaTransport1": {
                "Device": DEVICE,
                "UUID": uuid,
                "State": "active",
            }
        },
    }


def pipewire_objects(*, link_state: str = "active", duplicate_source: bool = False) -> list[dict]:
    """Build a raw pw-dump fixture with one source and owned sink."""
    source_props = {
        "node.name": "phone-source",
        "media.class": "Stream/Output/Audio",
        "api.bluez5.profile": "a2dp-source",
        "object.serial": 70,
        "device.id": 50,
    }
    source_node = {"id": 7, "type": "PipeWire:Interface:Node", "info": {"props": source_props}}
    objects = [
        source_node,
        {
            "id": 50,
            "type": "PipeWire:Interface:Device",
            "info": {
                "props": {"device.api": "bluez5", "api.bluez5.path": DEVICE, "object.serial": 500}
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
                    "props": {
                        "node.id": node_id,
                        "audio.channel": channel,
                    },
                },
            }
        )
    objects.extend(
        [
            {
                "id": 30,
                "type": "PipeWire:Interface:Link",
                "info": {
                    "state": link_state,
                    "output-port-id": 10,
                    "input-port-id": 20,
                    "output-node-id": 7,
                    "input-node-id": 99,
                },
            },
            {
                "id": 31,
                "type": "PipeWire:Interface:Link",
                "info": {
                    "state": link_state,
                    "output-port-id": 11,
                    "input-port-id": 21,
                    "output-node-id": 7,
                    "input-node-id": 99,
                },
            },
        ]
    )
    if duplicate_source:
        objects.append(source_node.copy())
    return objects


def test_raw_parsers_join_device_transport_node_and_links() -> None:
    """Parse production-shaped raw data into one safe source record."""
    transport = parse_bluez_objects(bluez_objects(), DEVICE)
    source = parse_pipewire_objects(pipewire_objects(), DEVICE, "phone-source", ROUTE)

    assert transport.uuid == A2DP_SINK_UUID
    assert source.node_id == 7
    assert source.object_serial == 70
    assert source.links == ((10, 20), (11, 21))


def test_bluez_parser_rejects_wrong_uuid_disconnection_and_duplicates() -> None:
    """Reject profile mismatch, disconnected devices, and multiple transports."""
    with pytest.raises(BluetoothSnapshotError):
        parse_bluez_objects(bluez_objects(uuid="0000110a-0000-1000-8000-00805f9b34fb"), DEVICE)
    with pytest.raises(BluetoothSnapshotError):
        parse_bluez_objects(bluez_objects(connected=False), DEVICE)
    duplicate = bluez_objects()
    duplicate["/transport/2"] = duplicate["/transport/1"]
    with pytest.raises(BluetoothSnapshotError):
        parse_bluez_objects(duplicate, DEVICE)


def test_bluez_parser_accepts_normalized_dbus_boolean() -> None:
    """Accept the system dbus-python Boolean shape after normalization."""

    class Boolean(int):
        """Stand in for dbus.Boolean without importing system bindings."""

    objects = bluez_objects()
    objects[DEVICE]["org.bluez.Device1"]["Connected"] = Boolean(1)

    assert parse_bluez_objects(objects, DEVICE).state == "active"


def test_pipewire_parser_rejects_ambiguous_source_and_inactive_links() -> None:
    """Reject duplicate nodes and links whose active state is unknown or inactive."""
    with pytest.raises(BluetoothSnapshotError):
        parse_pipewire_objects(
            pipewire_objects(duplicate_source=True), DEVICE, "phone-source", ROUTE
        )
    with pytest.raises(BluetoothSnapshotError):
        parse_pipewire_objects(
            pipewire_objects(link_state="negotiating"), DEVICE, "phone-source", ROUTE
        )


def test_pipewire_parser_rejects_device_join_and_ports() -> None:
    """Reject a source whose graph Device path or ports do not match."""
    objects = pipewire_objects()
    objects[1]["info"]["props"]["api.bluez5.path"] = "/device/other"
    with pytest.raises(BluetoothSnapshotError):
        parse_pipewire_objects(objects, DEVICE, "phone-source", ROUTE)


def test_pipewire_parser_rejects_wrong_link_node_endpoints() -> None:
    """Do not accept correct port numbers attached to the wrong nodes."""
    objects = pipewire_objects()
    objects[-1]["info"]["output-node-id"] = 123

    with pytest.raises(BluetoothSnapshotError):
        parse_pipewire_objects(objects, DEVICE, "phone-source", ROUTE)


def test_pipewire_parser_rejects_conflicting_port_direction_fields() -> None:
    """Reject a snapshot whose versioned direction representations disagree."""
    objects = pipewire_objects()
    objects[3]["info"]["props"]["port.direction"] = "in"

    with pytest.raises(BluetoothSnapshotError):
        parse_pipewire_objects(objects, DEVICE, "phone-source", ROUTE)
    objects = pipewire_objects()
    objects[4]["info"]["props"]["audio.channel"] = "FL"
    with pytest.raises(BluetoothSnapshotError):
        parse_pipewire_objects(objects, DEVICE, "phone-source", ROUTE)


def test_raw_adapter_and_coordinator_boundary_is_read_only() -> None:
    """Use raw parsers through the adapter without a host command or mutation."""

    class RawBlueZ:
        """Provide a raw BlueZ fixture."""

        def read(self) -> dict:
            """Return the fixture."""
            return bluez_objects()

    class RawPipeWire:
        """Provide a raw PipeWire fixture."""

        def read(self) -> list[dict]:
            """Return the fixture."""
            return pipewire_objects()

    owner_selection = BluetoothInputSelection(
        "Phone", DEVICE, "owned-sink", "route-token", 1, "nonce", True
    )
    adapter = RawBluetoothInputAdapter(
        RawBlueZ(), RawPipeWire(), TARGET, ROUTE, "phone-source", lambda target: True
    )

    observation = adapter.read(owner_selection)

    assert observation is not None
    assert observation.stream.object_serial == 70


def test_raw_adapter_route_validator_exception_fails_closed() -> None:
    """Do not expose route-validator failures or inspect raw graph afterward."""

    class RawBlueZ:
        """Provide a raw BlueZ fixture."""

        def read(self) -> dict:
            """Return the fixture."""
            return bluez_objects()

    class RawPipeWire:
        """Reject any graph inspection after a route failure."""

        def read(self) -> list[dict]:
            """Fail if called after route validation."""
            raise AssertionError("graph must not be read")

    selection = BluetoothInputSelection(
        "Phone", DEVICE, "owned-sink", "route-token", 1, "nonce", True
    )
    adapter = RawBluetoothInputAdapter(
        RawBlueZ(),
        RawPipeWire(),
        TARGET,
        ROUTE,
        "phone-source",
        lambda target: (_ for _ in ()).throw(RuntimeError("private route error")),
    )

    assert adapter.read(selection) is None
