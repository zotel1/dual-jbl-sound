"""PipeWire/PulseAudio discovery and owned temporary mono routes."""

from __future__ import annotations

import json
import subprocess
import time
from collections.abc import Callable, Mapping, Sequence
from typing import Any, Protocol

from dual_jbl_sound.domain import AudioOutput
from dual_jbl_sound.pipewire_lr import PipeWireLRRouteMixin
from dual_jbl_sound.pipewire_routes import PipeWireRouteLifecycleMixin
from dual_jbl_sound.pipewire_session import PipeWireSessionMixin
from dual_jbl_sound.pipewire_volume import PipeWireVolumeMixin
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


class PipeWireAudioAdapter(
    PipeWireVolumeMixin,
    PipeWireLRRouteMixin,
    PipeWireRouteLifecycleMixin,
    PipeWireSessionMixin,
):
    """Discover sinks and own temporary mono combine-sink routes."""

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
        sleeper: Callable[[float], None] = time.sleep,
        name_factory: Callable[[], str] | None = None,
        poll_attempts: int = 3,
        poll_interval_seconds: float = 0.05,
    ) -> None:
        """Configure command execution, route naming, and bounded polling."""
        if not 0 < timeout_seconds <= self._MAX_TIMEOUT_SECONDS:
            raise ValueError("timeout_seconds must be greater than 0 and at most 30.")
        self._runner = runner
        self._timeout_seconds = timeout_seconds
        self._initialize_route_lifecycle(
            sleeper,
            name_factory,
            poll_attempts,
            poll_interval_seconds,
        )
        self._initialize_lr_routes()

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

    def _run_discovery(self) -> subprocess.CompletedProcess[str]:
        """Execute the fixed read-only pactl discovery command."""
        return self._run_command(list(self._COMMAND), "Could not discover audio outputs")

    def _run_command(self, args: list[str], operation: str) -> subprocess.CompletedProcess[str]:
        """Run a fixed argument list with safe typed process failures."""
        try:
            result = self._runner(
                args,
                capture_output=True,
                check=False,
                shell=False,
                text=True,
                timeout=self._timeout_seconds,
            )
        except FileNotFoundError as error:
            raise AudioAdapterError(f"{operation}: pactl executable was not found.") from error
        except PermissionError as error:
            raise AudioAdapterError(
                f"{operation}: permission denied while running pactl."
            ) from error
        except subprocess.TimeoutExpired as error:
            raise AudioAdapterError(f"{operation}: pactl timed out.") from error
        except UnicodeError as error:
            raise AudioAdapterError(f"{operation}: pactl output was not valid text.") from error
        except OSError as error:
            raise AudioAdapterError(f"{operation}: pactl could not be executed.") from error
        if result.returncode != 0:
            raise AudioAdapterError(f"{operation}: pactl exited with status {result.returncode}.")
        if not isinstance(result.stdout, str):
            raise AudioAdapterError(f"{operation}: pactl returned non-text data.")
        return result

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
        return AudioOutput(
            identity=identity,
            name=self._display_name(raw_sink.get("description"), position),
            metadata=metadata,
        )

    @staticmethod
    def _display_name(description: Any, position: int) -> str:
        """Return a readable description without exposing raw fallback identity."""
        if isinstance(description, str):
            candidate = description.strip()
            if candidate and candidate != "(null)":
                return candidate
        return f"Audio output {position}"
