"""Application service for validating and coordinating audio routes."""

from __future__ import annotations

from dual_jbl_sound.domain import (
    AudioOutput,
    DelayMilliseconds,
    RouteHandle,
    RouteMode,
    RouteOutputRole,
    RouteRequest,
    RouteStatus,
    VolumePercent,
    normalize_route_delays,
)
from dual_jbl_sound.ports import AudioAdapter
from dual_jbl_sound.targets import select_targets


class RouteLifecycleError(RuntimeError):
    """Indicate that an adapter could not complete a route lifecycle action."""


class OutputDiscoveryError(RouteLifecycleError):
    """Indicate that the adapter could not discover current audio outputs."""


class AudioEngineService:
    """Coordinate route selection and lifecycle operations through an adapter."""

    def __init__(self, adapter: AudioAdapter) -> None:
        """Store the injected adapter without touching the operating system."""
        self._adapter = adapter

    def discover_outputs(self) -> tuple[AudioOutput, ...]:
        """Return the adapter's current output snapshot or a typed failure."""
        try:
            return tuple(self._adapter.discover_outputs())
        except Exception as error:
            raise OutputDiscoveryError(f"Could not discover audio outputs: {error}") from error

    def prepare_route(
        self,
        mode: RouteMode,
        first_query: str,
        second_query: str,
        delays: tuple[DelayMilliseconds, DelayMilliseconds] = (
            DelayMilliseconds(0),
            DelayMilliseconds(0),
        ),
    ) -> RouteRequest:
        """Resolve two queries and validate a route before any start call."""
        try:
            mode = RouteMode(mode)
            normalized_delays = normalize_route_delays(delays, mode)
        except (TypeError, ValueError) as error:
            raise RouteLifecycleError(
                "Route delays must be two integers from 0 to 1000 ms; mono requires zero."
            ) from error
        outputs = self.discover_outputs()
        first, second = select_targets(outputs, first_query, second_query)
        return RouteRequest(
            destinations=(first, second), mode=mode, delays=normalized_delays
        )

    def start_route(
        self,
        mode: RouteMode,
        first_query: str,
        second_query: str,
        sink_name: str | None = None,
        delays: tuple[DelayMilliseconds, DelayMilliseconds] = (
            DelayMilliseconds(0),
            DelayMilliseconds(0),
        ),
    ) -> RouteHandle:
        """Resolve, validate, and delegate a route start without false success."""
        request = self.prepare_route(mode, first_query, second_query, delays)
        return self.start_prepared_route(request, sink_name)

    def start_prepared_route(
        self,
        request: RouteRequest,
        sink_name: str | None = None,
    ) -> RouteHandle:
        """Delegate one already-resolved request without resolving targets twice."""
        try:
            if sink_name is None:
                return self._adapter.start_route(request)
            return self._adapter.start_route(request, sink_name)
        except Exception as error:
            raise RouteLifecycleError(f"Could not start route: {error}") from error

    def route_status(self, handle: RouteHandle) -> RouteStatus:
        """Return active, stopped, or failed state reported by the adapter."""
        try:
            return self._adapter.get_route_status(handle)
        except Exception as error:
            raise RouteLifecycleError(f"Could not query route status: {error}") from error

    def stop_route(self, handle: RouteHandle) -> RouteStatus:
        """Stop a route and report stopped only after the adapter returns."""
        try:
            self._adapter.stop_route(handle)
        except Exception as error:
            raise RouteLifecycleError(f"Could not stop route: {error}") from error
        return RouteStatus.STOPPED

    def get_route_output_volume(
        self, handle: RouteHandle, role: RouteOutputRole
    ) -> VolumePercent:
        """Read one adapter-owned L/R playback-stream volume."""
        try:
            return self._adapter.get_route_output_volume(handle, role)
        except Exception as error:
            raise RouteLifecycleError(f"Could not read route volume: {error}") from error

    def set_route_output_volume(
        self, handle: RouteHandle, role: RouteOutputRole, volume: VolumePercent
    ) -> VolumePercent:
        """Set one adapter-owned L/R playback-stream volume and verify it."""
        try:
            return self._adapter.set_route_output_volume(handle, role, volume)
        except Exception as error:
            raise RouteLifecycleError(f"Could not set route volume: {error}") from error
