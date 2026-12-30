"""PipeWire L/R split route built from documented Pulse modules."""

from __future__ import annotations

import re
import secrets
from dataclasses import dataclass

from dual_jbl_sound.domain import RouteHandle, RouteMode, RouteRequest, RouteStatus
from dual_jbl_sound.ports import AudioAdapterError, RouteRuntimeResource, RouteRuntimeState


@dataclass
class _OwnedLRRoute:
    """Track all modules and names owned by one L/R route."""

    handle: RouteHandle
    sink_name: str
    destinations: tuple[str, str]
    resources: tuple[RouteRuntimeResource, ...]
    stopped: bool = False


class PipeWireLRRouteMixin:
    """Create two channel-isolated mono remaps and fixed-target loopbacks."""

    _LR_PREFIX = "dual_jbl_sound_lr_"

    def _initialize_lr_routes(self) -> None:
        """Initialize instance-local L/R ownership."""
        self._owned_lr_routes: dict[str, _OwnedLRRoute] = {}

    def start_route(self, request: RouteRequest, sink_name: str | None = None) -> RouteHandle:
        """Dispatch L/R to its split route and preserve mono behavior in super."""
        if request.mode is not RouteMode.LR:
            return super().start_route(request, sink_name)
        return self._start_lr_route(request, sink_name)

    def get_route_status(self, handle: RouteHandle) -> RouteStatus:
        """Observe an L/R route or delegate the existing mono route."""
        route = self._owned_lr_routes.get(handle.value)
        if route is None:
            return super().get_route_status(handle)
        if route.stopped:
            return RouteStatus.STOPPED
        status = self._inspect_lr(route.sink_name, route.destinations, route.resources)
        return status

    def stop_route(self, handle: RouteHandle) -> None:
        """Stop only exact L/R resources or delegate mono ownership."""
        route = self._owned_lr_routes.get(handle.value)
        if route is None:
            return super().stop_route(handle)
        if route.stopped:
            return
        self._stop_lr(route.sink_name, route.destinations, route.resources)
        route.stopped = True

    def export_route_state(self, handle: RouteHandle) -> RouteRuntimeState:
        """Export all L/R module identities for cross-process recovery."""
        route = self._owned_lr_routes.get(handle.value)
        if route is None:
            return super().export_route_state(handle)
        return RouteRuntimeState(
            handle=route.handle.value,
            sink_name=route.sink_name,
            destinations=route.destinations,
            module_id=None,
            mode="lr",
            resources=route.resources,
        )

    def inspect_route_state(self, state: RouteRuntimeState) -> RouteStatus:
        """Observe stored L/R ownership without adopting it."""
        if state.mode != "lr":
            return super().inspect_route_state(state)
        self._validate_runtime_state(state)
        resources = self._canonical_resources(state.sink_name, state.destinations, state.resources)
        return self._inspect_lr(state.sink_name, state.destinations, resources)

    def restore_route_state(self, state: RouteRuntimeState) -> RouteHandle:
        """Adopt exact L/R modules, including a partial route missing its sink."""
        if state.mode != "lr":
            return super().restore_route_state(state)
        self._validate_runtime_state(state)
        resources = self._canonical_resources(state.sink_name, state.destinations, state.resources)
        rows = self._all_module_rows()
        exact = self._exact_lr_rows(rows, resources)
        token_rows = [row for row in rows if state.sink_name in row[2]]
        partial_pending = not state.resources and state.handle.startswith("pending_")
        if len(exact) != len(resources) and not partial_pending:
            raise AudioAdapterError("Could not restore route: exact L/R modules were not found.")
        if partial_pending:
            if not exact or any(
                not any(
                    row[1] == resource.module_name and row[2] == resource.arguments
                    for resource in resources
                )
                for row in token_rows
            ):
                raise AudioAdapterError("Could not restore route: L/R ownership is ambiguous.")
        handle = RouteHandle(state.handle)
        owned = tuple(
            RouteRuntimeResource(module_id=row[0], module_name=row[1], arguments=row[2])
            for row in exact
        )
        self._owned_lr_routes[handle.value] = _OwnedLRRoute(
            handle=handle,
            sink_name=state.sink_name,
            destinations=state.destinations,
            resources=owned,
        )
        return handle

    def _start_lr_route(self, request: RouteRequest, requested_name: str | None) -> RouteHandle:
        """Load, verify, and own the documented split module graph."""
        self._validate_destination_contract(request.destinations)
        outputs = self.discover_outputs()
        current = {output.identity: output for output in outputs}
        for destination in request.destinations:
            if destination.identity not in current:
                raise AudioAdapterError("Could not start L/R route: destination is unavailable.")
            self._validate_destination(current[destination.identity])
        sink_name = self._new_lr_sink_name(requested_name)
        destinations = (request.destinations[0].identity, request.destinations[1].identity)
        default_before = self._get_default_sink()
        specs = self._lr_specs(sink_name, destinations)
        loaded: list[RouteRuntimeResource] = []
        try:
            for module_name, arguments in specs:
                result = self._run_command(
                    ["pactl", "load-module", module_name, *arguments.split()],
                    "Could not load L/R route module",
                )
                loaded.append(
                    RouteRuntimeResource(
                        module_id=self._parse_module_id(result.stdout),
                        module_name=module_name,
                        arguments=arguments,
                    )
                )
            self._wait_for_lr_materialized(sink_name, destinations, tuple(loaded), default_before)
        except Exception as error:
            cleanup_error = self._reconcile_lr(sink_name, destinations, tuple(loaded))
            if cleanup_error is not None:
                raise cleanup_error from error
            if isinstance(error, AudioAdapterError):
                raise
            raise AudioAdapterError("Could not start L/R route safely.") from error
        handle = RouteHandle(f"dual_jbl_sound_route_{secrets.token_hex(8)}")
        self._owned_lr_routes[handle.value] = _OwnedLRRoute(
            handle=handle,
            sink_name=sink_name,
            destinations=destinations,
            resources=tuple(loaded),
        )
        return handle

    def _new_lr_sink_name(self, requested_name: str | None) -> str:
        """Create one safe unique L/R source sink name."""
        suffix = requested_name or f"{self._LR_PREFIX}{secrets.token_hex(8)}"
        if not suffix.startswith(self._LR_PREFIX):
            suffix = f"{self._LR_PREFIX}{suffix}"
        if not re.fullmatch(r"dual_jbl_sound_lr_[A-Za-z0-9._-]+", suffix):
            raise AudioAdapterError("Could not start L/R route: generated name is unsafe.")
        if suffix in {output.identity for output in self.discover_outputs()}:
            raise AudioAdapterError("Could not start L/R route: generated name is occupied.")
        return suffix

    @staticmethod
    def _lr_specs(sink_name: str, destinations: tuple[str, str]) -> tuple[tuple[str, str], ...]:
        """Build exact null, remap-source, and fixed-target loopback arguments."""
        token = sink_name.removeprefix("dual_jbl_sound_")
        left = f"dual_jbl_sound_{token}_left"
        right = f"dual_jbl_sound_{token}_right"
        common = (
            "channels=1 channel_map=mono source_dont_move=true "
            "sink_dont_move=true remix=yes"
        )
        return (
            (
                "module-null-sink",
                f"sink_name={sink_name} channels=2 channel_map=front-left,front-right",
            ),
            (
                "module-remap-source",
                f"source_name={left} master={sink_name}.monitor "
                "master_channel_map=front-left channels=1 channel_map=mono remix=no",
            ),
            (
                "module-remap-source",
                f"source_name={right} master={sink_name}.monitor "
                "master_channel_map=front-right channels=1 channel_map=mono remix=no",
            ),
            ("module-loopback", f"source={left} sink={destinations[0]} {common}"),
            ("module-loopback", f"source={right} sink={destinations[1]} {common}"),
        )

    def _wait_for_lr_materialized(
        self,
        sink_name: str,
        destinations: tuple[str, str],
        resources: tuple[RouteRuntimeResource, ...],
        default_before: str,
    ) -> None:
        """Poll until every exact module and sink is observable."""
        for attempt in range(self._poll_attempts):
            if self._inspect_lr(sink_name, destinations, resources) is RouteStatus.ACTIVE:
                if self._get_default_sink() == default_before:
                    return
                raise AudioAdapterError(
                    "Could not start L/R route: default sink changed unexpectedly."
                )
            if attempt + 1 < self._poll_attempts:
                self._sleeper(self._poll_interval_seconds)
        raise AudioAdapterError("Could not start L/R route: route did not materialize.")

    def _inspect_lr(
        self,
        sink_name: str,
        destinations: tuple[str, str],
        resources: tuple[RouteRuntimeResource, ...],
    ) -> RouteStatus:
        """Observe exact resources, generated sink, and both destinations."""
        resources = self._canonical_resources(sink_name, destinations, resources)
        rows = self._all_module_rows()
        exact = self._exact_lr_rows(rows, resources)
        token_rows = [row for row in rows if sink_name in row[2]]
        output_ids = {output.identity for output in self.discover_outputs()}
        has_sink = sink_name in output_ids
        has_destinations = set(destinations).issubset(output_ids)
        if len(exact) == len(resources) and has_sink and has_destinations:
            return RouteStatus.ACTIVE
        if not exact and not token_rows and not has_sink:
            return RouteStatus.STOPPED
        return RouteStatus.FAILED

    def _stop_lr(
        self,
        sink_name: str,
        destinations: tuple[str, str],
        resources: tuple[RouteRuntimeResource, ...],
    ) -> None:
        """Unload reverse-order exact modules and verify every owned resource is gone."""
        rows = self._all_module_rows()
        exact = self._exact_lr_rows(rows, resources)
        token_rows = [row for row in rows if sink_name in row[2]]
        canonical = self._canonical_resources(sink_name, destinations, resources)
        if token_rows:
            for row in token_rows:
                if not any(
                    row[1] == resource.module_name and row[2] == resource.arguments
                    for resource in canonical
                ):
                    raise AudioAdapterError("Could not stop L/R route: ownership is ambiguous.")
        if not exact and not token_rows and not self._sink_exists(sink_name):
            return
        if not exact and not token_rows:
            raise AudioAdapterError(
                "Could not stop L/R route: owned sink remains without its modules."
            )
        for row in reversed(exact):
            self._run_command(["pactl", "unload-module", str(row[0])], "Could not unload L/R route")
        self._wait_for_lr_cleanup(sink_name, destinations, resources)

    def _reconcile_lr(
        self,
        sink_name: str,
        destinations: tuple[str, str],
        resources: tuple[RouteRuntimeResource, ...],
    ) -> AudioAdapterError | None:
        """Rollback only modules whose complete generated arguments match exactly."""
        try:
            self._stop_lr(sink_name, destinations, resources)
        except AudioAdapterError as error:
            return error
        return None

    def _wait_for_lr_cleanup(
        self,
        sink_name: str,
        destinations: tuple[str, str],
        resources: tuple[RouteRuntimeResource, ...],
    ) -> None:
        """Bound cleanup observation without touching unrelated resources."""
        del destinations
        for attempt in range(self._poll_attempts):
            rows = self._all_module_rows()
            if not self._exact_lr_rows(rows, resources) and not any(
                sink_name in row[2] for row in rows
            ) and not self._sink_exists(sink_name):
                return
            if attempt + 1 < self._poll_attempts:
                self._sleeper(self._poll_interval_seconds)
        raise AudioAdapterError(f"Could not confirm cleanup for generated sink {sink_name}.")

    @staticmethod
    def _exact_lr_rows(
        rows: list[tuple[int, str, str]],
        resources: tuple[RouteRuntimeResource, ...],
    ) -> list[tuple[int, str, str]]:
        """Match each resource by module name, exact arguments, and recorded ID."""
        exact: list[tuple[int, str, str]] = []
        for resource in resources:
            matches = [
                row
                for row in rows
                if (resource.module_id is None or row[0] == resource.module_id)
                and row[1] == resource.module_name
                and row[2] == resource.arguments
            ]
            if len(matches) == 1:
                exact.append(matches[0])
        return exact

    def _canonical_resources(
        self,
        sink_name: str,
        destinations: tuple[str, str],
        resources: tuple[RouteRuntimeResource, ...],
    ) -> tuple[RouteRuntimeResource, ...]:
        """Accept only the canonical five-module plan for this generated route."""
        specs = self._lr_specs(sink_name, destinations)
        canonical_pairs = set(specs)
        supplied_pairs = [(resource.module_name, resource.arguments) for resource in resources]
        if len(supplied_pairs) != len(set(supplied_pairs)) or any(
            pair not in canonical_pairs for pair in supplied_pairs
        ):
            raise AudioAdapterError("Could not restore L/R route: resource plan is invalid.")
        return resources or self._derived_resources(sink_name, destinations)

    def _derived_resources(
        self,
        sink_name: str,
        destinations: tuple[str, str],
    ) -> tuple[RouteRuntimeResource, ...]:
        """Derive pending L/R shapes while leaving module IDs unknown."""
        return tuple(
            RouteRuntimeResource(None, module_name, arguments)
            for module_name, arguments in self._lr_specs(sink_name, destinations)
        )
