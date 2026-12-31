"""Owned PCM bridge orchestration for a previously active local route."""

from __future__ import annotations

import os
import select
import subprocess
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import BinaryIO, Protocol


class PcmBridgeError(RuntimeError):
    """Represent a safe bridge startup, streaming, or cleanup failure."""


@dataclass(frozen=True)
class BridgeTarget:
    """Identify the already-owned route sink without persisting numeric IDs."""

    route_handle: str
    sink_name: str
    mode: str


@dataclass(frozen=True)
class BridgeGraphSnapshot:
    """Describe only observed bridge ports and owned links."""

    route_active: bool
    sink_name: str
    stream_name: str | None = None
    stream_ports: tuple[int, int] | None = None
    sink_ports: tuple[int, int] | None = None
    links: tuple[tuple[int, int], ...] = ()
    stream_serial: int | None = None


class BridgeGraph(Protocol):
    """Inspect only the exact route and stream resources owned by the bridge."""

    def inspect(self, target: BridgeTarget, stream_name: str) -> BridgeGraphSnapshot:
        """Return a fresh route and graph snapshot without changing resources."""

    def set_process_pid(self, pid: int) -> None:
        """Bind subsequent graph observations to the owned consumer process."""

class BridgeProcess(Protocol):
    """Describe the limited process surface used by the bridge."""

    stdin: BinaryIO
    pid: int

    def poll(self) -> int | None:
        """Return the process exit code when it has terminated."""

    def wait(self, timeout: float | None = None) -> int:
        """Wait for process termination with a finite timeout."""

    def terminate(self) -> None:
        """Request process termination."""

    def kill(self) -> None:
        """Force process termination after a bounded grace period."""


class BridgeProcessFactory(Protocol):
    """Create a stdout PCM consumer with a fixed argv and no shell."""

    def __call__(self, args: tuple[str, ...]) -> BridgeProcess:
        """Start one process whose stdin accepts raw PCM."""


def build_pw_play_argv(sink_name: str, stream_name: str) -> tuple[str, ...]:
    """Build pw-play argv targeting one exact safe sink and stream name."""
    safe_characters = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_.-"
    for label, value in (("sink", sink_name), ("stream", stream_name)):
        if not isinstance(value, str) or not value or len(value) > 128:
            raise PcmBridgeError(f"Bridge {label} name is invalid.")
        if any(character not in safe_characters for character in value):
            raise PcmBridgeError(f"Bridge {label} name contains unsafe characters.")
    properties = (
        f"node.name={stream_name} "
        "node.dont-reconnect=true node.dont-fallback=true"
    )
    return (
        "pw-play",
        "--raw",
        f"--target={sink_name}",
        "--rate=44100",
        "--channels=2",
        "--channel-map=FL,FR",
        "--format=s16",
        "-P",
        properties,
        "-",
    )


class OwnedPcmBridge:
    """Stream S16LE stereo PCM only after exact route and graph validation."""

    _FRAME_BYTES = 4
    _CHUNK_BYTES = 64 * 1024
    _BATCH_BYTES = 16 * 1024

    def __init__(
        self,
        graph: BridgeGraph,
        process_factory: BridgeProcessFactory,
        sleeper: Callable[[float], None] = time.sleep,
        poll_attempts: int = 10,
        poll_interval: float = 0.02,
        stop_timeout: float = 1.0,
        health_interval: float = 0.05,
    ) -> None:
        """Configure graph ownership checks and finite process polling."""
        if (
            not 1 <= poll_attempts <= 100
            or not 0 < poll_interval <= 1
            or not 0 < stop_timeout <= 10
            or not 0 < health_interval <= 1
        ):
            raise ValueError("Bridge polling and stop timeouts are out of bounds.")
        self._graph = graph
        self._process_factory = process_factory
        self._sleeper = sleeper
        self._poll_attempts = poll_attempts
        self._poll_interval = poll_interval
        self._stop_timeout = stop_timeout
        self._process: BridgeProcess | None = None
        self._target: BridgeTarget | None = None
        self._links: tuple[tuple[int, int], ...] = ()
        self._stream_name: str | None = None
        self._stream_serial: int | None = None
        self._io_timeout = stop_timeout
        self._health_interval = health_interval
        self._last_health, self._bytes_since_health = 0.0, 0

    def start(self, target: BridgeTarget, stream_name: str) -> None:
        """Start and link one owned stream, refusing missing or ambiguous targets."""
        if self._process is not None:
            raise PcmBridgeError("PCM bridge is already active.")
        self._validate_target(target)
        self._validate_snapshot(
            target, self._graph.inspect(target, stream_name), stream_name, False
        )
        process = self._process_factory(build_pw_play_argv(target.sink_name, stream_name))
        self._process = process
        self._target = target
        self._stream_name = stream_name
        try:
            if process.stdin is None:
                raise PcmBridgeError("PCM consumer has no writable stdin.")
            self._graph.set_process_pid(process.pid)
            snapshot = self._wait_for_stream(target, stream_name)
            assert snapshot.stream_ports is not None and snapshot.sink_ports is not None
            self._stream_serial = snapshot.stream_serial
            links = tuple(zip(snapshot.stream_ports, snapshot.sink_ports, strict=True))
            self._wait_for_links(
                target,
                stream_name,
                links,
                self._stream_serial,
                snapshot.stream_ports,
                snapshot.sink_ports,
            )
            self._links = links
            final = self._graph.inspect(target, stream_name)
            self._validate_snapshot(target, final, stream_name, True, self._stream_serial)
            if set(final.links) != set(links):
                raise PcmBridgeError("PCM bridge links are not exact and owned.")
        except Exception as error:
            self.stop()
            if isinstance(error, PcmBridgeError):
                raise
            raise PcmBridgeError("PCM bridge startup failed safely.") from error

    def write_from(self, source: BinaryIO) -> None:
        """Copy bounded PCM batches with periodic exact ownership checks."""
        if self._process is None or self._target is None or self._stream_name is None:
            raise PcmBridgeError("PCM bridge is not active.")
        try:
            self._revalidate_graph(require_process=False)
            pending = b""
            while True:
                chunk = self._read_ready(source)
                if not chunk:
                    break
                if not isinstance(chunk, bytes):
                    raise PcmBridgeError("PCM input must be binary S16LE data.")
                data = pending + chunk
                complete = len(data) - len(data) % self._FRAME_BYTES
                if complete:
                    self._write_ready(data[:complete])
                pending = data[complete:]
            if pending:
                raise PcmBridgeError("PCM input ended with an incomplete stereo frame.")
            self._process.stdin.close()
            if self._process.wait(timeout=self._stop_timeout) != 0:
                raise PcmBridgeError("PCM consumer exited unsuccessfully.")
            self.stop()
        except PcmBridgeError:
            self.stop()
            raise
        except (BrokenPipeError, OSError, subprocess.TimeoutExpired) as error:
            self.stop()
            raise PcmBridgeError("PCM streaming failed safely.") from error

    def stop(self) -> None:
        """Stop the owned process and verify its graph resources disappeared."""
        cleanup_error: Exception | None = None
        process = self._process
        if process is not None:
            try:
                if process.poll() is None:
                    process.terminate()
                    try:
                        process.wait(timeout=self._stop_timeout)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait(timeout=self._stop_timeout)
            except (OSError, subprocess.TimeoutExpired) as error:
                cleanup_error = cleanup_error or error
        if self._target is not None and self._stream_name is not None:
            try:
                snapshot = self._graph.inspect(self._target, self._stream_name)
                if snapshot.stream_name == self._stream_name or snapshot.links:
                    raise PcmBridgeError("PCM bridge resources remained after process exit.")
            except Exception as error:
                cleanup_error = cleanup_error or error
        self._process = None
        self._links = ()
        self._target = None
        self._stream_name, self._stream_serial = None, None
        if cleanup_error is not None:
            raise PcmBridgeError("PCM bridge cleanup failed safely.") from cleanup_error

    def _read_ready(self, source: BinaryIO) -> bytes:
        """Read one bounded chunk, waiting finitely when the source has an FD."""
        try:
            descriptor = source.fileno()
        except (AttributeError, OSError, ValueError):
            descriptor = None
        watch = descriptor if descriptor is not None else source
        try:
            ready, _, _ = select.select([watch], [], [], self._io_timeout)
        except (OSError, TypeError):
            ready = [watch]
        if not ready:
            raise PcmBridgeError("PCM input was idle beyond the bounded timeout.")
        if descriptor is not None:
            return os.read(descriptor, self._CHUNK_BYTES)
        return source.read(self._CHUNK_BYTES)

    def _write_ready(self, data: bytes) -> None:
        """Write one complete bounded chunk after waiting for consumer capacity."""
        try:
            descriptor = self._process.stdin.fileno()
        except (AttributeError, OSError, ValueError):
            descriptor = None
        if descriptor is None:
            offset = 0
            while offset < len(data):
                self._revalidate_if_due()
                part = data[offset : offset + self._BATCH_BYTES]
                self._process.stdin.write(part)
                self._process.stdin.flush()
                offset += len(part)
                self._bytes_since_health += len(part)
            return
        offset = 0
        deadline = time.monotonic() + self._io_timeout
        while offset < len(data):
            self._revalidate_if_due()
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise PcmBridgeError("PCM consumer did not accept data before timeout.")
            try:
                _, ready, _ = select.select([], [descriptor], [], remaining)
            except OSError as error:
                raise PcmBridgeError("PCM consumer readiness check failed.") from error
            if not ready:
                raise PcmBridgeError("PCM consumer did not accept data before timeout.")
            self._revalidate_if_due()
            try:
                written = os.write(descriptor, data[offset:])
            except BlockingIOError:
                continue
            if written <= 0:
                raise PcmBridgeError("PCM consumer closed its input.")
            offset += written
            self._bytes_since_health += written

    def _revalidate_graph(self, require_process: bool = True) -> None:
        """Recheck exact route, stream serial, and links at a bounded cadence."""
        if self._process is None or (require_process and self._process.poll() is not None):
            raise PcmBridgeError("PCM consumer is no longer active.")
        if self._target is None or self._stream_name is None:
            raise PcmBridgeError("PCM bridge is not active.")
        snapshot = self._graph.inspect(self._target, self._stream_name)
        self._validate_snapshot(
            self._target, snapshot, self._stream_name, True, self._stream_serial
        )
        if set(snapshot.links) != set(self._links):
            raise PcmBridgeError("PCM bridge links changed during streaming.")
        self._last_health, self._bytes_since_health = time.monotonic(), 0

    def _revalidate_if_due(self) -> None:
        """Refresh ownership before a write when time or bytes exceed the bound."""
        if self._process is None or self._process.poll() is not None:
            raise PcmBridgeError("PCM consumer is no longer active.")
        if (
            self._last_health <= 0
            or time.monotonic() - self._last_health >= self._health_interval
            or self._bytes_since_health >= self._BATCH_BYTES
        ):
            self._revalidate_graph()

    def check_health(self) -> None:
        """Revalidate the active bridge for an external supervisor wait loop."""
        self._revalidate_graph()

    def _wait_for_stream(self, target: BridgeTarget, stream_name: str) -> BridgeGraphSnapshot:
        """Poll for one exact stream without waiting indefinitely."""
        for attempt in range(self._poll_attempts):
            snapshot = self._graph.inspect(target, stream_name)
            if not snapshot.route_active:
                raise PcmBridgeError("Owned route stopped while PCM stream was starting.")
            if snapshot.stream_ports and snapshot.sink_ports:
                return snapshot
            if attempt + 1 < self._poll_attempts:
                self._sleeper(self._poll_interval)
        raise PcmBridgeError("PCM stream did not materialize safely.")

    def _wait_for_links(
        self,
        target: BridgeTarget,
        stream_name: str,
        expected_links: tuple[tuple[int, int], ...],
        serial: int | None,
        stream_ports: tuple[int, int],
        sink_ports: tuple[int, int],
    ) -> None:
        """Poll until each newly created link is observed exactly in the graph."""
        for attempt in range(self._poll_attempts):
            snapshot = self._graph.inspect(target, stream_name)
            self._validate_snapshot(
                target, snapshot, stream_name, False, serial, tuple(snapshot.links)
            )
            if snapshot.stream_ports != stream_ports or snapshot.sink_ports != sink_ports:
                raise PcmBridgeError("PCM bridge ports changed while linking.")
            if not set(snapshot.links) <= set(expected_links):
                raise PcmBridgeError("PCM bridge observed an unexpected link.")
            if set(snapshot.links) == set(expected_links):
                return
            if attempt + 1 < self._poll_attempts:
                self._sleeper(self._poll_interval)
        raise PcmBridgeError("PCM bridge links did not materialize safely.")

    @staticmethod
    def _validate_target(target: BridgeTarget) -> None:
        """Reject incomplete opaque route ownership before process creation."""
        if not all(
            isinstance(value, str) and value
            for value in (target.route_handle, target.sink_name)
        ):
            raise PcmBridgeError("PCM bridge target ownership is invalid.")
        if target.mode not in {"mono", "lr"}:
            raise PcmBridgeError("PCM bridge route mode is unsupported.")

    @staticmethod
    def _validate_snapshot(
        target: BridgeTarget,
        snapshot: BridgeGraphSnapshot,
        stream_name: str,
        linked: bool,
        expected_serial: int | None = None,
        expected_links: tuple[tuple[int, int], ...] = (),
    ) -> None:
        """Require active route, exact sink, stream identity, and two-channel ports."""
        if not snapshot.route_active or snapshot.sink_name != target.sink_name:
            raise PcmBridgeError("Owned route is not active or its sink changed.")
        if snapshot.stream_name not in {None, stream_name}:
            raise PcmBridgeError("Unexpected PCM stream ownership.")
        if expected_serial is not None and snapshot.stream_serial != expected_serial:
            raise PcmBridgeError("PCM stream identity changed.")
        if linked and (
            snapshot.stream_ports is None
            or snapshot.sink_ports is None
            or len(snapshot.links) != 2
        ):
            raise PcmBridgeError("PCM bridge links are not exact and owned.")
        if linked:
            expected = set(zip(snapshot.stream_ports, snapshot.sink_ports, strict=True))
            if set(snapshot.links) != expected:
                raise PcmBridgeError("PCM bridge links are not exact and owned.")
        elif set(snapshot.links) != set(expected_links):
            raise PcmBridgeError("PCM stream already has preexisting links.")
