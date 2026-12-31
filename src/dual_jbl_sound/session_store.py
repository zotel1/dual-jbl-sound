"""Private, user-session route state with bounded local locking."""

from __future__ import annotations

import fcntl
import json
import os
import re
import stat
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from dual_jbl_sound.domain import DelayMilliseconds, RouteMode, normalize_route_delays


class SessionStoreError(RuntimeError):
    """Indicate invalid, inaccessible, or unsafe route session state."""


class SessionLockBusy(SessionStoreError):
    """Indicate that another route lifecycle operation owns the session lock."""


@dataclass(frozen=True)
class SessionResource:
    """Persist one exact module identity and argument string for recovery."""

    module_id: int
    module_name: str
    arguments: str

    def __post_init__(self) -> None:
        """Validate resource data without interpreting external command output."""
        if type(self.module_id) is not int or not 0 <= self.module_id <= 2**32 - 1:
            raise SessionStoreError("Route session resource module ID is invalid.")
        if (
            not isinstance(self.module_name, str)
            or not re.fullmatch(r"module-[a-z0-9-]+", self.module_name)
            or not isinstance(self.arguments, str)
            or not self.arguments
            or len(self.arguments) > 2048
            or any(character in self.arguments for character in "\r\n\x00")
        ):
            raise SessionStoreError("Route session resource is invalid.")

    def to_dict(self) -> dict[str, Any]:
        """Serialize one validated module resource."""
        return {
            "module_id": self.module_id,
            "module_name": self.module_name,
            "arguments": self.arguments,
        }

    @classmethod
    def from_dict(cls, data: Any) -> SessionResource:
        """Parse one untrusted resource object."""
        if not isinstance(data, dict):
            raise SessionStoreError("Route session resource must be an object.")
        return cls(data.get("module_id"), data.get("module_name"), data.get("arguments"))

@dataclass(frozen=True)
class RouteSessionRecord:
    """Represent the minimal private state needed to recover one route."""

    phase: str
    sink_name: str
    handle: str
    destinations: tuple[str, str]
    module_id: int | None = None
    schema_version: int = 1
    mode: str = "mono"
    resources: tuple[SessionResource, ...] = ()
    delays: tuple[DelayMilliseconds, DelayMilliseconds] = (DelayMilliseconds(0),) * 2

    def __post_init__(self) -> None:
        """Validate state fields before they can be written or restored."""
        object.__setattr__(self, "destinations", tuple(self.destinations))
        if type(self.schema_version) is not int or self.schema_version != 1:
            raise SessionStoreError("Route session schema or phase is invalid.")
        if not isinstance(self.phase, str) or self.phase not in {"pending", "active"}:
            raise SessionStoreError("Route session schema or phase is invalid.")
        if not isinstance(self.mode, str) or self.mode not in {"mono", "lr"}:
            raise SessionStoreError("Route session mode is invalid.")
        try:
            delays = normalize_route_delays(self.delays, RouteMode(self.mode))
        except (TypeError, ValueError) as error:
            raise SessionStoreError("Route session delays are invalid.") from error
        object.__setattr__(self, "delays", delays)
        object.__setattr__(self, "resources", tuple(self.resources))
        if any(not isinstance(resource, SessionResource) for resource in self.resources):
            raise SessionStoreError("Route session resources are invalid.")
        if not _safe_generated_name(self.sink_name):
            raise SessionStoreError("Route session sink name is invalid.")
        expected_handle = (
            r"pending_[0-9a-f]{16}"
            if self.phase == "pending"
            else r"dual_jbl_sound_route_[0-9a-f]{16}"
        )
        if not isinstance(self.handle, str) or not re.fullmatch(expected_handle, self.handle):
            raise SessionStoreError("Route session handle is invalid.")
        if (
            len(self.destinations) != 2
            or any(not _safe_destination(item) for item in self.destinations)
            or len(set(self.destinations)) != 2
        ):
            raise SessionStoreError("Route session destinations are invalid.")
        if self.phase == "pending" and self.module_id is not None:
            raise SessionStoreError("Pending route session cannot contain a module ID.")
        if self.phase == "pending" and self.resources:
            raise SessionStoreError("Pending route session cannot contain resources.")
        if self.mode == "mono" and self.resources:
            raise SessionStoreError("Mono route session cannot contain L/R resources.")
        if self.mode == "lr" and self.module_id is not None:
            raise SessionStoreError("L/R route session cannot contain a mono module ID.")
        if self.module_id is not None and (
            type(self.module_id) is not int or not 0 <= self.module_id <= 2**32 - 1
        ):
            raise SessionStoreError("Route session module ID is invalid.")
        if self.phase == "active" and self.module_id is None:
            if self.mode == "mono" or not self.resources:
                raise SessionStoreError("Active route session requires owned resources.")
        if self.phase == "active" and self.mode == "lr":
            if len(self.resources) != 3 or any(r.module_id is None for r in self.resources):
                raise SessionStoreError("Active L/R route session requires three module resources.")
            if len({resource.module_id for resource in self.resources}) != 3:
                raise SessionStoreError("Active L/R route session module IDs must be distinct.")

    def to_dict(self) -> dict[str, Any]:
        """Serialize the validated record without adding diagnostic data."""
        return {
            "schema_version": self.schema_version,
            "phase": self.phase,
            "sink_name": self.sink_name,
            "handle": self.handle,
            "destinations": list(self.destinations),
            "module_id": self.module_id,
            "mode": self.mode,
            "delays": [delay.value for delay in self.delays],
            "resources": [resource.to_dict() for resource in self.resources],
        }
    @classmethod
    def from_dict(cls, data: Any) -> RouteSessionRecord:
        """Parse and validate one untrusted JSON object."""
        if not isinstance(data, dict):
            raise SessionStoreError("Route session must be a JSON object.")
        destinations = data.get("destinations")
        if not isinstance(destinations, list):
            raise SessionStoreError("Route session destinations must be a list.")
        raw_resources = data.get("resources", [])
        if not isinstance(raw_resources, list):
            raise SessionStoreError("Route session resources must be a list.")
        raw_delays = data.get("delays", [0, 0])
        return cls(
            schema_version=data.get("schema_version"),
            phase=data.get("phase"),
            sink_name=data.get("sink_name"),
            handle=data.get("handle"),
            destinations=tuple(destinations),
            module_id=data.get("module_id"),
            mode=data.get("mode", "mono"),
            resources=tuple(SessionResource.from_dict(item) for item in raw_resources),
            delays=tuple(raw_delays),
        )
class SessionStore:
    """Read and atomically update one private per-user route record."""

    _MAX_BYTES = 16 * 1024
    _FILE_MODE = 0o600
    _DIR_MODE = 0o700

    def __init__(self, base_dir: Path | None = None) -> None:
        """Use an injected directory or the user runtime directory only."""
        self._runtime_root: Path | None = None
        if base_dir is None:
            runtime_dir = os.environ.get("XDG_RUNTIME_DIR")
            if not runtime_dir:
                raise SessionStoreError("XDG_RUNTIME_DIR is required for route session state.")
            self._runtime_root = Path(runtime_dir)
            self._validate_runtime_root()
            base_dir = self._runtime_root / "dual-jbl-sound"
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
        try:
            info = path.lstat()
        except FileNotFoundError:
            return None
        except OSError as error:
            raise SessionStoreError("Route session record is not a safe regular file.") from error
        if not stat.S_ISREG(info.st_mode):
            raise SessionStoreError("Route session record is not a safe regular file.")
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except FileNotFoundError:
            return None
        except OSError as error:
            raise SessionStoreError("Route session record is not a safe regular file.") from error
        try:
            info = os.fstat(fd)
            self._validate_stat(info, self._FILE_MODE)
            if info.st_size > self._MAX_BYTES:
                raise SessionStoreError("Route session record is too large.")
            raw = os.read(fd, self._MAX_BYTES + 1)
            if len(raw) > self._MAX_BYTES:
                raise SessionStoreError("Route session record is too large.")
            data = json.loads(raw.decode("utf-8"))
        except SessionStoreError:
            raise
        except (OSError, UnicodeError, json.JSONDecodeError) as error:
            raise SessionStoreError("Route session record is unreadable or corrupt.") from error
        finally:
            os.close(fd)
        return RouteSessionRecord.from_dict(data)

    def save(self, record: RouteSessionRecord) -> None:
        """Atomically replace the private record with validated JSON."""
        self._ensure_directory()
        path = self.record_path
        self._validate_optional_regular(path, self._FILE_MODE)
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
        fd: int | None = None
        try:
            try:
                lock_info = lock_path.lstat()
            except FileExistsError:
                lock_info = None
            except FileNotFoundError:
                lock_info = None
            if lock_info is not None:
                self._validate_stat(lock_info, self._FILE_MODE)
                fd = os.open(lock_path, os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK)
            else:
                try:
                    fd = os.open(
                        lock_path,
                        os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_NONBLOCK,
                        self._FILE_MODE,
                    )
                    os.fchmod(fd, self._FILE_MODE)
                except FileExistsError:
                    fd = os.open(lock_path, os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK)
            self._validate_stat(os.fstat(fd), self._FILE_MODE)
        except SessionStoreError:
            if fd is not None:
                os.close(fd)
            raise
        except OSError as error:
            if fd is not None:
                os.close(fd)
            raise SessionStoreError("Could not open route session lock.") from error
        try:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as error:
                raise SessionLockBusy(
                    "Another route lifecycle operation is in progress."
                ) from error
            yield
        finally:
            try:
                fcntl.flock(fd, fcntl.LOCK_UN)
            finally:
                os.close(fd)

    def _ensure_directory(self) -> None:
        """Create or validate the user-only state directory."""
        try:
            if self._runtime_root is not None:
                self._validate_runtime_root()
            if self._base_dir.exists() or self._base_dir.is_symlink():
                self._validate_directory()
            else:
                self._base_dir.mkdir(mode=self._DIR_MODE)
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

    def _validate_runtime_root(self) -> None:
        """Require XDG_RUNTIME_DIR to be an existing private absolute directory."""
        assert self._runtime_root is not None
        if not self._runtime_root.is_absolute():
            raise SessionStoreError("XDG_RUNTIME_DIR must be an absolute path.")
        try:
            info = self._runtime_root.lstat()
        except OSError as error:
            raise SessionStoreError("XDG_RUNTIME_DIR is not accessible.") from error
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid():
            raise SessionStoreError("XDG_RUNTIME_DIR must be a user-owned directory.")
        if stat.S_IMODE(info.st_mode) != self._DIR_MODE:
            raise SessionStoreError("XDG_RUNTIME_DIR must have mode 0700.")

    @staticmethod
    def _validate_regular(path: Path, expected_mode: int) -> None:
        """Reject symlinks, non-files, foreign ownership, and unsafe modes."""
        try:
            info = path.lstat()
        except OSError as error:
            raise SessionStoreError(
                "Route session path is not a user-owned regular file."
            ) from error
        SessionStore._validate_stat(info, expected_mode)

    @staticmethod
    def _validate_stat(info: os.stat_result, expected_mode: int) -> None:
        """Validate an already-open filesystem object without following links."""
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid():
            raise SessionStoreError("Route session path is not a user-owned regular file.")
        if stat.S_IMODE(info.st_mode) != expected_mode:
            raise SessionStoreError("Route session file must have mode 0600.")

    @staticmethod
    def _validate_optional_regular(path: Path, expected_mode: int) -> None:
        """Validate an existing target while rejecting dangling symlinks."""
        try:
            info = path.lstat()
        except FileNotFoundError:
            return
        except OSError as error:
            raise SessionStoreError("Route session path is not safe to replace.") from error
        if not stat.S_ISREG(info.st_mode):
            raise SessionStoreError("Route session path is not a user-owned regular file.")
        SessionStore._validate_stat(info, expected_mode)


def _safe_generated_name(value: Any) -> bool:
    """Validate the bounded adapter-owned sink namespace."""
    return (
        isinstance(value, str)
        and len(value) <= 128
        and re.fullmatch(r"dual_jbl_sound_[A-Za-z0-9._-]+", value) is not None
    )


def _safe_destination(value: Any) -> bool:
    """Validate one non-virtual runtime identity for private state."""
    return (
        isinstance(value, str)
        and re.fullmatch(r"[A-Za-z0-9._-]+", value) is not None
        and not value.startswith("dual_jbl_sound_")
    )
