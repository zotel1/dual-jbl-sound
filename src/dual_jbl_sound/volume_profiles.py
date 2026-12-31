"""Private named profiles for explicit L/R playback volume application."""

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

from dual_jbl_sound.domain import VolumePercent


class VolumeProfileError(RuntimeError):
    """Indicate invalid, inaccessible, or unsafe volume profile state."""


@dataclass(frozen=True)
class VolumeProfile:
    """Represent one named pair of L/R percentages without device identities."""

    name: str
    output_a: VolumePercent
    output_b: VolumePercent
    schema_version: int = 1

    def __post_init__(self) -> None:
        """Validate the bounded profile schema before serialization."""
        if (
            not _valid_name(self.name)
            or type(self.schema_version) is not int
            or self.schema_version != 1
        ):
            raise VolumeProfileError("Volume profile name or schema is invalid.")
        if not isinstance(self.output_a, VolumePercent) or not isinstance(
            self.output_b, VolumePercent
        ):
            raise VolumeProfileError("Volume profile values are invalid.")

    def to_dict(self) -> dict[str, Any]:
        """Serialize only the schema, name, and two output percentages."""
        return {
            "schema_version": self.schema_version,
            "name": self.name,
            "a": self.output_a.value,
            "b": self.output_b.value,
        }

    @classmethod
    def from_dict(cls, data: Any) -> VolumeProfile:
        """Parse one exact untrusted profile object."""
        if not isinstance(data, dict) or set(data) != {"schema_version", "name", "a", "b"}:
            raise VolumeProfileError("Volume profile schema is invalid.")
        try:
            return cls(
                name=data["name"],
                output_a=VolumePercent(data["a"]),
                output_b=VolumePercent(data["b"]),
                schema_version=data["schema_version"],
            )
        except (TypeError, ValueError, VolumeProfileError) as error:
            raise VolumeProfileError("Volume profile values are invalid.") from error


class VolumeProfileStore:
    """Atomically store private named profiles under the user's config directory."""

    _MAX_BYTES = 4096
    _DIR_MODE = 0o700
    _FILE_MODE = 0o600

    def __init__(self, base_dir: Path | None = None) -> None:
        """Use an injected profile directory or XDG config subdirectory."""
        self._base_dir = base_dir or self._default_base_dir()

    @property
    def base_dir(self) -> Path:
        """Return the profile directory used by this store."""
        return self._base_dir

    def save(self, profile: VolumeProfile, replace: bool = False) -> None:
        """Atomically create a profile, refusing overwrite unless explicitly requested."""
        self._ensure_directory()
        path = self._path(profile.name)
        with self._locked():
            exists = self._existing_regular(path)
            if exists and not replace:
                raise VolumeProfileError("Volume profile already exists; use --replace.")
            if path.is_symlink() or (path.exists() and not exists):
                raise VolumeProfileError("Volume profile path is not a safe regular file.")
            payload = json.dumps(profile.to_dict(), sort_keys=True, separators=(",", ":"))
            if len(payload.encode("utf-8")) > self._MAX_BYTES:
                raise VolumeProfileError("Volume profile is too large.")
            temporary: Path | None = None
            try:
                fd, raw_path = tempfile.mkstemp(prefix=".profile-", dir=self._base_dir)
                temporary = Path(raw_path)
                os.fchmod(fd, self._FILE_MODE)
                with os.fdopen(fd, "w", encoding="utf-8") as stream:
                    stream.write(payload)
                    stream.flush()
                    os.fsync(stream.fileno())
                os.replace(temporary, path)
                temporary = None
            except OSError as error:
                raise VolumeProfileError("Could not atomically save volume profile.") from error
            finally:
                if temporary is not None:
                    temporary.unlink(missing_ok=True)

    def load(self, name: str) -> VolumeProfile:
        """Load and validate one named profile without following links or special files."""
        path = self._path(name)
        self._validate_parent_chain()
        try:
            self._base_dir.lstat()
        except FileNotFoundError as error:
            raise VolumeProfileError("Volume profile does not exist.") from error
        self._validate_directory()
        with self._locked():
            try:
                info = path.lstat()
            except FileNotFoundError as error:
                raise VolumeProfileError("Volume profile does not exist.") from error
            if not stat.S_ISREG(info.st_mode):
                raise VolumeProfileError("Volume profile is not a safe regular file.")
            try:
                fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
                info = os.fstat(fd)
                self._validate_stat(info)
                if info.st_size > self._MAX_BYTES:
                    raise VolumeProfileError("Volume profile is too large.")
                raw = os.read(fd, self._MAX_BYTES + 1)
                if len(raw) > self._MAX_BYTES:
                    raise VolumeProfileError("Volume profile is too large.")
                data = json.loads(raw.decode("utf-8"), object_pairs_hook=_reject_duplicate_keys)
            except VolumeProfileError:
                raise
            except (OSError, UnicodeError, json.JSONDecodeError) as error:
                raise VolumeProfileError("Volume profile is unreadable or corrupt.") from error
            finally:
                if "fd" in locals():
                    os.close(fd)
            profile = VolumeProfile.from_dict(data)
            if profile.name != name:
                raise VolumeProfileError("Volume profile filename and name do not match.")
            return profile

    def _default_base_dir(self) -> Path:
        """Resolve an absolute XDG config directory without touching legacy config.json."""
        configured = os.environ.get("XDG_CONFIG_HOME")
        if configured:
            path = Path(configured)
            if not path.is_absolute():
                raise VolumeProfileError("XDG_CONFIG_HOME must be absolute.")
            return path / "dual-jbl-sound" / "volume-profiles"
        return Path.home() / ".config" / "dual-jbl-sound" / "volume-profiles"

    def _ensure_directory(self) -> None:
        """Create or validate only the private profile directory."""
        try:
            self._validate_parent_chain()
            if self._base_dir.exists() or self._base_dir.is_symlink():
                self._validate_directory()
            else:
                self._base_dir.mkdir(mode=self._DIR_MODE, parents=True)
                self._validate_directory()
        except OSError as error:
            raise VolumeProfileError(
                "Could not prepare private volume profile directory."
            ) from error

    def _validate_parent_chain(self) -> None:
        """Reject symlinked or special existing parents before directory creation."""
        current = self._base_dir
        while not current.exists() and not current.is_symlink():
            current = current.parent
        while True:
            info = current.lstat()
            if not stat.S_ISDIR(info.st_mode):
                raise VolumeProfileError("Volume profile parent is not a directory.")
            if current == Path(current.anchor):
                break
            current = current.parent

    def _path(self, name: str) -> Path:
        """Build a profile path after rejecting traversal and unsafe names."""
        if not _valid_name(name):
            raise VolumeProfileError("Volume profile name must match [A-Za-z0-9_-]{1,48}.")
        return self._base_dir / f"{name}.json"

    @contextmanager
    def _locked(self) -> Iterator[None]:
        """Hold a stable non-blocking lock for one profile file operation."""
        path = self._base_dir / ".lock"
        fd: int | None = None
        try:
            try:
                info = path.lstat()
            except FileNotFoundError:
                info = None
            if info is None:
                fd = os.open(
                    path,
                    os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                    self._FILE_MODE,
                )
                os.fchmod(fd, self._FILE_MODE)
            else:
                self._validate_stat(info)
                fd = os.open(path, os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK)
                self._validate_stat(os.fstat(fd))
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as error:
                raise VolumeProfileError(
                    "Another volume profile operation is in progress."
                ) from error
            yield
        except VolumeProfileError:
            raise
        except OSError as error:
            raise VolumeProfileError("Could not open volume profile lock.") from error
        finally:
            if fd is not None:
                try:
                    fcntl.flock(fd, fcntl.LOCK_UN)
                finally:
                    os.close(fd)

    def _existing_regular(self, path: Path) -> bool:
        """Validate an existing profile target and report whether it exists."""
        try:
            info = path.lstat()
        except FileNotFoundError:
            return False
        if not stat.S_ISREG(info.st_mode):
            raise VolumeProfileError("Volume profile path is not a safe regular file.")
        self._validate_stat(info)
        return True

    @staticmethod
    def _validate_stat(info: os.stat_result) -> None:
        """Validate ownership and exact private file permissions."""
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1:
            raise VolumeProfileError("Volume profile path is not a user-owned regular file.")
        if stat.S_IMODE(info.st_mode) != VolumeProfileStore._FILE_MODE:
            raise VolumeProfileError("Volume profile file must have mode 0600.")

    def _validate_directory(self) -> None:
        """Reject symlinks, special files, foreign ownership, and permissive modes."""
        info = self._base_dir.lstat()
        if (
            not stat.S_ISDIR(info.st_mode)
            or info.st_uid != os.getuid()
            or stat.S_IMODE(info.st_mode) != self._DIR_MODE
        ):
            raise VolumeProfileError("Volume profile directory must be user-owned and mode 0700.")


def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """Reject duplicate JSON object keys instead of silently choosing one."""
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise VolumeProfileError("Volume profile schema contains duplicate keys.")
        result[key] = value
    return result


def validate_profile_name(name: str) -> None:
    """Validate a profile name before any filesystem or audio operation."""
    if not _valid_name(name):
        raise VolumeProfileError("Volume profile name must match [A-Za-z0-9_-]{1,48}.")


def _valid_name(value: Any) -> bool:
    """Check the bounded profile filename namespace."""
    return isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,48}", value) is not None
