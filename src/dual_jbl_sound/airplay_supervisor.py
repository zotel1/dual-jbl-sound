"""Fail-closed foreground supervisor for a classic AirPlay PCM receiver."""

from __future__ import annotations

import os
import secrets
import select
import subprocess
import threading
import time
from collections.abc import Callable
from typing import BinaryIO, Protocol

from dual_jbl_sound.airplay_config import (
    AirPlayReceiverConfig,
    build_shairport_argv,
)
from dual_jbl_sound.airplay_config_store import PrivateReceiverConfig
from dual_jbl_sound.airplay_pcm_prefetch import PcmPrefetchError, PcmPrefetchSource
from dual_jbl_sound.airplay_supervisor_types import AirPlaySupervisorError
from dual_jbl_sound.pcm_bridge import BridgeTarget, OwnedPcmBridge, PcmBridgeError


class AirPlayContainmentGate(Protocol):
    """Prove that launching a wildcard-listening receiver is currently allowed."""

    def verified(self) -> bool:
        """Return true only when the real network boundary was verified."""


class ReceiverProcess(Protocol):
    """Expose only the owned receiver process lifecycle and output pipes."""

    stdout: BinaryIO
    stderr: BinaryIO

    def poll(self) -> int | None:
        """Return the receiver exit code when it has terminated."""

    def wait(self, timeout: float | None = None) -> int:
        """Wait for receiver termination with a bounded timeout."""

    def terminate(self) -> None:
        """Request termination of the owned receiver."""

    def kill(self) -> None:
        """Force termination after a bounded grace period."""


class ReceiverProcessFactory(Protocol):
    """Create one receiver with stdout PCM and independent stderr pipes."""

    def __call__(self, args: tuple[str, ...]) -> ReceiverProcess:
        """Start the fixed receiver argv without a shell."""


class SubprocessReceiverFactory:
    """Start Shairport Sync with private stdout/stderr pipes and no shell."""

    def __init__(self, popen: Callable[..., ReceiverProcess] = subprocess.Popen) -> None:
        """Configure the injectable subprocess constructor."""
        self._popen = popen

    def __call__(self, args: tuple[str, ...]) -> ReceiverProcess:
        """Start one fixed receiver argv without exposing configuration secrets."""
        process = self._popen(
            list(args),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            shell=False,
            bufsize=0,
        )
        try:
            for stream in (process.stdout, process.stderr):
                if stream is not None:
                    os.set_blocking(stream.fileno(), False)
        except (OSError, ValueError) as error:
            _abort_process(process, 1.0)
            raise AirPlaySupervisorError(
                "Receiver pipes could not be configured safely."
            ) from error
        return process


class _ReceiverPcmSource:
    """Read receiver PCM while monitoring cancellation, exit, and stderr."""

    def __init__(
        self,
        process: ReceiverProcess,
        prefix: bytes,
        cancelled: Callable[[], bool],
        health_check: Callable[[], None],
        drain_stderr: Callable[[], None],
        poll_interval: float,
        health_interval: float,
    ) -> None:
        """Configure one non-blocking source wrapper around receiver stdout."""
        self._process = process
        self._prefix = prefix
        self._cancelled = cancelled
        self._health_check = health_check
        self._drain_stderr = drain_stderr
        self._poll_interval = poll_interval
        self._health_interval = health_interval
        self._last_health = 0.0
        self._batch_bytes = 16 * 1024
        self._batch_interval = 0.05

    def read(self, size: int = 65536) -> bytes:
        """Return PCM bytes, waiting without an idle timeout until cancellation or EOF."""
        if type(size) is not int or size <= 0:
            raise AirPlaySupervisorError("Receiver PCM read size is invalid.")
        self._drain_stderr()
        if self._cancelled():
            raise AirPlaySupervisorError("AirPlay receiver was cancelled.")
        buffer = bytearray()
        capacity = min(size, self._batch_bytes)
        if self._prefix:
            buffer.extend(self._prefix[:capacity])
            self._prefix = self._prefix[capacity:]
            if self._prefix or len(buffer) >= capacity:
                self._check_health_if_due(force=True)
                return bytes(buffer)
        descriptor = self._descriptor(self._process.stdout)
        deadline = time.monotonic() + self._batch_interval
        while True:
            self._drain_stderr()
            if self._cancelled():
                raise AirPlaySupervisorError("AirPlay receiver was cancelled.")
            remaining = deadline - time.monotonic()
            timeout = self._poll_interval if not buffer else min(
                self._poll_interval, max(0, remaining)
            )
            ready, _, _ = select.select([descriptor], [], [], timeout)
            if not ready:
                self._check_health_if_due()
                if self._process.poll() is not None:
                    self._check_health_if_due(force=True)
                    return bytes(buffer)
                if buffer and time.monotonic() >= deadline:
                    return bytes(buffer)
                continue
            read_size = min(capacity - len(buffer), self._batch_bytes - len(buffer))
            data = os.read(descriptor, read_size)
            if data:
                buffer.extend(data)
                if len(buffer) >= capacity or time.monotonic() >= deadline:
                    self._check_health_if_due()
                    return bytes(buffer)
                continue
            self._check_health_if_due(force=True)
            return bytes(buffer)

    def _check_health_if_due(self, force: bool = False) -> None:
        """Refresh route and process health at a bounded cadence while waiting."""
        now = time.monotonic()
        if force or self._last_health <= 0 or now - self._last_health >= self._health_interval:
            self._health_check()
            self._last_health = now

    @staticmethod
    def _descriptor(stream: BinaryIO) -> int:
        """Return one valid file descriptor for a receiver pipe."""
        try:
            descriptor = stream.fileno()
        except (AttributeError, OSError, ValueError) as error:
            raise AirPlaySupervisorError("Receiver stdout is not a readable pipe.") from error
        if type(descriptor) is not int or descriptor < 0:
            raise AirPlaySupervisorError("Receiver stdout descriptor is invalid.")
        return descriptor


class AirPlayReceiverSupervisor:
    """Run one gated receiver and owned PCM bridge in the foreground."""

    def __init__(
        self,
        config: AirPlayReceiverConfig,
        containment: AirPlayContainmentGate,
        config_store: PrivateReceiverConfig,
        receiver_factory: ReceiverProcessFactory,
        target_provider: Callable[[], BridgeTarget],
        bridge_factory: Callable[[], OwnedPcmBridge],
        route_validator: Callable[[BridgeTarget], bool],
        poll_interval: float = 0.05,
        stop_timeout: float = 1.0,
        health_interval: float = 0.05,
    ) -> None:
        """Configure a gated, injectable foreground receiver supervisor."""
        if (
            not 0 < poll_interval <= 1
            or not 0 < stop_timeout <= 10
            or not 0 < health_interval <= 1
        ):
            raise ValueError("Supervisor polling and stop timeouts are out of bounds.")
        self._config = config
        self._containment = containment
        self._config_store = config_store
        self._receiver_factory = receiver_factory
        self._target_provider = target_provider
        self._bridge_factory = bridge_factory
        self._route_validator = route_validator
        self._poll_interval = poll_interval
        self._stop_timeout = stop_timeout
        self._health_interval = health_interval
        self._stderr_bytes_seen = 0

    def run(self, cancelled: Callable[[], bool] = lambda: False) -> None:
        """Launch only after containment is verified and stream owned PCM to the route."""
        if not self._containment.verified():
            raise AirPlaySupervisorError("AirPlay launch requires verified network containment.")
        target = self._target_provider()
        self._check_health(target, None)
        process: ReceiverProcess | None = None
        bridge: OwnedPcmBridge | None = None
        prefetch: PcmPrefetchSource | None = None
        prefetch_stop = threading.Event()
        with self._config_store.materialize(self._config) as config_path:
            try:
                process = self._receiver_factory(build_shairport_argv(str(config_path)))
                prefix = self._wait_for_pcm(process, cancelled, target)
                bridge = self._bridge_factory()
                bridge.start(target, f"dual_jbl_sound_airplay_{secrets.token_hex(8)}")
                source = _ReceiverPcmSource(
                    process,
                    prefix,
                    lambda: cancelled() or prefetch_stop.is_set(),
                    lambda: self._check_health(target, bridge),
                    lambda: self._drain_stderr(process),
                    self._poll_interval,
                    self._health_interval,
                )
                prefetch = PcmPrefetchSource(source, join_timeout=self._stop_timeout)
                prefetch.start()
                bridge.write_from(prefetch)
                self._drain_stderr(process)
                exit_code = self._wait_for_receiver_exit(process, cancelled, target)
                if exit_code != 0:
                    raise AirPlaySupervisorError("AirPlay receiver exited unsuccessfully.")
            except PcmPrefetchError as error:
                if isinstance(error.__cause__, AirPlaySupervisorError):
                    raise error.__cause__ from None
                raise AirPlaySupervisorError("AirPlay receiver stopped safely.") from error
            except (OSError, PcmBridgeError) as error:
                raise AirPlaySupervisorError("AirPlay receiver stopped safely.") from error
            finally:
                prefetch_stop.set()
                self._cleanup(bridge, process, prefetch)

    def _wait_for_pcm(
        self,
        process: ReceiverProcess,
        cancelled: Callable[[], bool],
        target: BridgeTarget,
    ) -> bytes:
        """Wait for initial PCM without starting PipeWire or imposing an idle timeout."""
        descriptor = _ReceiverPcmSource._descriptor(process.stdout)
        while True:
            self._drain_stderr(process)
            if cancelled():
                raise AirPlaySupervisorError("AirPlay receiver was cancelled.")
            self._check_health(target, None)
            if process.poll() is not None:
                raise AirPlaySupervisorError("AirPlay receiver exited before PCM output.")
            ready, _, _ = select.select([descriptor], [], [], self._poll_interval)
            if ready:
                data = os.read(descriptor, 65536)
                if data:
                    return data
                raise AirPlaySupervisorError("AirPlay receiver closed before PCM output.")

    def _drain_stderr(self, process: ReceiverProcess) -> None:
        """Drain bounded receiver diagnostics without returning raw output."""
        descriptor = _ReceiverPcmSource._descriptor(process.stderr)
        drained = 0
        try:
            while drained < 8192:
                chunk = os.read(descriptor, min(1024, 8192 - drained))
                if not chunk:
                    return
                drained += len(chunk)
                self._stderr_bytes_seen += len(chunk)
        except (BlockingIOError, OSError):
            return

    def _wait_for_receiver_exit(
        self,
        process: ReceiverProcess,
        cancelled: Callable[[], bool],
        target: BridgeTarget,
    ) -> int:
        """Wait briefly for a receiver that closed stdout while still alive."""
        deadline = time.monotonic() + self._stop_timeout
        while True:
            self._drain_stderr(process)
            if cancelled():
                raise AirPlaySupervisorError("AirPlay receiver was cancelled.")
            self._check_health(target, None)
            exit_code = process.poll()
            if exit_code is not None:
                return exit_code
            if time.monotonic() >= deadline:
                raise AirPlaySupervisorError("AirPlay receiver did not exit after PCM EOF.")
            time.sleep(min(self._poll_interval, deadline - time.monotonic()))

    def _check_health(self, target: BridgeTarget, bridge: OwnedPcmBridge | None) -> None:
        """Recheck gate, route identity, and bridge graph during receiver pauses."""
        if not self._containment.verified():
            raise AirPlaySupervisorError("AirPlay containment or route ownership changed.")
        if bridge is not None:
            try:
                bridge.check_health()
            except PcmBridgeError as error:
                raise AirPlaySupervisorError("Owned PCM route is no longer healthy.") from error
        elif not self._route_validator(target):
            raise AirPlaySupervisorError("AirPlay containment or route ownership changed.")

    def _cleanup(
        self,
        bridge: OwnedPcmBridge | None,
        process: ReceiverProcess | None,
        prefetch: PcmPrefetchSource | None,
    ) -> None:
        """Stop bridge then receiver, close pipes, and propagate cleanup failure."""
        failure: Exception | None = None
        if prefetch is not None:
            try:
                prefetch.stop()
            except Exception as error:
                failure = error
        if bridge is not None:
            try:
                bridge.stop()
            except Exception as error:
                failure = error
        if process is not None:
            try:
                _terminate_process(process, self._stop_timeout)
            except Exception as error:
                failure = failure or error
            try:
                _close_process_pipes(process)
            except (OSError, ValueError) as error:
                failure = failure or error
        if failure is not None:
            raise AirPlaySupervisorError("AirPlay receiver cleanup failed safely.") from failure


def _terminate_process(process: ReceiverProcess, timeout: float) -> None:
    """Terminate, reap, and force-kill one owned process within a bounded timeout."""
    if process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=timeout)


def _abort_process(process: ReceiverProcess, timeout: float) -> None:
    """Best-effort terminate, kill, reap, and close a process after setup failure."""
    failure: Exception | None = None
    try:
        _terminate_process(process, timeout)
    except Exception as error:
        failure = error
        try:
            process.kill()
            process.wait(timeout=timeout)
        except Exception as error:
            failure = failure or error
    try:
        _close_process_pipes(process)
    except Exception as error:
        failure = failure or error
    if failure is not None:
        raise failure


def _close_process_pipes(process: ReceiverProcess) -> None:
    """Close only the owned receiver stdout and stderr pipes."""
    failure: Exception | None = None
    for stream in (process.stdout, process.stderr):
        try:
            stream.close()
        except Exception as error:
            failure = failure or error
    if failure is not None:
        raise failure
