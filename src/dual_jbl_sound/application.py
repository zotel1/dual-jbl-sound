"""Application service for validating and coordinating audio routes."""

from __future__ import annotations

from dual_jbl_sound.domain import (
    AudioOutput,
    RouteHandle,
    RouteMode,
    RouteRequest,
    RouteStatus,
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
    ) -> RouteRequest:
        """Resolve two queries and validate a route before any start call."""
        outputs = self.discover_outputs()
        first, second = select_targets(outputs, first_query, second_query)
        return RouteRequest(destinations=(first, second), mode=mode)

    def start_route(
        self,
        mode: RouteMode,
        first_query: str,
        second_query: str,
        sink_name: str | None = None,
    ) -> RouteHandle:
        """Resolve, validate, and delegate a route start without false success."""
        request = self.prepare_route(mode, first_query, second_query)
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
