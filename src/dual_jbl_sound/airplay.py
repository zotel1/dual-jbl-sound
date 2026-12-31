"""Read-only AirPlay receiver capability probing."""

from __future__ import annotations

import re
import shutil
import subprocess
from dataclasses import dataclass
from typing import Protocol


class AirPlayCommandRunner(Protocol):
    """Run one fixed, read-only AirPlay executable command."""

    def __call__(
        self,
        args: list[str],
        *,
        capture_output: bool,
        check: bool,
        shell: bool,
        text: bool,
        timeout: float,
    ) -> subprocess.CompletedProcess[str]:
        """Return the completed command without invoking a shell."""


@dataclass(frozen=True)
class AirPlayCapability:
    """Describe conservatively observed Shairport Sync capabilities."""

    available: bool
    executable: str | None = None
    version: str | None = None
    pulse_backend: bool = False
    stdout_backend: bool = False
    avahi_backend: bool = False
    reason: str | None = None


class AirPlayCapabilityProbe:
    """Check an installed receiver executable without starting a receiver."""

    _MAX_TIMEOUT_SECONDS = 10.0
    _VERSION_PATTERN = re.compile(r"\b\d+\.\d+(?:\.\d+)?(?:[-+][A-Za-z0-9.-]+)?\b")

    def __init__(
        self,
        runner: AirPlayCommandRunner = subprocess.run,
        executable_locator=shutil.which,
        timeout_seconds: float = 5.0,
    ) -> None:
        """Configure an injected runner and bounded read-only probe timeout."""
        if not 0 < timeout_seconds <= self._MAX_TIMEOUT_SECONDS:
            raise ValueError("timeout_seconds must be greater than 0 and at most 10.")
        self._runner = runner
        self._executable_locator = executable_locator
        self._timeout_seconds = timeout_seconds

    def probe(self, executable: str = "shairport-sync") -> AirPlayCapability:
        """Return availability and conservative backend hints for one executable."""
        path = self._executable_locator(executable)
        if not path:
            return AirPlayCapability(False, reason="receiver executable is not installed")
        version = self._run(path, "--version")
        if version is None:
            return AirPlayCapability(False, executable=path, reason="version probe failed")
        help_text = self._run(path, "--help")
        if help_text is None:
            return AirPlayCapability(
                False, executable=path, version=version, reason="help probe failed"
            )
        return AirPlayCapability(
            True,
            executable=path,
            version=version,
            pulse_backend=self._has_backend_token(help_text, "pa"),
            stdout_backend=self._has_backend_token(help_text, "stdout"),
            avahi_backend=self._has_backend_token(help_text, "avahi"),
        )

    def _run(self, executable: str, argument: str) -> str | None:
        """Run one fixed probe argument and return text only on clean success."""
        try:
            result = self._runner(
                [executable, argument],
                capture_output=True,
                check=False,
                shell=False,
                text=True,
                timeout=self._timeout_seconds,
            )
        except (
            FileNotFoundError,
            PermissionError,
            OSError,
            subprocess.TimeoutExpired,
            UnicodeError,
        ):
            return None
        if result.returncode != 0 or not isinstance(result.stdout, str):
            return None
        if argument == "--version":
            match = self._VERSION_PATTERN.search(result.stdout)
            return match.group(0) if match else None
        return result.stdout

    @staticmethod
    def _has_backend_token(text: str, token: str) -> bool:
        """Recognize a standalone backend token without exposing help output."""
        pattern = rf"(?<![A-Za-z0-9_-]){re.escape(token)}(?![A-Za-z0-9_-])"
        return re.search(pattern, text) is not None
