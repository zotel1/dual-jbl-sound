"""Hermetic supervisor safety and recovery tests."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from dual_jbl_sound.airplay_supervisor import (
    AirPlayReceiverSupervisor,
    AirPlaySupervisorError,
    SubprocessReceiverFactory,
)
from dual_jbl_sound.pcm_bridge import BridgeTarget
from tests.airplay_supervisor_support import (
    FakeBridge,
    Gate,
    PrivateReceiverConfig,
    ReceiverFactory,
    _config,
)


def test_private_configs_use_distinct_directories_for_concurrent_runs(tmp_path: Path):
    """Keep concurrent executions isolated and preserve each live config."""
    store = PrivateReceiverConfig(tmp_path / "airplay")

    with store.materialize(_config()) as first:
        with store.materialize(_config()) as second:
            assert first != second
            assert first.exists() and second.exists()
            assert first.parent.stat().st_mode & 0o777 == 0o700
            assert second.stat().st_mode & 0o777 == 0o600
        assert first.exists()
    assert not first.exists()


def test_supervisor_drains_stderr_in_bounded_cycles(tmp_path: Path):
    """Drain sustained diagnostics without retaining raw stderr or starving PCM."""
    factory = ReceiverFactory(stderr_payload=b"diagnostic\n" * 3000)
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

    supervisor.run()

    assert factory.stderr_thread is not None
    factory.stderr_thread.join(timeout=1)
    assert supervisor._stderr_bytes_seen == len(b"diagnostic\n" * 3000)
    assert bytes(bridge.pcm) == b"\x00\x01\x02\x03"


def test_supervisor_rechecks_gate_and_route_while_waiting(tmp_path: Path):
    """Abort an idle receiver when containment or route ownership is revoked."""
    gate = Gate(True)
    route_checks = 0

    def route_validator(_: BridgeTarget) -> bool:
        """Revoke the route after the initial preflight check."""
        nonlocal route_checks
        route_checks += 1
        return route_checks < 2

    factory = ReceiverFactory(payload=b"")
    bridge = FakeBridge()
    supervisor = AirPlayReceiverSupervisor(
        _config(),
        gate,
        PrivateReceiverConfig(tmp_path / "airplay"),
        factory,
        lambda: BridgeTarget("route-handle", "dual_sink", "lr"),
        lambda: bridge,
        route_validator,
        poll_interval=0.001,
    )

    with pytest.raises(AirPlaySupervisorError, match="containment or route"):
        supervisor.run()

    assert bridge.started is False
    assert factory.process is not None and factory.process.stdout.closed is True


def test_supervisor_rejects_stdout_eof_before_any_pcm(tmp_path: Path):
    """Reject a receiver that closes stdout without producing PCM."""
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

    with pytest.raises(AirPlaySupervisorError, match="closed before PCM"):
        supervisor.run()

    assert bridge.started is False
    assert factory.process is not None and factory.process.stdout.closed is True


def test_supervisor_rejects_receiver_failure_after_stdout_eof(tmp_path: Path):
    """Report a non-zero receiver exit observed immediately after stdout EOF."""
    factory = ReceiverFactory(fail_after_poll=2)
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

    with pytest.raises(AirPlaySupervisorError, match="unsuccessfully"):
        supervisor.run()

    assert bridge.stopped is True
    assert factory.process is not None and factory.process.stdout.closed is True


def test_receiver_factory_reaps_process_when_pipe_setup_fails(monkeypatch):
    """Reap an owned child if non-blocking pipe setup fails."""
    factory = ReceiverFactory()
    process_factory = SubprocessReceiverFactory(popen=factory)

    def fail_set_blocking(*args):
        """Inject a local descriptor setup failure."""
        del args
        raise OSError("synthetic")

    monkeypatch.setattr(os, "set_blocking", fail_set_blocking)

    with pytest.raises(AirPlaySupervisorError, match="pipes"):
        process_factory(("shairport-sync",))

    assert factory.process is not None and factory.process.terminated is True


def test_supervisor_allows_initial_pcm_after_a_bounded_pause(tmp_path: Path):
    """Keep waiting past several poll intervals until the receiver resumes PCM."""
    factory = ReceiverFactory(delay=0.03, exit_after_poll=32)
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
        # Leave scheduling margin for the fake's bounded EOF polling path.
        stop_timeout=0.1,
    )

    supervisor.run()

    assert bytes(bridge.pcm) == b"\x00\x01\x02\x03"


def test_supervisor_batches_paced_pcm_without_per_chunk_health_scans(tmp_path: Path):
    """Batch steady small PCM chunks while keeping periodic health checks."""
    chunks = tuple(b"\x00\x01\x02\x03" * 88 for _ in range(20))
    factory = ReceiverFactory(chunks=chunks, chunk_delay=0.008, exit_after_poll=500)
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
        health_interval=0.02,
    )

    supervisor.run()

    assert bytes(bridge.pcm) == b"".join(chunks)
    assert bridge.health_calls < len(chunks)


def test_supervisor_splits_large_initial_pcm_prefix_safely(tmp_path: Path):
    """Handle an initial PCM prefix larger than one batch and small reads."""
    chunks = tuple(b"\x00\x01\x02\x03" * (16 * 1024 // 4) for _ in range(5))
    payload = b"".join(chunks)
    factory = ReceiverFactory(chunks=chunks, exit_after_poll=500)
    bridge = FakeBridge(read_size=4096)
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

    supervisor.run()

    assert bytes(bridge.pcm) == payload


def test_supervisor_aborts_when_bridge_route_disappears_during_idle(tmp_path: Path):
    """Recheck the owned bridge while receiver stdout is paused."""
    factory = ReceiverFactory(payload=b"\x00\x01\x02\x03")
    bridge = FakeBridge(fail_health_after=1)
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

    with pytest.raises(AirPlaySupervisorError, match="no longer healthy"):
        supervisor.run()

    assert bridge.stopped is True


def test_supervisor_aborts_when_containment_gate_is_revoked(tmp_path: Path):
    """Recheck the network gate while waiting for receiver PCM."""
    gate = Gate(True)
    checks = 0

    def verified() -> bool:
        """Revoke the fake containment after preflight."""
        nonlocal checks
        checks += 1
        return checks < 3

    gate.verified = verified  # type: ignore[method-assign]
    factory = ReceiverFactory(payload=b"")
    bridge = FakeBridge()
    supervisor = AirPlayReceiverSupervisor(
        _config(),
        gate,
        PrivateReceiverConfig(tmp_path / "airplay"),
        factory,
        lambda: BridgeTarget("route-handle", "dual_sink", "lr"),
        lambda: bridge,
        lambda _: True,
        poll_interval=0.001,
    )

    with pytest.raises(AirPlaySupervisorError, match="containment or route"):
        supervisor.run()

    assert factory.process is not None and factory.process.terminated is True
    assert factory.process.stdout.closed is True
    assert factory.process.stderr.closed is True
