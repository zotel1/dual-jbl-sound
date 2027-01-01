"""Shared fakes for AirPlay supervisor tests."""

from __future__ import annotations

import os
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from dual_jbl_sound.airplay_config import AirPlayReceiverConfig
from dual_jbl_sound.airplay_supervisor import (
    AirPlayReceiverSupervisor,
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
    fail_health_after: int | None = None
    health_calls: int = 0
    read_size: int = 65536

    def start(self, target: BridgeTarget, stream_name: str) -> None:
        """Record the exact target before accepting PCM."""
        self.started = True
        self.target = target
        self.stream_name = stream_name

    def write_from(self, source) -> None:
        """Consume all source frames without persisting them outside the fake."""
        while True:
            chunk = source.read(self.read_size)
            if not chunk:
                return
            self.pcm.extend(chunk)

    def stop(self) -> None:
        """Record deterministic cleanup."""
        self.stopped = True

    def check_health(self) -> None:
        """Keep the fake bridge healthy during receiver idle waits."""
        self.health_calls += 1
        if self.fail_health_after is not None and self.health_calls >= self.fail_health_after:
            raise PcmBridgeError("synthetic route loss")


@dataclass
class FakeReceiver:
    """Expose pipe-backed receiver output and a controllable process state."""

    stdout: object
    stderr: object
    returncode: int | None = None
    terminated: bool = False
    fail_after_poll: int | None = None
    exit_after_poll: int | None = None
    poll_calls: int = 0

    def poll(self) -> int | None:
        """Return the current fake exit status."""
        self.poll_calls += 1
        if self.fail_after_poll is not None and self.poll_calls >= self.fail_after_poll:
            self.returncode = 1
        elif self.exit_after_poll is not None and self.poll_calls >= self.exit_after_poll:
            self.returncode = 0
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
    stderr_payload: bytes = b""
    chunks: tuple[bytes, ...] = ()
    chunk_delay: float = 0.0
    fail_after_poll: int | None = None
    exit_after_poll: int | None = 2
    delay: float = 0.0
    calls: list[tuple[str, ...]] = field(default_factory=list)
    process: FakeReceiver | None = None
    stderr_thread: threading.Thread | None = None

    def __call__(self, args: tuple[str, ...], **kwargs) -> FakeReceiver:
        """Return a receiver whose stdout contains one finite PCM stream."""
        del kwargs
        self.calls.append(args)
        stdout_read, stdout_write = os.pipe()
        stderr_read, stderr_write = os.pipe()
        if self.chunks:

            def deliver_chunks() -> None:
                """Deliver bounded PCM chunks with a paced synthetic pause."""
                try:
                    for chunk in self.chunks:
                        os.write(stdout_write, chunk)
                        if self.chunk_delay:
                            time.sleep(self.chunk_delay)
                except OSError:
                    return
                os.close(stdout_write)

            threading.Thread(target=deliver_chunks, daemon=True).start()
        elif self.delay:

            def deliver() -> None:
                """Deliver finite PCM after a bounded test delay."""
                time.sleep(self.delay)
                os.write(stdout_write, self.payload)
                os.close(stdout_write)

            threading.Thread(target=deliver, daemon=True).start()
        else:
            os.write(stdout_write, self.payload)
            os.close(stdout_write)
        if self.stderr_payload:

            def deliver_stderr() -> None:
                """Write diagnostics in a separate bounded test producer."""
                offset = 0
                while offset < len(self.stderr_payload):
                    offset += os.write(stderr_write, self.stderr_payload[offset:])
                os.close(stderr_write)

            self.stderr_thread = threading.Thread(target=deliver_stderr, daemon=True)
            self.stderr_thread.start()
        else:
            os.close(stderr_write)
        stdout = os.fdopen(stdout_read, "rb", buffering=0)
        stderr = os.fdopen(stderr_read, "rb", buffering=0)
        self.process = FakeReceiver(
            stdout,
            stderr,
            fail_after_poll=self.fail_after_poll,
            exit_after_poll=self.exit_after_poll,
        )
        return self.process


def _supervisor(tmp_path: Path, gate: bool = True, pcm_buffer_bytes: int = 64 * 1024):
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
        lambda _: True,
        poll_interval=0.001,
        pcm_buffer_bytes=pcm_buffer_bytes,
    )
    return supervisor, factory, bridge, target
