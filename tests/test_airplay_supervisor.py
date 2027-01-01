"""Hermetic tests for the gated AirPlay receiver supervisor."""

from __future__ import annotations

from pathlib import Path

import pytest

from dual_jbl_sound.airplay_supervisor import AirPlayReceiverSupervisor, AirPlaySupervisorError
from dual_jbl_sound.pcm_bridge import BridgeTarget, PcmBridgeError
from tests.airplay_supervisor_support import (
    FakeBridge,
    Gate,
    PrivateReceiverConfig,
    ReceiverFactory,
    _config,
    _supervisor,
)


def test_supervisor_streams_after_initial_pcm_and_cleans_private_config(tmp_path: Path):
    """Start the bridge only after initial PCM and remove private config afterward."""
    supervisor, factory, bridge, target = _supervisor(tmp_path)

    supervisor.run()

    assert bridge.started is True
    assert bridge.stopped is True
    assert bridge.target == target
    assert bytes(bridge.pcm) == b"\x00\x01\x02\x03"
    assert factory.calls[0][0:2] == ("shairport-sync", "-c")
    assert "SafePassw0rd!" not in factory.calls[0]
    assert not (tmp_path / "airplay" / "receiver.conf").exists()
    assert (tmp_path / "airplay").stat().st_mode & 0o777 == 0o700


def test_supervisor_accepts_explicit_128_kib_pcm_buffer(tmp_path: Path):
    """Keep the diagnostic buffer explicit and bounded at 128 KiB."""
    supervisor, _, _, _ = _supervisor(tmp_path, pcm_buffer_bytes=128 * 1024)

    assert supervisor._pcm_buffer_bytes == 128 * 1024


def test_supervisor_rejects_pcm_buffer_outside_safe_bounds(tmp_path: Path):
    """Reject a diagnostic buffer that could become unbounded or too small."""
    with pytest.raises(ValueError):
        _supervisor(tmp_path, pcm_buffer_bytes=8 * 1024)


def test_supervisor_gate_blocks_all_side_effects(tmp_path: Path):
    """Refuse launch before config or receiver creation without verified containment."""
    supervisor, factory, bridge, _ = _supervisor(tmp_path, gate=False)

    with pytest.raises(AirPlaySupervisorError, match="containment"):
        supervisor.run()

    assert factory.calls == []
    assert bridge.started is False
    assert not (tmp_path / "airplay").exists()


def test_supervisor_cancellation_before_pcm_does_not_start_bridge(tmp_path: Path):
    """Allow cancellation while waiting for initial PCM without an idle timeout."""
    factory = ReceiverFactory(payload=b"")
    bridge = FakeBridge()
    supervisor = AirPlayReceiverSupervisor(
        _config(),
        Gate(True),
        PrivateReceiverConfig(tmp_path / "airplay"),
        factory,
        lambda: BridgeTarget("route-handle", "dual_sink", "lr"),
        lambda: bridge,
        lambda _: True,
        poll_interval=0.001,
    )

    with pytest.raises(AirPlaySupervisorError, match="cancelled"):
        supervisor.run(cancelled=lambda: True)

    assert bridge.started is False
    assert factory.process is not None and factory.process.terminated is True


def test_supervisor_does_not_stop_existing_route_on_bridge_failure(tmp_path: Path):
    """Clean owned children while leaving route ownership to the caller."""
    factory = ReceiverFactory()

    class FailingBridge(FakeBridge):
        """Fail while consuming PCM to exercise supervisor cleanup."""

        def write_from(self, source) -> None:
            """Raise a bridge error without stopping the route."""
            del source
            raise PcmBridgeError("synthetic bridge failure")

    bridge = FailingBridge()
    supervisor = AirPlayReceiverSupervisor(
        _config(),
        Gate(True),
        PrivateReceiverConfig(tmp_path / "airplay"),
        factory,
        lambda: BridgeTarget("route-handle", "dual_sink", "lr"),
        lambda: bridge,
        lambda _: True,
        poll_interval=0.001,
    )

    with pytest.raises(AirPlaySupervisorError, match="stopped safely"):
        supervisor.run()

    assert bridge.started is True
    assert bridge.stopped is True
    assert factory.process is not None and factory.process.stdout.closed is True


def test_supervisor_preserves_preexisting_config_path(tmp_path: Path):
    """Use a unique run directory instead of replacing a pre-existing file."""
    base = tmp_path / "airplay"
    base.mkdir(mode=0o700)
    target = tmp_path / "outside"
    target.write_text("sentinel")
    (base / "receiver.conf").symlink_to(target)
    store = PrivateReceiverConfig(base)

    with store.materialize(_config()) as path:
        assert path.parent != base

    assert target.read_text() == "sentinel"
    assert (base / "receiver.conf").is_symlink()
