"""Read-only PipeWire/PulseAudio sink discovery through pactl JSON output."""

from __future__ import annotations

import json
import subprocess
from collections.abc import Callable, Mapping, Sequence
from typing import Any, Protocol

from dual_jbl_sound.domain import AudioOutput, RouteHandle, RouteRequest, RouteStatus
from dual_jbl_sound.ports import AudioAdapterError


class CommandRunner(Protocol):
    """Describe the subprocess runner injected for hermetic adapter tests."""

    def __call__(
        self,
        args: Sequence[str],
        *,
        capture_output: bool,
        check: bool,
        shell: bool,
        text: bool,
        timeout: float,
    ) -> subprocess.CompletedProcess[str]:
        """Run a fixed command and return its completed process result."""


class PipeWireAudioAdapter:
    """Discover sinks through a user-session pactl command without routing."""

    _COMMAND = ("pactl", "-f", "json", "list", "sinks")
    _MAX_TIMEOUT_SECONDS = 30.0
    _METADATA_KEYS = (
        "state",
        "sample_specification",
        "driver",
        "device.api",
        "api.bluez5.profile",
        "api.bluez5.codec",
    )

    def __init__(
        self,
        runner: CommandRunner | Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
        timeout_seconds: float = 5.0,
    ) -> None:
        """Configure an injected runner and a bounded positive timeout."""
        if not 0 < timeout_seconds <= self._MAX_TIMEOUT_SECONDS:
            raise ValueError("timeout_seconds must be greater than 0 and at most 30.")
        self._runner = runner
        self._timeout_seconds = timeout_seconds

    def discover_outputs(self) -> tuple[AudioOutput, ...]:
        """Return sanitized sink outputs or a typed actionable discovery error."""
        result = self._run_discovery()
        if result.returncode != 0:
            raise AudioAdapterError(
                f"Could not discover audio outputs: pactl exited with status {result.returncode}."
            )
        if not isinstance(result.stdout, str):
            raise AudioAdapterError(
                "Could not discover audio outputs: pactl returned non-text data."
            )
        try:
            payload = json.loads(result.stdout)
        except json.JSONDecodeError as error:
            raise AudioAdapterError(
                "Could not discover audio outputs: pactl returned invalid JSON."
            ) from error
        return self._parse_payload(payload)

    def start_route(self, request: RouteRequest) -> RouteHandle:
        """Reject routing because this adapter currently supports discovery only."""
        del request
        raise AudioAdapterError("PipeWire route start is not implemented yet.")

    def get_route_status(self, handle: RouteHandle) -> RouteStatus:
        """Reject status queries because no real route lifecycle exists yet."""
        del handle
        raise AudioAdapterError("PipeWire route status is not implemented yet.")

    def stop_route(self, handle: RouteHandle) -> None:
        """Reject route stopping because no real route lifecycle exists yet."""
        del handle
        raise AudioAdapterError("PipeWire route stop is not implemented yet.")

    def _run_discovery(self) -> subprocess.CompletedProcess[str]:
        """Execute only the fixed read-only pactl discovery command."""
        try:
            return self._runner(
                list(self._COMMAND),
                capture_output=True,
                check=False,
                shell=False,
                text=True,
                timeout=self._timeout_seconds,
            )
        except FileNotFoundError as error:
            raise AudioAdapterError(
                "Could not discover audio outputs: pactl executable was not found."
            ) from error
        except PermissionError as error:
            raise AudioAdapterError(
                "Could not discover audio outputs: permission denied while running pactl."
            ) from error
        except subprocess.TimeoutExpired as error:
            raise AudioAdapterError(
                "Could not discover audio outputs: pactl timed out."
            ) from error
        except UnicodeError as error:
            raise AudioAdapterError(
                "Could not discover audio outputs: pactl output was not valid text."
            ) from error
        except OSError as error:
            raise AudioAdapterError(
                "Could not discover audio outputs: pactl could not be executed."
            ) from error

    def _parse_payload(self, payload: Any) -> tuple[AudioOutput, ...]:
        """Convert a JSON sink list into validated, privacy-limited outputs."""
        if not isinstance(payload, list):
            raise AudioAdapterError("Could not discover audio outputs: JSON root is not a list.")

        outputs: list[AudioOutput] = []
        identities: set[str] = set()
        for position, raw_sink in enumerate(payload, start=1):
            if not isinstance(raw_sink, Mapping):
                raise AudioAdapterError(
                    "Could not discover audio outputs: sink entry is not an object."
                )
            output = self._parse_sink(raw_sink, position)
            if output.identity in identities:
                raise AudioAdapterError(
                    "Could not discover audio outputs: duplicate sink identity."
                )
            identities.add(output.identity)
            outputs.append(output)
        return tuple(outputs)

    def _parse_sink(self, raw_sink: Mapping[str, Any], position: int) -> AudioOutput:
        """Map one pactl sink object while excluding private properties."""
        identity = raw_sink.get("name")
        if not isinstance(identity, str) or not identity.strip():
            raise AudioAdapterError(
                "Could not discover audio outputs: sink identity is missing or invalid."
            )

        properties = raw_sink.get("properties", {})
        if not isinstance(properties, Mapping):
            raise AudioAdapterError(
                "Could not discover audio outputs: sink properties are not an object."
            )

        metadata: dict[str, str] = {}
        for key in self._METADATA_KEYS:
            source = properties if "." in key else raw_sink
            value = source.get(key)
            if isinstance(value, str) and value:
                metadata[key] = value

        description = raw_sink.get("description")
        display_name = self._display_name(description, position)
        return AudioOutput(identity=identity, name=display_name, metadata=metadata)

    @staticmethod
    def _display_name(description: Any, position: int) -> str:
        """Return a readable description without exposing raw fallback identity."""
        if isinstance(description, str):
            candidate = description.strip()
            if candidate and candidate != "(null)":
                return candidate
        return f"Audio output {position}"
