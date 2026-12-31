"""Fail-closed foreground supervisor for a classic AirPlay PCM receiver."""

from __future__ import annotations

import os
import select
import stat
import subprocess
import tempfile
import time
from collections.abc import Callable
from contextlib import contextmanager
from pathlib import Path
from typing import BinaryIO, Protocol

from dual_jbl_sound.airplay_config import (
    AirPlayReceiverConfig,
    build_shairport_argv,
    render_shairport_config,
)
from dual_jbl_sound.pcm_bridge import BridgeTarget, OwnedPcmBridge, PcmBridgeError


class AirPlaySupervisorError(RuntimeError):
    """Represent a safe receiver supervisor or containment failure."""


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


class PrivateReceiverConfig:
    """Materialize one receiver config under a private runtime directory."""

    _DIR_MODE = 0o700
    _FILE_MODE = 0o600
    _MAX_BYTES = 16 * 1024

    def __init__(self, base_dir: Path | None = None) -> None:
        """Use an injected directory or a validated XDG runtime subdirectory."""
        if base_dir is None:
            runtime = os.environ.get("XDG_RUNTIME_DIR")
            if not runtime:
                raise AirPlaySupervisorError("XDG_RUNTIME_DIR is required for receiver state.")
            root = Path(runtime)
            self._validate_directory(root, self._DIR_MODE, "runtime directory")
            base_dir = root / "dual-jbl-sound" / "airplay"
        self._base_dir = base_dir

    @property
    def base_dir(self) -> Path:
        """Return the private directory without reading its contents."""
        return self._base_dir

    @contextmanager
    def materialize(self, config: AirPlayReceiverConfig):
        """Write one private config atomically and remove it after the run."""
        self._ensure_directory()
        path = self._base_dir / "receiver.conf"
        self._reject_unsafe_path(path)
        payload = render_shairport_config(config).encode("utf-8")
        if len(payload) > self._MAX_BYTES:
            raise AirPlaySupervisorError("Receiver configuration is too large.")
        temporary: Path | None = None
        try:
            fd, raw_path = tempfile.mkstemp(prefix=".receiver-", dir=self._base_dir)
            temporary = Path(raw_path)
            os.fchmod(fd, self._FILE_MODE)
            with os.fdopen(fd, "wb") as stream:
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, path)
            temporary = None
            yield path
        except OSError as error:
            raise AirPlaySupervisorError(
                "Could not create private receiver configuration."
            ) from error
        finally:
            if temporary is not None:
                self._remove_regular(temporary)
            self._remove_regular(path)

    def _ensure_directory(self) -> None:
        """Create and validate only the private receiver directory chain."""
        parent = self._base_dir.parent
        self._ensure_parent(parent)
        self._ensure_one_directory(self._base_dir)

    def _ensure_parent(self, path: Path) -> None:
        """Create one private parent while rejecting symlinks and unsafe owners."""
        if path.exists() or path.is_symlink():
            self._validate_directory(path, self._DIR_MODE, "receiver parent")
            return
        self._ensure_parent(path.parent)
        path.mkdir(mode=self._DIR_MODE)
        self._validate_directory(path, self._DIR_MODE, "receiver parent")

    def _ensure_one_directory(self, path: Path) -> None:
        """Create or validate one exact private directory."""
        if path.is_symlink():
            raise AirPlaySupervisorError("Receiver state directory must not be a symlink.")
        if not path.exists():
            path.mkdir(mode=self._DIR_MODE)
        self._validate_directory(path, self._DIR_MODE, "receiver state directory")

    @staticmethod
    def _validate_directory(path: Path, mode: int, label: str) -> None:
        """Require one existing regular directory owned by this user."""
        try:
            info = path.lstat()
        except OSError as error:
            raise AirPlaySupervisorError(f"Unsafe {label}.") from error
        if (
            not stat.S_ISDIR(info.st_mode)
            or info.st_uid != os.getuid()
            or stat.S_IMODE(info.st_mode) != mode
        ):
            raise AirPlaySupervisorError(f"Unsafe {label}.")

    @staticmethod
    def _reject_unsafe_path(path: Path) -> None:
        """Reject a symlink or special existing receiver config path."""
        if not path.exists() and not path.is_symlink():
            return
        try:
            info = path.lstat()
        except OSError as error:
            raise AirPlaySupervisorError("Receiver configuration path is unsafe.") from error
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid():
            raise AirPlaySupervisorError("Receiver configuration path is unsafe.")

    @staticmethod
    def _remove_regular(path: Path) -> None:
        """Remove only an owned regular file or leave an absent path alone."""
        try:
            info = path.lstat()
        except FileNotFoundError:
            return
        except OSError:
            return
        if stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid():
            try:
                path.unlink()
            except OSError:
                pass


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
        for stream in (process.stdout, process.stderr):
            if stream is not None:
                os.set_blocking(stream.fileno(), False)
        return process


class _ReceiverPcmSource:
    """Read receiver PCM while monitoring cancellation, exit, and stderr."""

    def __init__(
        self,
        process: ReceiverProcess,
        prefix: bytes,
        cancelled: Callable[[], bool],
        drain_stderr: Callable[[], None],
        poll_interval: float,
    ) -> None:
        """Configure one non-blocking source wrapper around receiver stdout."""
        self._process = process
        self._prefix = prefix
        self._cancelled = cancelled
        self._drain_stderr = drain_stderr
        self._poll_interval = poll_interval

    def read(self, size: int = 65536) -> bytes:
        """Return PCM bytes, waiting without an idle timeout until cancellation or EOF."""
        if self._prefix:
            chunk, self._prefix = self._prefix[:size], self._prefix[size:]
            return chunk
        descriptor = self._descriptor(self._process.stdout)
        while True:
            self._drain_stderr()
            if self._cancelled():
                raise AirPlaySupervisorError("AirPlay receiver was cancelled.")
            ready, _, _ = select.select([descriptor], [], [], self._poll_interval)
            if not ready:
                if self._process.poll() is not None:
                    return b""
                continue
            data = os.read(descriptor, size)
            if data:
                return data
            return b""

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
        sleeper: Callable[[float], None] = time.sleep,
        poll_interval: float = 0.05,
        stop_timeout: float = 1.0,
    ) -> None:
        """Configure a gated, injectable foreground receiver supervisor."""
        if not 0 < poll_interval <= 1 or not 0 < stop_timeout <= 10:
            raise ValueError("Supervisor polling and stop timeouts are out of bounds.")
        self._config = config
        self._containment = containment
        self._config_store = config_store
        self._receiver_factory = receiver_factory
        self._target_provider = target_provider
        self._bridge_factory = bridge_factory
        self._sleeper = sleeper
        self._poll_interval = poll_interval
        self._stop_timeout = stop_timeout
        self._stderr = bytearray()

    def run(self, cancelled: Callable[[], bool] = lambda: False) -> None:
        """Launch only after containment is verified and stream owned PCM to the route."""
        if not self._containment.verified():
            raise AirPlaySupervisorError("AirPlay launch requires verified network containment.")
        target = self._target_provider()
        process: ReceiverProcess | None = None
        bridge: OwnedPcmBridge | None = None
        try:
            with self._config_store.materialize(self._config) as config_path:
                process = self._receiver_factory(build_shairport_argv(str(config_path)))
                prefix = self._wait_for_pcm(process, cancelled)
                bridge = self._bridge_factory()
                bridge.start(target, f"dual_jbl_sound_airplay_{os.getpid():x}")
                source = _ReceiverPcmSource(
                    process,
                    prefix,
                    cancelled,
                    lambda: self._drain_stderr(process),
                    self._poll_interval,
                )
                bridge.write_from(source)
                self._drain_stderr(process)
                if process.poll() not in {0, None}:
                    raise AirPlaySupervisorError("AirPlay receiver exited unsuccessfully.")
        except (OSError, PcmBridgeError) as error:
            raise AirPlaySupervisorError("AirPlay receiver stopped safely.") from error
        finally:
            if bridge is not None:
                try:
                    bridge.stop()
                except PcmBridgeError:
                    pass
            if process is not None:
                self._stop_process(process)

    def _wait_for_pcm(self, process: ReceiverProcess, cancelled: Callable[[], bool]) -> bytes:
        """Wait for initial PCM without starting PipeWire or imposing an idle timeout."""
        descriptor = _ReceiverPcmSource._descriptor(process.stdout)
        while True:
            self._drain_stderr(process)
            if cancelled():
                raise AirPlaySupervisorError("AirPlay receiver was cancelled.")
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
        try:
            while len(self._stderr) < 8192:
                chunk = os.read(descriptor, min(1024, 8192 - len(self._stderr)))
                if not chunk:
                    return
                self._stderr.extend(chunk)
        except (BlockingIOError, OSError):
            return

    def _stop_process(self, process: ReceiverProcess) -> None:
        """Terminate only the owned receiver and force it after a bounded wait."""
        try:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=self._stop_timeout)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=self._stop_timeout)
        except (OSError, subprocess.TimeoutExpired):
            return
