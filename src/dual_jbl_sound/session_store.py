"""Private, user-session route state with bounded local locking."""

from __future__ import annotations

import fcntl
import json
import os
import stat
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any


class SessionStoreError(RuntimeError):
    """Indicate invalid, inaccessible, or unsafe route session state."""


class SessionLockBusy(SessionStoreError):
    """Indicate that another route lifecycle operation owns the session lock."""


@dataclass(frozen=True)
class RouteSessionRecord:
    """Represent the minimal private state needed to recover one route."""

    phase: str
    sink_name: str
    handle: str
    destinations: tuple[str, str]
    module_id: int | None = None
    schema_version: int = 1

    def __post_init__(self) -> None:
        """Validate state fields before they can be written or restored."""
        object.__setattr__(self, "destinations", tuple(self.destinations))
        if type(self.schema_version) is not int or self.schema_version != 1:
            raise SessionStoreError("Route session schema or phase is invalid.")
        if not isinstance(self.phase, str) or self.phase not in {"pending", "active"}:
            raise SessionStoreError("Route session schema or phase is invalid.")
        if not _safe_name(self.sink_name, "dual_jbl_sound_"):
            raise SessionStoreError("Route session sink name is invalid.")
        if not _safe_text(self.handle) or len(self.handle) > 256:
            raise SessionStoreError("Route session handle is invalid.")
        if len(self.destinations) != 2 or any(not _safe_text(item) for item in self.destinations):
            raise SessionStoreError("Route session destinations are invalid.")
        if self.module_id is not None and (
            type(self.module_id) is not int or not 0 <= self.module_id <= 2**31 - 1
        ):
            raise SessionStoreError("Route session module ID is invalid.")

    def to_dict(self) -> dict[str, Any]:
        """Serialize the validated record without adding diagnostic data."""
        return {
            "schema_version": self.schema_version,
            "phase": self.phase,
            "sink_name": self.sink_name,
            "handle": self.handle,
            "destinations": list(self.destinations),
            "module_id": self.module_id,
        }

    @classmethod
    def from_dict(cls, data: Any) -> RouteSessionRecord:
        """Parse and validate one untrusted JSON object."""
        if not isinstance(data, dict):
            raise SessionStoreError("Route session must be a JSON object.")
        destinations = data.get("destinations")
        if not isinstance(destinations, list):
            raise SessionStoreError("Route session destinations must be a list.")
        return cls(
            schema_version=data.get("schema_version"),
            phase=data.get("phase"),
            sink_name=data.get("sink_name"),
            handle=data.get("handle"),
            destinations=tuple(destinations),
            module_id=data.get("module_id"),
        )


class SessionStore:
    """Read and atomically update one private per-user route record."""

    _MAX_BYTES = 16 * 1024
    _FILE_MODE = 0o600
    _DIR_MODE = 0o700

    def __init__(self, base_dir: Path | None = None) -> None:
        """Use an injected directory or the user runtime directory only."""
        if base_dir is None:
            runtime_dir = os.environ.get("XDG_RUNTIME_DIR")
            if not runtime_dir:
                raise SessionStoreError("XDG_RUNTIME_DIR is required for route session state.")
            base_dir = Path(runtime_dir) / "dual-jbl-sound"
        self._base_dir = base_dir

    @property
    def base_dir(self) -> Path:
        """Return the configured private state directory."""
        return self._base_dir

    @property
    def record_path(self) -> Path:
        """Return the route record path without reading it."""
        return self._base_dir / "route.json"

    def load(self) -> RouteSessionRecord | None:
        """Load one validated record, returning none when it does not exist."""
        self._ensure_directory()
        path = self.record_path
        if not path.exists():
            return None
        self._validate_regular(path, self._FILE_MODE)
        if path.stat().st_size > self._MAX_BYTES:
            raise SessionStoreError("Route session record is too large.")
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as error:
            raise SessionStoreError("Route session record is unreadable or corrupt.") from error
        return RouteSessionRecord.from_dict(data)

    def save(self, record: RouteSessionRecord) -> None:
        """Atomically replace the private record with validated JSON."""
        self._ensure_directory()
        path = self.record_path
        if path.exists() or path.is_symlink():
            self._validate_regular(path, self._FILE_MODE)
        payload = json.dumps(record.to_dict(), sort_keys=True, separators=(",", ":"))
        if len(payload.encode("utf-8")) > self._MAX_BYTES:
            raise SessionStoreError("Route session record is too large.")
        temporary: Path | None = None
        try:
            fd, raw_path = tempfile.mkstemp(prefix=".route-", dir=self._base_dir)
            temporary = Path(raw_path)
            os.fchmod(fd, self._FILE_MODE)
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, path)
            temporary = None
        except OSError as error:
            raise SessionStoreError("Could not atomically save route session state.") from error
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

    def clear(self) -> None:
        """Remove the record only when it is a safe regular file."""
        self._ensure_directory()
        path = self.record_path
        if path.exists() or path.is_symlink():
            self._validate_regular(path, self._FILE_MODE)
            try:
                path.unlink()
            except OSError as error:
                raise SessionStoreError("Could not clear route session state.") from error

    @contextmanager
    def locked(self) -> Iterator[None]:
        """Hold a non-blocking user-session lock for one lifecycle operation."""
        self._ensure_directory()
        lock_path = self._base_dir / ".lock"
        if lock_path.exists() or lock_path.is_symlink():
            self._validate_regular(lock_path, self._FILE_MODE)
        try:
            fd = os.open(lock_path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, self._FILE_MODE)
            os.fchmod(fd, self._FILE_MODE)
        except OSError as error:
            raise SessionStoreError("Could not open route session lock.") from error
        acquired = False
        try:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as error:
                raise SessionLockBusy(
                    "Another route lifecycle operation is in progress."
                ) from error
            acquired = True
            yield
        finally:
            try:
                fcntl.flock(fd, fcntl.LOCK_UN)
            finally:
                os.close(fd)
                if acquired:
                    lock_path.unlink(missing_ok=True)

    def _ensure_directory(self) -> None:
        """Create or validate the user-only state directory."""
        try:
            if self._base_dir.exists() or self._base_dir.is_symlink():
                self._validate_directory()
            else:
                self._base_dir.mkdir(parents=True, mode=self._DIR_MODE)
                self._validate_directory()
        except OSError as error:
            raise SessionStoreError("Could not prepare private route session directory.") from error

    def _validate_directory(self) -> None:
        """Reject symlinks, foreign ownership, and permissive directory modes."""
        info = self._base_dir.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid():
            raise SessionStoreError("Route session directory is not user-owned and private.")
        if stat.S_IMODE(info.st_mode) != self._DIR_MODE:
            raise SessionStoreError("Route session directory must have mode 0700.")

    @staticmethod
    def _validate_regular(path: Path, expected_mode: int) -> None:
        """Reject symlinks, non-files, foreign ownership, and unsafe modes."""
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid():
            raise SessionStoreError("Route session path is not a user-owned regular file.")
        if stat.S_IMODE(info.st_mode) != expected_mode:
            raise SessionStoreError("Route session file must have mode 0600.")


def _safe_text(value: Any) -> bool:
    """Check a bounded non-empty string without exposing its contents."""
    return isinstance(value, str) and 0 < len(value) <= 512 and "\x00" not in value


def _safe_name(value: Any, prefix: str) -> bool:
    """Check a generated name against the adapter-owned namespace."""
    return (
        _safe_text(value)
        and value.startswith(prefix)
        and all(character.isalnum() or character in "._-" for character in value)
    )
