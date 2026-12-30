"""Cross-process restoration of owned PipeWire route state."""

from __future__ import annotations

from dual_jbl_sound.domain import RouteHandle, RouteStatus
from dual_jbl_sound.ports import AudioAdapterError, RouteRuntimeState


class PipeWireSessionMixin:
    """Restore and export exact route ownership without adopting foreign routes."""

    def export_route_state(self, handle: RouteHandle) -> RouteRuntimeState:
        """Export the in-memory ownership record for private session storage."""
        route = self._owned_route(handle)
        return RouteRuntimeState(
            handle=route.handle.value,
            sink_name=route.sink_name,
            destinations=route.destination_ids,
            module_id=route.module_id,
        )

    def inspect_route_state(self, state: RouteRuntimeState) -> RouteStatus:
        """Observe a stored route without adopting or mutating it."""
        self._validate_runtime_state(state)
        modules = self._matching_module_rows(
            self._module_rows(), state.sink_name, state.destinations
        )
        outputs = self.discover_outputs()
        output_ids = {output.identity for output in outputs}
        has_sink = state.sink_name in output_ids
        has_destinations = set(state.destinations).issubset(output_ids)
        if (
            len(modules) == 1
            and (state.module_id is None or modules[0][0] == state.module_id)
            and has_sink
            and has_destinations
        ):
            return RouteStatus.ACTIVE
        if not modules and not has_sink:
            return RouteStatus.STOPPED
        return RouteStatus.FAILED

    def restore_route_state(self, state: RouteRuntimeState) -> RouteHandle:
        """Adopt only a currently active route whose exact ownership is proven."""
        self._validate_runtime_state(state)
        modules = self._matching_module_rows(
            self._module_rows(), state.sink_name, state.destinations
        )
        if len(modules) != 1:
            raise AudioAdapterError("Could not restore route: exact owned module was not found.")
        module_id = modules[0][0]
        if state.module_id is not None and module_id != state.module_id:
            raise AudioAdapterError("Could not restore route: module ownership changed.")
        if not self._sink_exists(state.sink_name):
            raise AudioAdapterError("Could not restore route: owned virtual sink is absent.")
        from dual_jbl_sound.pipewire_routes import _OwnedRoute

        handle = RouteHandle(state.handle)
        self._owned_routes[handle.value] = _OwnedRoute(
            handle=handle,
            sink_name=state.sink_name,
            module_id=module_id,
            destination_ids=state.destinations,
        )
        return handle

    def _validate_runtime_state(self, state: RouteRuntimeState) -> None:
        """Reject malformed or unsafe stored state before any lifecycle command."""
        if not state.handle or len(state.handle) > 256:
            raise AudioAdapterError("Could not restore route: stored handle is invalid.")
        if not self._IDENTITY_PATTERN.fullmatch(state.sink_name):
            raise AudioAdapterError("Could not restore route: stored sink name is invalid.")
        if not state.sink_name.startswith(self._ROUTE_PREFIX):
            raise AudioAdapterError("Could not restore route: stored sink is not owned.")
        if len(state.destinations) != 2 or len(set(state.destinations)) != 2:
            raise AudioAdapterError("Could not restore route: stored destinations are invalid.")
        if state.module_id is not None and (
            type(state.module_id) is not int or state.module_id < 0
        ):
            raise AudioAdapterError("Could not restore route: stored module ID is invalid.")
