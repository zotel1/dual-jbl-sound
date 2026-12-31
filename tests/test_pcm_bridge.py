"""Hermetic tests for the owned PCM bridge orchestration."""

from __future__ import annotations

import io
import os
from dataclasses import dataclass, field
from unittest import mock

import pytest

import dual_jbl_sound.pcm_bridge as pcm_bridge_module
from dual_jbl_sound.pcm_bridge import (
    BridgeGraphSnapshot,
    BridgeTarget,
    OwnedPcmBridge,
    PcmBridgeError,
    build_pw_play_argv,
)
from dual_jbl_sound.pcm_diagnostics import PcmStreamDiagnostics


class NonClosingBytesIO(io.BytesIO):
    """Keep fake stdin readable after the bridge closes its write side."""

    def close(self) -> None:
        """Mark the stream logically closed without discarding test bytes."""
        self.flush()


class ChunkedBytesIO(io.BytesIO):
    """Limit each synthetic source read to model small receiver PCM chunks."""

    def __init__(self, initial_bytes: bytes, chunk_size: int) -> None:
        """Configure bounded reads over an in-memory PCM payload."""
        super().__init__(initial_bytes)
        self._chunk_size = chunk_size

    def read(self, size: int = -1) -> bytes:
        """Return no more than one bounded synthetic receiver chunk."""
        if size < 0:
            size = self._chunk_size
        return super().read(min(size, self._chunk_size))


@dataclass
class FakeGraph:
    """Simulate one exact target and two owned graph links."""

    active: bool = True
    sink_name: str = "dual_sink"
    stream_ports: tuple[int, int] = (11, 12)
    sink_ports: tuple[int, int] = (21, 22)
    links: list[tuple[int, int]] = field(default_factory=list)
    process_pid: int | None = None
    stream_serial: int = 9001
    linked: bool = False
    link_visibility_delay: int = 0
    link_visibility_remaining: int = 0
    inspect_calls: int = 0

    def set_process_pid(self, pid: int) -> None:
        """Record the owned fake process identity."""
        self.process_pid = pid
        if not self.links and not self.linked:
            self.links = list(zip(self.stream_ports, self.sink_ports, strict=True))
            self.linked = True
            self.link_visibility_remaining = self.link_visibility_delay

    def inspect(self, target: BridgeTarget, stream_name: str) -> BridgeGraphSnapshot:
        """Return the current deterministic graph snapshot."""
        del target
        self.inspect_calls += 1
        if not self.active:
            self.links.clear()
            self.linked = False
            return BridgeGraphSnapshot(False, self.sink_name)
        visible_links = tuple(self.links)
        if self.link_visibility_remaining:
            visible_links = tuple(self.links[:-1])
            self.link_visibility_remaining -= 1
        return BridgeGraphSnapshot(
            self.active,
            self.sink_name,
            stream_name,
            self.stream_ports,
            self.sink_ports,
            visible_links if self.linked else (),
            self.stream_serial,
        )


@dataclass
class FakeProcess:
    """Collect PCM writes and emulate a successful consumer."""

    stdin: io.BytesIO = field(default_factory=NonClosingBytesIO)
    returncode: int | None = None
    pid: int = 4242
    graph: FakeGraph | None = None

    def poll(self) -> int | None:
        """Return the emulated process state."""
        return self.returncode

    def wait(self, timeout: float | None = None) -> int:
        """Return the configured process exit code."""
        del timeout
        self.returncode = 0 if self.returncode is None else self.returncode
        if self.graph is not None:
            self.graph.active = False
        return self.returncode

    def terminate(self) -> None:
        """Terminate the emulated consumer."""
        self.returncode = 0
        if self.graph is not None:
            self.graph.active = False

    def kill(self) -> None:
        """Force-stop the emulated consumer."""
        self.returncode = -9


@dataclass
class FakeFactory:
    """Record fixed argv and return one fake process."""

    process: FakeProcess = field(default_factory=FakeProcess)
    graph: FakeGraph | None = None
    calls: list[tuple[str, ...]] = field(default_factory=list)

    def __call__(self, args: tuple[str, ...]) -> FakeProcess:
        """Record process argv without spawning anything."""
        self.calls.append(args)
        self.process.graph = self.graph
        return self.process


def _target() -> BridgeTarget:
    """Build one deterministic owned route target."""
    return BridgeTarget("route-handle", "dual_sink", "lr")


def test_pw_play_argv_targets_exact_sink_without_fallback():
    """Build raw S16LE stereo argv targeting one exact sink."""
    assert build_pw_play_argv("dual_sink", "airplay_bridge_1") == (
        "pw-play",
        "--raw",
        "--target=dual_sink",
        "--rate=44100",
        "--channels=2",
        "--channel-map=FL,FR",
        "--format=s16",
        "-P",
        "node.name=airplay_bridge_1 node.dont-reconnect=true node.dont-fallback=true",
        "-",
    )


def test_pw_play_argv_accepts_stream_local_latency_without_changing_default():
    """Add only the explicit owned-stream latency option when requested."""
    argv = build_pw_play_argv("dual_sink", "airplay_bridge_1", latency_ms=300)

    assert "--latency=300ms" in argv
    assert "node.dont-reconnect=true" in argv[9]
    assert "node.dont-fallback=true" in argv[9]


@pytest.mark.parametrize("latency_ms", [True, 99, 1001, "300", 300.0])
def test_pw_play_rejects_invalid_stream_latency(latency_ms: object):
    """Reject unsafe or mistyped stream-local latency values."""
    with pytest.raises(PcmBridgeError, match="latency"):
        build_pw_play_argv("dual_sink", "airplay_bridge_1", latency_ms=latency_ms)


def test_bridge_starts_links_streams_and_writes_complete_frames():
    """Validate target, link exactly two ports, stream PCM, and clean links."""
    graph = FakeGraph()
    factory = FakeFactory(graph=graph)
    diagnostics = PcmStreamDiagnostics()
    bridge = OwnedPcmBridge(graph, factory, sleeper=lambda _: None, diagnostics=diagnostics)

    bridge.start(_target(), "airplay_bridge_1")
    bridge.write_from(io.BytesIO(b"\x00\x01\x02\x03" * 3))

    assert graph.links == []
    assert factory.calls[0][2] == "--target=dual_sink"
    assert factory.process.stdin.getvalue() == b"\x00\x01\x02\x03" * 3
    snapshot = diagnostics.snapshot()
    assert snapshot.output_bytes == 12
    assert snapshot.write_calls == 1
    assert snapshot.write_wait_calls == 0


def test_bridge_does_not_count_immediately_ready_fd_as_backpressure():
    """Classify an immediately writable descriptor separately from capacity wait."""
    read_fd, write_fd = os.pipe()
    try:
        graph = FakeGraph()
        factory = FakeFactory(graph=graph)
        factory.process.stdin = os.fdopen(write_fd, "wb", buffering=0)
        diagnostics = PcmStreamDiagnostics()
        bridge = OwnedPcmBridge(graph, factory, diagnostics=diagnostics)

        bridge.start(_target(), "airplay_bridge_fd")
        bridge.write_from(io.BytesIO(b"\x00\x01\x02\x03"))

        snapshot = diagnostics.snapshot()
        assert snapshot.output_bytes == 4
        assert snapshot.write_wait_calls == 0
    finally:
        os.close(read_fd)


def test_bridge_records_blocked_readiness_and_partial_acceptance():
    """Record a real readiness wait and partial writes without retaining PCM."""
    read_fd, write_fd = os.pipe()
    original_select = pcm_bridge_module.select.select
    original_write = pcm_bridge_module.os.write
    blocked = True
    writes = 0

    def select_once_not_ready(read, write, error, timeout):
        """Simulate one nonblocking readiness miss, then use the OS selector."""
        nonlocal blocked
        if not read and write and timeout == 0 and blocked:
            blocked = False
            return [], [], []
        return original_select(read, write, error, timeout)

    def write_in_two_parts(fd, data):
        """Make the owned descriptor accept two bounded partial writes."""
        nonlocal writes
        if writes == 0:
            writes += 1
            return original_write(fd, data[:2])
        return original_write(fd, data)

    try:
        graph = FakeGraph()
        factory = FakeFactory(graph=graph)
        factory.process.stdin = os.fdopen(write_fd, "wb", buffering=0)
        clock = iter((0.0, 0.1, 0.2, 0.3))
        diagnostics = PcmStreamDiagnostics(clock=lambda: next(clock))
        bridge = OwnedPcmBridge(graph, factory, diagnostics=diagnostics)

        with mock.patch.object(pcm_bridge_module.select, "select", select_once_not_ready):
            with mock.patch.object(pcm_bridge_module.os, "write", write_in_two_parts):
                bridge.start(_target(), "airplay_bridge_partial")
                bridge.write_from(io.BytesIO(b"\x00\x01\x02\x03"))

        snapshot = diagnostics.snapshot()
        assert snapshot.output_bytes == 4
        assert snapshot.write_wait_calls == 1
        assert snapshot.write_wait_seconds > 0
        assert snapshot.write_total_seconds >= snapshot.write_wait_seconds
    finally:
        os.close(read_fd)


def test_bridge_batches_small_pcm_chunks_and_bounds_graph_inspections():
    """Batch receiver-sized chunks without removing bounded ownership checks."""
    graph = FakeGraph()
    factory = FakeFactory(graph=graph)
    bridge = OwnedPcmBridge(graph, factory, sleeper=lambda _: None)
    payload = b"\x00\x01\x02\x03" * (64 * 1024 // 4)

    bridge.start(_target(), "airplay_bridge_1")
    bridge.write_from(ChunkedBytesIO(payload, 352))

    assert factory.process.stdin.getvalue() == payload
    assert graph.inspect_calls < len(payload) // 352


def test_bridge_polls_until_each_link_is_observed():
    """Allow graph link negotiation to settle before declaring startup complete."""
    graph = FakeGraph(link_visibility_delay=1)
    factory = FakeFactory(graph=graph)
    bridge = OwnedPcmBridge(graph, factory, sleeper=lambda _: None, poll_attempts=2)

    bridge.start(_target(), "airplay_bridge_1")

    assert graph.links == [(11, 21), (12, 22)]


def test_bridge_rejects_inactive_route_before_process_creation():
    """Refuse a missing route without spawning or linking a consumer."""
    graph = FakeGraph(active=False)
    factory = FakeFactory(graph=graph)

    with pytest.raises(PcmBridgeError, match="not active"):
        OwnedPcmBridge(graph, factory).start(_target(), "airplay_bridge_1")

    assert factory.calls == []


def test_bridge_rejects_partial_frame_and_cleans_owned_resources():
    """Stop safely when stdin contains a truncated stereo frame."""
    graph = FakeGraph()
    factory = FakeFactory(graph=graph)
    bridge = OwnedPcmBridge(graph, factory, sleeper=lambda _: None)
    bridge.start(_target(), "airplay_bridge_1")

    with pytest.raises(PcmBridgeError, match="incomplete stereo frame"):
        bridge.write_from(io.BytesIO(b"\x00\x01"))

    assert graph.links == []
    assert factory.process.returncode == 0


def test_bridge_stops_when_target_disappears_without_fallback():
    """Detect target loss before the next write and remove only owned links."""
    graph = FakeGraph()
    factory = FakeFactory(graph=graph)
    bridge = OwnedPcmBridge(graph, factory, sleeper=lambda _: None)
    bridge.start(_target(), "airplay_bridge_1")
    graph.active = False

    with pytest.raises(PcmBridgeError, match="not active"):
        bridge.write_from(io.BytesIO(b"\x00\x01\x02\x03"))

    assert graph.links == []


def test_bridge_health_rejects_dead_consumer_with_stale_graph():
    """Reject a dead pw-play process even when graph resources look unchanged."""
    graph = FakeGraph()
    factory = FakeFactory(graph=graph)
    bridge = OwnedPcmBridge(graph, factory, sleeper=lambda _: None)
    bridge.start(_target(), "airplay_bridge_1")
    factory.process.returncode = 1

    with pytest.raises(PcmBridgeError, match="consumer"):
        bridge.check_health()

    graph.active = False
    bridge.stop()


def test_bridge_rejects_unexpected_graph_links():
    """Do not report success when the observed graph contains extra links."""
    graph = FakeGraph(links=[(99, 100)], linked=True)
    factory = FakeFactory(graph=graph)
    bridge = OwnedPcmBridge(graph, factory, sleeper=lambda _: None)

    with pytest.raises(PcmBridgeError, match="preexisting links"):
        bridge.start(_target(), "airplay_bridge_1")

    assert graph.links == [(99, 100)]


def test_bridge_maps_process_failure_without_raw_details():
    """Report a safe process failure and clean links without exposing stderr."""
    graph = FakeGraph()
    factory = FakeFactory(process=FakeProcess(returncode=1), graph=graph)
    bridge = OwnedPcmBridge(graph, factory, sleeper=lambda _: None)
    bridge.start(_target(), "airplay_bridge_1")

    with pytest.raises(PcmBridgeError, match="unsuccessfully"):
        bridge.write_from(io.BytesIO())


@pytest.mark.parametrize("name", ["", "bad name", "bad;name", "x" * 129])
def test_pw_play_rejects_unsafe_names(name: str):
    """Reject sink or stream names that could alter target ownership."""
    with pytest.raises(PcmBridgeError):
        build_pw_play_argv(name, "airplay_bridge_1")
    with pytest.raises(PcmBridgeError):
        build_pw_play_argv("dual_sink", name)
