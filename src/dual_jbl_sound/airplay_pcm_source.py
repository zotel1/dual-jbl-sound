"""Non-blocking AirPlay receiver PCM source with bounded batching."""

from __future__ import annotations

import os
import select
import time
from collections.abc import Callable
from typing import BinaryIO, Protocol

from dual_jbl_sound.airplay_supervisor_types import (
    AirPlaySupervisorCancelled,
    AirPlaySupervisorError,
)


class ReceiverPcmProcess(Protocol):
    """Expose only receiver output and liveness needed by the PCM source."""

    stdout: BinaryIO

    def poll(self) -> int | None:
        """Return the receiver exit code when it has terminated."""


class ReceiverPcmSource:
    """Read receiver PCM while monitoring cancellation, exit, and stderr."""

    _BATCH_BYTES, _BATCH_INTERVAL = 16 * 1024, 0.05

    def __init__(
        self,
        process: ReceiverPcmProcess,
        prefix: bytes,
        cancelled: Callable[[], bool],
        health_check: Callable[[], None],
        drain_stderr: Callable[[], None],
        poll_interval: float,
        health_interval: float,
        monitor_health: bool = True,
    ) -> None:
        """Configure one non-blocking source wrapper around receiver stdout."""
        self._process = process
        self._prefix = prefix
        self._cancelled = cancelled
        self._health_check = health_check
        self._drain_stderr = drain_stderr
        self._poll_interval = poll_interval
        self._health_interval, self._monitor_health, self._last_health = (
            health_interval,
            monitor_health,
            0.0,
        )

    def read(self, size: int = 65536) -> bytes:
        """Return bounded PCM while checking cancellation and health safely."""
        if type(size) is not int or size <= 0:
            raise AirPlaySupervisorError("Receiver PCM read size is invalid.")
        self._drain_stderr()
        if self._cancelled():
            raise AirPlaySupervisorCancelled("AirPlay receiver was cancelled.")
        buffer = bytearray()
        capacity = min(size, self._BATCH_BYTES)
        if self._prefix:
            buffer.extend(self._prefix[:capacity])
            self._prefix = self._prefix[capacity:]
            if self._prefix or len(buffer) >= capacity:
                self._check_health_if_due(force=True)
                return bytes(buffer)
        descriptor = self._descriptor(self._process.stdout)
        deadline = time.monotonic() + self._BATCH_INTERVAL
        while True:
            self._drain_stderr()
            if self._cancelled():
                raise AirPlaySupervisorCancelled("AirPlay receiver was cancelled.")
            remaining = deadline - time.monotonic()
            timeout = (
                self._poll_interval if not buffer else min(self._poll_interval, max(0, remaining))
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
            read_size = min(capacity - len(buffer), self._BATCH_BYTES - len(buffer))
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
            if self._monitor_health:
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
