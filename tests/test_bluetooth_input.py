"""Tests for the pure Bluetooth input session state machine."""

from __future__ import annotations

import pytest

from dual_jbl_sound.bluetooth_input import (
    A2DP_SOURCE_UUID,
    BluetoothInputError,
    BluetoothInputObservation,
    BluetoothInputSession,
    BluetoothInputState,
    BluetoothTransportIdentity,
    PipeWireStreamIdentity,
)


class FakeOwner:
    """Record owned-route cleanup requests without touching audio."""

    def __init__(self, fail: bool = False) -> None:
        self.tokens: list[str] = []
        self.fail = fail

    def stop_owned_input(self, route_token: str) -> None:
        """Record or fail one exact cleanup request."""
        self.tokens.append(route_token)
        if self.fail:
            raise RuntimeError("fake cleanup failure")


def observation(
    *,
    device_path: str = "/device/phone",
    transport_path: str = "/transport/1",
    node_id: int = 7,
    serial: int = 70,
    target: str = "sink-owned",
    token: str = "route-token",
    state: str = "active",
    owned: bool = True,
    active: bool = True,
    selector: str = "Phone",
) -> BluetoothInputObservation:
    """Build one exact source/stream observation."""
    return BluetoothInputObservation(
        selector,
        BluetoothTransportIdentity(device_path, transport_path, A2DP_SOURCE_UUID),
        state,
        PipeWireStreamIdentity(
            node_id,
            serial,
            device_path,
            "Stream/Output/Audio",
            "a2dp-source",
            target,
            token,
            owned,
            active,
        ),
    )


def test_waiting_becomes_active_only_for_exact_owned_source() -> None:
    """Activate only when transport, stream, target, and ownership all match."""
    owner = FakeOwner()
    session = BluetoothInputSession(owner)
    selection = session.begin(
        "Phone", "/device/phone", "sink-owned", "route-token", "nonce-1", route_owned=True
    )

    waiting = session.observe(selection, observation(target="other-sink"))
    assert waiting.state is BluetoothInputState.WAITING
    assert waiting.cleanup_confirmed is False
    active = session.observe(selection, observation())

    assert active.state is BluetoothInputState.ACTIVE
    assert active.generation == 1
    assert owner.tokens == []


def test_stale_selection_cannot_change_new_generation() -> None:
    """Ignore callbacks from a replaced generation without mutating the new one."""
    owner = FakeOwner()
    session = BluetoothInputSession(owner)
    old = session.begin(
        "Phone", "/device/phone", "sink-owned", "route-1", "nonce-1", route_owned=True
    )
    session.observe(old, observation(token="route-1"))
    session.stop(old)
    new = session.begin(
        "Phone", "/device/phone", "sink-owned", "route-2", "nonce-2", route_owned=True
    )

    result = session.observe(old, observation(token="route-1", transport_path="/transport/old"))

    assert result.state is BluetoothInputState.WAITING
    assert result.generation == new.generation
    assert owner.tokens == ["route-1"]


def test_same_alias_from_another_device_cannot_activate() -> None:
    """Require the resolver's exact Device1 path, not only a display label."""
    owner = FakeOwner()
    session = BluetoothInputSession(owner)
    selection = session.begin(
        "Phone", "/device/phone", "sink-owned", "route-1", "nonce-1", route_owned=True
    )

    result = session.observe(
        selection,
        observation(device_path="/device/other", selector="Phone", token="route-1"),
    )

    assert result.state is BluetoothInputState.WAITING
    assert owner.tokens == []


def test_sensitive_selection_fields_are_not_in_repr() -> None:
    """Avoid leaking route and device identities through diagnostic repr output."""
    owner = FakeOwner()
    session = BluetoothInputSession(owner)
    selection = session.begin(
        "Phone",
        "/private/device",
        "private-sink",
        "private-route",
        "private-nonce",
        route_owned=True,
    )

    text = repr(selection)

    assert "/private/device" not in text
    assert "private-route" not in text
    assert "private-nonce" not in text


def test_recovery_requires_a_new_nonce() -> None:
    """Do not reuse a selection nonce for a later generation."""
    owner = FakeOwner()
    session = BluetoothInputSession(owner)
    session.begin("Phone", "/device/phone", "sink-owned", "route-1", "nonce-1", route_owned=True)

    with pytest.raises(BluetoothInputError):
        session.begin(
            "Phone", "/device/phone", "sink-owned", "route-2", "nonce-1", route_owned=True
        )


def test_stream_node_change_is_a_loss_even_when_transport_is_unchanged() -> None:
    """A reused transport with a new PipeWire node cannot remain active."""
    owner = FakeOwner()
    session = BluetoothInputSession(owner)
    selection = session.begin(
        "Phone", "/device/phone", "sink-owned", "route-1", "nonce-1", route_owned=True
    )
    session.observe(selection, observation(token="route-1"))

    result = session.observe(selection, observation(token="route-1", node_id=8, serial=80))

    assert result.state is BluetoothInputState.LOST
    assert owner.tokens == ["route-1"]


def test_absent_or_ambiguous_observation_is_loss_when_active() -> None:
    """Treat missing or multiple source candidates as a fail-closed loss."""
    owner = FakeOwner()
    session = BluetoothInputSession(owner)
    selection = session.begin(
        "Phone", "/device/phone", "sink-owned", "route-1", "nonce-1", route_owned=True
    )
    session.observe(selection, observation(token="route-1"))

    result = session.observe_many(selection, ())

    assert result.state is BluetoothInputState.LOST
    assert owner.tokens == ["route-1"]


def test_both_a2dp_uuid_contexts_are_accepted_but_source_stream_is_required() -> None:
    """Do not infer direction from UUID while requiring an A2DP source node."""
    owner = FakeOwner()
    session = BluetoothInputSession(owner)
    selection = session.begin(
        "Phone", "/device/phone", "sink-owned", "route-1", "nonce-1", route_owned=True
    )
    candidate = observation(token="route-1")
    candidate = BluetoothInputObservation(
        candidate.device_selector,
        BluetoothTransportIdentity(
            candidate.transport.device_path,
            candidate.transport.transport_path,
            "0000110b-0000-1000-8000-00805f9b34fb",
        ),
        candidate.transport_state,
        candidate.stream,
    )

    result = session.observe(selection, candidate)

    assert result.state is BluetoothInputState.ACTIVE


def test_waiting_owned_route_requires_cleanup_before_new_generation() -> None:
    """Do not replace a waiting session that already owns a route token."""
    owner = FakeOwner()
    session = BluetoothInputSession(owner)
    selection = session.begin(
        "Phone", "/device/phone", "sink-owned", "route-1", "nonce-1", route_owned=True
    )

    with pytest.raises(BluetoothInputError):
        session.begin(
            "Phone", "/device/phone", "sink-owned", "route-2", "nonce-2", route_owned=True
        )

    result = session.stop(selection)
    assert result.state is BluetoothInputState.STOPPED
    assert owner.tokens == ["route-1"]


def test_stale_stop_cannot_cancel_new_selection() -> None:
    """A caller holding an old selection cannot stop the current generation."""
    owner = FakeOwner()
    session = BluetoothInputSession(owner)
    old = session.begin(
        "Phone", "/device/phone", "sink-owned", "route-1", "nonce-1", route_owned=True
    )
    session.stop(old)
    new = session.begin(
        "Phone", "/device/phone", "sink-owned", "route-2", "nonce-2", route_owned=True
    )

    with pytest.raises(BluetoothInputError):
        session.stop(old)

    assert session.snapshot().generation == new.generation
    assert owner.tokens == ["route-1"]


def test_lost_cleanup_can_be_retried_explicitly() -> None:
    """Require a successful explicit retry before declaring cleanup stopped."""
    owner = FakeOwner(fail=True)
    session = BluetoothInputSession(owner)
    selection = session.begin(
        "Phone", "/device/phone", "sink-owned", "route-1", "nonce-1", route_owned=True
    )
    session.observe(selection, observation(token="route-1"))

    with pytest.raises(BluetoothInputError):
        session.observe(selection, None)
    with pytest.raises(BluetoothInputError):
        session.begin(
            "Phone", "/device/phone", "sink-owned", "route-2", "nonce-2", route_owned=True
        )

    owner.fail = False
    result = session.stop(selection)
    assert result.state is BluetoothInputState.STOPPED
    assert owner.tokens == ["route-1", "route-1"]


def test_identity_reuse_after_recovery_is_rejected() -> None:
    """Require a fresh transport identity for a new generation."""
    owner = FakeOwner()
    session = BluetoothInputSession(owner)
    first = session.begin(
        "Phone", "/device/phone", "sink-owned", "route-1", "nonce-1", route_owned=True
    )
    session.observe(first, observation(token="route-1"))
    session.stop(first)
    second = session.begin(
        "Phone", "/device/phone", "sink-owned", "route-2", "nonce-2", route_owned=True
    )

    result = session.observe(second, observation(token="route-2"))

    assert result.state is BluetoothInputState.WAITING
    assert "source identity was already used" in (result.error or "")


def test_active_identity_loss_stops_only_owned_route() -> None:
    """Transition to lost and request cleanup when the transport changes."""
    owner = FakeOwner()
    session = BluetoothInputSession(owner)
    selection = session.begin(
        "Phone", "/device/phone", "sink-owned", "route-1", "nonce-1", route_owned=True
    )
    session.observe(selection, observation(token="route-1"))

    result = session.observe(
        selection, observation(token="route-1", transport_path="/transport/new")
    )

    assert result.state is BluetoothInputState.LOST
    assert result.cleanup_confirmed is True
    assert owner.tokens == ["route-1"]


def test_loss_never_adopts_new_stream_or_target() -> None:
    """A replacement stream remains invalid until a new manual selection."""
    owner = FakeOwner()
    session = BluetoothInputSession(owner)
    selection = session.begin(
        "Phone", "/device/phone", "sink-owned", "route-1", "nonce-1", route_owned=True
    )
    session.observe(selection, observation(token="route-1"))

    result = session.observe(
        selection,
        observation(transport_path="/transport/new", target="sink-new", token="route-new"),
    )

    assert result.state is BluetoothInputState.LOST
    assert owner.tokens == ["route-1"]


def test_cleanup_failure_is_not_reported_as_stopped() -> None:
    """Preserve lost state when owned cleanup fails."""
    owner = FakeOwner(fail=True)
    session = BluetoothInputSession(owner)
    selection = session.begin(
        "Phone", "/device/phone", "sink-owned", "route-1", "nonce-1", route_owned=True
    )
    session.observe(selection, observation(token="route-1"))

    with pytest.raises(BluetoothInputError):
        session.observe(selection, observation(token="route-1", active=False))

    assert session.snapshot().state is BluetoothInputState.LOST
    assert session.snapshot().cleanup_confirmed is False


def test_waiting_stop_has_no_mutation() -> None:
    """Stopping before activation does not call the route owner."""
    owner = FakeOwner()
    session = BluetoothInputSession(owner)
    selection = session.begin(
        "Phone", "/device/phone", "sink-owned", "route-1", "nonce-1", route_owned=True
    )

    result = session.stop(selection)

    assert result.state is BluetoothInputState.STOPPED
    assert owner.tokens == ["route-1"]
