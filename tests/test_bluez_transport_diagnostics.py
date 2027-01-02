"""Tests for read-only BlueZ MediaTransport1 diagnostics."""

from __future__ import annotations

import subprocess

import pytest

from tools.bluez_transport_diagnostics import (
    A2DP_SINK_UUID,
    A2DP_SOURCE_UUID,
    BlueZTransportCollector,
    TransportDiagnosticError,
    _to_plain,
    parse_snapshot,
    summarize,
)

DEVICE_PATHS = {
    "phone": "/org/bluez/hci0/dev_PHONE",
    "output-a": "/org/bluez/hci0/dev_A",
    "output-b": "/org/bluez/hci0/dev_B",
}
SELECTORS = {role: role.replace("output-", "Output ").title() for role in DEVICE_PATHS}
SELECTORS["phone"] = "Phone"


def _objects(
    state: str = "active",
    delay: int | None = 42000,
    *,
    include_roles: tuple[str, ...] = ("phone", "output-a", "output-b"),
) -> dict:
    """Build a production-shaped, sanitized ObjectManager fixture."""
    result: dict = {
        path: {"org.bluez.Device1": {"Alias": SELECTORS[role], "Name": SELECTORS[role]}}
        for role, path in DEVICE_PATHS.items()
        if role in include_roles
    }
    for role in include_roles:
        device = DEVICE_PATHS[role]
        transport = f"{device}/transport"
        props = {
            "Device": device,
            "UUID": A2DP_SOURCE_UUID if role == "phone" else A2DP_SINK_UUID,
            "Codec": 0,
            "State": state,
        }
        if delay is not None:
            props["Delay"] = delay
        result[transport] = {"org.bluez.MediaTransport1": props}
    return result


def test_parser_selects_explicit_roles_and_redacts_identity() -> None:
    """Parse only selected A2DP transports and keep paths out of public data."""
    snapshot = parse_snapshot(_objects(), SELECTORS, "phone-dual")

    assert len(snapshot.transports) == 3
    assert {item.device_role for item in snapshot.transports} == set(SELECTORS)
    assert {item.profile for item in snapshot.transports} == {"uuid-110a", "uuid-110b"}
    assert all(item.delay_tenth_ms == 42000 for item in snapshot.transports)


def test_unselected_a2dp_transport_is_ignored() -> None:
    """Do not count an A2DP transport from a device outside the selected roles."""
    objects = _objects()
    other = "/org/bluez/hci0/dev_OTHER"
    objects[other] = {"org.bluez.Device1": {"Alias": "Other", "Name": "Other"}}
    objects[f"{other}/transport"] = {
        "org.bluez.MediaTransport1": {
            "Device": other,
            "UUID": A2DP_SINK_UUID,
            "Codec": 9,
            "State": "active",
            "Delay": 1,
        }
    }

    snapshot = parse_snapshot(objects, SELECTORS, "phone-dual")

    assert len(snapshot.transports) == 3


def test_duplicate_alias_fails_closed() -> None:
    """Reject an Alias or Name that resolves to more than one device."""
    objects = _objects()
    objects["/org/bluez/hci0/dev_DUP"] = {
        "org.bluez.Device1": {"Alias": "Phone", "Name": "Duplicate"}
    }

    with pytest.raises(TransportDiagnosticError):
        parse_snapshot(objects, SELECTORS, "phone-dual")


def test_missing_expected_role_is_reported_and_delay_coverage_is_false() -> None:
    """A missing expected role cannot produce complete delay coverage."""
    first = parse_snapshot(_objects(include_roles=("phone", "output-a")), SELECTORS, "phone-dual")
    second = parse_snapshot(_objects(include_roles=("phone", "output-a")), SELECTORS, "phone-dual")

    summary = summarize("phone-dual", [first, second], 90.0)

    assert summary.missing_role_samples == {"output-b": 2}
    assert summary.delay_coverage_by_role["output-b"] is False
    assert summary.delay_ranges_by_role["output-b"] == (None, None)


def test_state_codec_and_delay_changes_are_separate() -> None:
    """Report state and delay transitions independently by selected transport."""
    first = parse_snapshot(_objects("active", 42000), SELECTORS, "phone-dual")
    second = parse_snapshot(_objects("idle", 43000), SELECTORS, "phone-dual")

    summary = summarize("phone-dual", [first, second], 90.0)

    assert summary.state_transition_count == 3
    assert summary.codec_change_count == 0
    assert summary.delay_change_count == 3
    assert summary.delay_ranges_by_role["phone"] == (42000, 43000)


def test_missing_delay_is_unknown_not_zero() -> None:
    """Do not invent delay telemetry when BlueZ omits a property."""
    first = parse_snapshot(_objects(delay=None), SELECTORS, "phone-dual")
    second = parse_snapshot(_objects(delay=None), SELECTORS, "phone-dual")
    summary = summarize("phone-dual", [first, second], 90.0)

    assert summary.delay_coverage_by_role == {role: False for role in SELECTORS}
    assert summary.delay_ranges_by_role["phone"] == (None, None)


def test_identity_replacement_is_counted_without_exposing_identity() -> None:
    """Count a transport replacement while keeping paths out of the summary."""
    first = parse_snapshot(_objects(), SELECTORS, "phone-dual")
    changed = _objects()
    old = f"{DEVICE_PATHS['phone']}/transport"
    changed.pop(old)
    changed[f"{DEVICE_PATHS['phone']}/replacement"] = (
        changed.pop(f"{DEVICE_PATHS['phone']}/transport")
        if f"{DEVICE_PATHS['phone']}/transport" in changed
        else {
            "org.bluez.MediaTransport1": {
                "Device": DEVICE_PATHS["phone"],
                "UUID": A2DP_SOURCE_UUID,
                "Codec": 0,
                "State": "active",
                "Delay": 42000,
            }
        }
    )
    second = parse_snapshot(changed, SELECTORS, "phone-dual")
    summary = summarize("phone-dual", [first, second], 90.0)

    assert summary.identity_change_count == 2
    assert "/org/bluez" not in str(summary.__dict__)


def test_dbus_numeric_wrappers_become_builtin_ints() -> None:
    """Normalize dbus-python integer subclasses without accepting booleans."""

    class FakeUInt16(int):
        """Represent a dbus-python integer wrapper in a hermetic test."""

    converted = _to_plain({"Codec": FakeUInt16(2), "Delay": FakeUInt16(42000), "Flag": True})

    assert type(converted["Codec"]) is int
    assert type(converted["Delay"]) is int
    assert converted["Flag"] is True


def test_collector_uses_object_manager_provider_only() -> None:
    """Collect through an injected provider without mutating BlueZ state."""
    calls: list[str] = []

    def provider() -> dict:
        """Record one ObjectManager read."""
        calls.append("GetManagedObjects")
        return _objects()

    snapshot = BlueZTransportCollector("phone-dual", SELECTORS, provider).snapshot()

    assert calls == ["GetManagedObjects"]
    assert snapshot.object_manager_ok is True


def test_cli_help_is_safe_and_available_with_system_interpreter() -> None:
    """Expose a bounded CLI without requiring a live diagnostic session."""
    result = subprocess.run(
        ["/usr/bin/python3", "tools/bluez_transport_diagnostics.py", "--help"],
        check=True,
        capture_output=True,
        text=True,
    )

    assert "--device" in result.stdout
    assert "MAC" not in result.stdout


def test_invalid_case_and_selectors_fail_closed() -> None:
    """Require allowlisted cases and the exact role selector set."""
    sample = parse_snapshot(_objects(), SELECTORS, "phone-dual")

    with pytest.raises(TransportDiagnosticError):
        summarize("arbitrary", [sample, sample], 90.0)
    with pytest.raises(TransportDiagnosticError):
        BlueZTransportCollector("phone-dual", {"phone": "Phone"}, lambda: {})
