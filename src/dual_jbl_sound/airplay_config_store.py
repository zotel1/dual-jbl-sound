"""Private ephemeral configuration storage for one AirPlay supervisor run."""

from __future__ import annotations

import os
import stat
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from dual_jbl_sound.airplay_config import AirPlayReceiverConfig, render_shairport_config
from dual_jbl_sound.airplay_supervisor_types import AirPlaySupervisorError


class PrivateReceiverConfig:
    """Materialize one receiver config in a unique private execution directory."""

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
        """Return the private parent directory without reading its contents."""
        return self._base_dir

    @contextmanager
    def materialize(self, config: AirPlayReceiverConfig) -> Iterator[Path]:
        """Write one unique private config and remove only its created directory."""
        self._ensure_directory()
        payload = render_shairport_config(config).encode("utf-8")
        if len(payload) > self._MAX_BYTES:
            raise AirPlaySupervisorError("Receiver configuration is too large.")
        run_dir = Path(tempfile.mkdtemp(prefix=".receiver-", dir=self._base_dir))
        try:
            os.chmod(run_dir, self._DIR_MODE)
            self._validate_directory(run_dir, self._DIR_MODE, "receiver run directory")
            path = run_dir / "receiver.conf"
            fd = os.open(
                path,
                os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                self._FILE_MODE,
            )
            try:
                os.fchmod(fd, self._FILE_MODE)
                with os.fdopen(fd, "wb") as stream:
                    fd = -1
                    stream.write(payload)
                    stream.flush()
                    os.fsync(stream.fileno())
            finally:
                if fd != -1:
                    os.close(fd)
            self._validate_file(path)
            yield path
        except OSError as error:
            raise AirPlaySupervisorError(
                "Could not create private receiver configuration."
            ) from error
        finally:
            self._cleanup_run_dir(run_dir)

    def _ensure_directory(self) -> None:
        """Create and validate only the private receiver parent chain."""
        self._ensure_parent(self._base_dir.parent)
        if self._base_dir.is_symlink():
            raise AirPlaySupervisorError("Receiver state directory must not be a symlink.")
        if not self._base_dir.exists():
            self._base_dir.mkdir(mode=self._DIR_MODE)
        self._validate_directory(self._base_dir, self._DIR_MODE, "receiver state directory")

    def _ensure_parent(self, path: Path) -> None:
        """Create one private parent while rejecting symlinks and unsafe owners."""
        if path.exists() or path.is_symlink():
            self._validate_directory(path, self._DIR_MODE, "receiver parent")
            return
        self._ensure_parent(path.parent)
        path.mkdir(mode=self._DIR_MODE)
        self._validate_directory(path, self._DIR_MODE, "receiver parent")

    @staticmethod
    def _validate_directory(path: Path, mode: int, label: str) -> None:
        """Require one existing directory owned by this user with exact mode."""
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

    @classmethod
    def _validate_file(cls, path: Path) -> None:
        """Require one owned regular configuration file with private mode."""
        try:
            info = path.lstat()
        except OSError as error:
            raise AirPlaySupervisorError("Receiver configuration path is unsafe.") from error
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_uid != os.getuid()
            or stat.S_IMODE(info.st_mode) != cls._FILE_MODE
        ):
            raise AirPlaySupervisorError("Receiver configuration path is unsafe.")

    @classmethod
    def _cleanup_run_dir(cls, path: Path) -> None:
        """Remove only the owned config and unique directory created for this run."""
        try:
            info = path.lstat()
            if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid():
                raise AirPlaySupervisorError("Receiver run directory cleanup is unsafe.")
            config = path / "receiver.conf"
            if config.exists() or config.is_symlink():
                cls._validate_file(config)
                config.unlink()
            path.rmdir()
        except FileNotFoundError:
            return
        except AirPlaySupervisorError:
            raise
        except OSError as error:
            raise AirPlaySupervisorError("Receiver configuration cleanup failed.") from error

