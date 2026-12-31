"""Cross-process restoration of owned PipeWire route state."""

from __future__ import annotations

import re

from dual_jbl_sound.domain import DelayMilliseconds, RouteHandle, RouteStatus
from dual_jbl_sound.ports import AudioAdapterError, RouteRuntimeResource, RouteRuntimeState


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
        rows = self._module_rows()
        modules = self._matching_module_rows(rows, state.sink_name, state.destinations)
        named_modules = self._module_rows_with_sink_name(rows, state.sink_name)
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
        if not modules and not named_modules and not has_sink:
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
        if not isinstance(state.mode, str) or state.mode not in {"mono", "lr"}:
            raise AudioAdapterError("Could not restore route: stored mode is invalid.")
        if not isinstance(state.resources, tuple) or any(
            not isinstance(resource, RouteRuntimeResource) for resource in state.resources
        ):
            raise AudioAdapterError("Could not restore route: stored resources are invalid.")
        if (
            not isinstance(state.delays, tuple)
            or len(state.delays) != 2
            or any(not isinstance(delay, DelayMilliseconds) for delay in state.delays)
            or state.mode == "mono" and any(delay.value for delay in state.delays)
        ):
            raise AudioAdapterError("Could not restore route: stored delays are invalid.")
        if state.mode == "lr" and state.module_id is not None:
            raise AudioAdapterError("Could not restore route: L/R module ID is invalid.")
        if state.mode == "mono" and state.resources:
            raise AudioAdapterError("Could not restore route: mono state contains L/R resources.")
        expected_handle = (
            r"pending_[0-9a-f]{16}"
            if state.module_id is None and not state.resources
            else r"dual_jbl_sound_route_[0-9a-f]{16}"
        )
        if not isinstance(state.handle, str) or not re.fullmatch(expected_handle, state.handle):
            raise AudioAdapterError("Could not restore route: stored handle is invalid.")
        if (
            not isinstance(state.sink_name, str)
            or len(state.sink_name) > 128
            or re.fullmatch(r"dual_jbl_sound_[A-Za-z0-9._-]+", state.sink_name) is None
        ):
            raise AudioAdapterError("Could not restore route: stored sink name is invalid.")
        if (
            not isinstance(state.destinations, tuple)
            or len(state.destinations) != 2
            or any(
                not isinstance(destination, str)
                or re.fullmatch(r"[A-Za-z0-9._-]+", destination) is None
                or destination.startswith(self._ROUTE_PREFIX)
                for destination in state.destinations
            )
            or len(set(state.destinations)) != 2
        ):
            raise AudioAdapterError("Could not restore route: stored destinations are invalid.")
        if state.module_id is not None and (
            type(state.module_id) is not int or not 0 <= state.module_id <= 2**32 - 1
        ):
            raise AudioAdapterError("Could not restore route: stored module ID is invalid.")
        for resource in state.resources:
            if (
                resource.module_id is not None
                and (type(resource.module_id) is not int
                     or not 0 <= resource.module_id <= 2**32 - 1)
                or not isinstance(resource.module_name, str)
                or re.fullmatch(r"module-[A-Za-z0-9_-]+", resource.module_name) is None
                or not isinstance(resource.arguments, str)
                or not resource.arguments
            ):
                raise AudioAdapterError("Could not restore route: stored resource is invalid.")
            if state.mode == "mono" and resource.module_id is None:
                raise AudioAdapterError("Could not restore route: stored mono resource is invalid.")
        if state.mode == "lr" and state.resources:
            if len(state.resources) != 3 or any(
                resource.module_id is None for resource in state.resources
            ):
                raise AudioAdapterError("Could not restore route: L/R resource plan is incomplete.")
            if len({resource.module_id for resource in state.resources}) != 3:
                raise AudioAdapterError("Could not restore route: L/R module IDs collide.")
