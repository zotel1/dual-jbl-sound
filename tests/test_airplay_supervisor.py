"""Hermetic tests for the gated AirPlay receiver supervisor."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from dual_jbl_sound.airplay_config import AirPlayReceiverConfig
from dual_jbl_sound.airplay_supervisor import (
    AirPlayReceiverSupervisor,
    AirPlaySupervisorError,
    PrivateReceiverConfig,
)
from dual_jbl_sound.pcm_bridge import BridgeTarget, PcmBridgeError


def _config() -> AirPlayReceiverConfig:
    """Build one safe test receiver configuration."""
    return AirPlayReceiverConfig("Dual JBL AirPlay", "wlan0", "SafePassw0rd!")


@dataclass
class Gate:
    """Provide an explicit fake containment decision."""

    allowed: bool

    def verified(self) -> bool:
        """Return the configured fake decision."""
        return self.allowed


@dataclass
class FakeBridge:
    """Record bridge lifecycle and consume the supplied PCM source."""

    started: bool = False
    stopped: bool = False
    target: BridgeTarget | None = None
    stream_name: str | None = None
    pcm: bytearray = field(default_factory=bytearray)

    def start(self, target: BridgeTarget, stream_name: str) -> None:
        """Record the exact target before accepting PCM."""
        self.started = True
        self.target = target
        self.stream_name = stream_name

    def write_from(self, source) -> None:
        """Consume all source frames without persisting them outside the fake."""
        while True:
            chunk = source.read(64)
            if not chunk:
                return
            self.pcm.extend(chunk)

    def stop(self) -> None:
        """Record deterministic cleanup."""
        self.stopped = True


@dataclass
class FakeReceiver:
    """Expose pipe-backed receiver output and a controllable process state."""

    stdout: object
    stderr: object
    returncode: int | None = None
    terminated: bool = False

    def poll(self) -> int | None:
        """Return the current fake exit status."""
        return self.returncode

    def wait(self, timeout: float | None = None) -> int:
        """Return the fake status after bounded waiting."""
        del timeout
        self.returncode = 0 if self.returncode is None else self.returncode
        return self.returncode

    def terminate(self) -> None:
        """Mark the owned receiver as terminated."""
        self.terminated = True
        self.returncode = 0

    def kill(self) -> None:
        """Mark the owned receiver as force-terminated."""
        self.terminated = True
        self.returncode = -9


@dataclass
class ReceiverFactory:
    """Create one pipe-backed fake receiver and record its argv."""

    payload: bytes = b"\x00\x01\x02\x03"
    calls: list[tuple[str, ...]] = field(default_factory=list)
    process: FakeReceiver | None = None

    def __call__(self, args: tuple[str, ...]) -> FakeReceiver:
        """Return a receiver whose stdout contains one finite PCM stream."""
        self.calls.append(args)
        stdout_read, stdout_write = os.pipe()
        stderr_read, stderr_write = os.pipe()
        os.write(stdout_write, self.payload)
        os.close(stdout_write)
        os.close(stderr_write)
        stdout = os.fdopen(stdout_read, "rb", buffering=0)
        stderr = os.fdopen(stderr_read, "rb", buffering=0)
        os.set_blocking(stderr.fileno(), False)
        self.process = FakeReceiver(stdout, stderr)
        return self.process


def _supervisor(tmp_path: Path, gate: bool = True):
    """Build a supervisor with deterministic fake route and processes."""
    factory = ReceiverFactory()
    bridge = FakeBridge()
    target = BridgeTarget("route-handle", "dual_sink", "lr")
    supervisor = AirPlayReceiverSupervisor(
        _config(),
        Gate(gate),
        PrivateReceiverConfig(tmp_path / "airplay"),
        factory,
        lambda: target,
        lambda: bridge,
        poll_interval=0.001,
    )
    return supervisor, factory, bridge, target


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
        poll_interval=0.001,
    )

    with pytest.raises(AirPlaySupervisorError, match="stopped safely"):
        supervisor.run()

    assert bridge.started is True
    assert bridge.stopped is True
    assert factory.process is not None and factory.process.terminated is True


def test_supervisor_rejects_unsafe_private_config_path(tmp_path: Path):
    """Reject a receiver config symlink instead of replacing its target."""
    base = tmp_path / "airplay"
    base.mkdir(mode=0o700)
    target = tmp_path / "outside"
    target.write_text("sentinel")
    (base / "receiver.conf").symlink_to(target)
    store = PrivateReceiverConfig(base)

    with pytest.raises(AirPlaySupervisorError, match="unsafe"):
        with store.materialize(_config()):
            pass

    assert target.read_text() == "sentinel"
