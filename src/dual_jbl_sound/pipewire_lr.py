"""PipeWire L/R split route built from fixed-target Pulse modules."""

from __future__ import annotations

import json
import re
import secrets
from dataclasses import dataclass
from typing import Any

from dual_jbl_sound.domain import RouteHandle, RouteMode, RouteRequest, RouteStatus
from dual_jbl_sound.ports import AudioAdapterError, RouteRuntimeResource, RouteRuntimeState


@dataclass
class _OwnedLRRoute:
    """Track the owned L/R plan or a recoverable partial plan."""

    handle: RouteHandle
    sink_name: str
    destinations: tuple[str, str]
    resources: tuple[RouteRuntimeResource, ...]
    stopped: bool = False


class PipeWireLRRouteMixin:
    """Create one null sink and two fixed-target, channel-mapped loopbacks."""

    _LR_PREFIX = "dual_jbl_sound_lr_"
    _LR_MODULE_COUNT = 3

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
        return self._inspect_lr(route.sink_name, route.destinations, route.resources)

    def stop_route(self, handle: RouteHandle) -> None:
        """Stop only preflighted exact L/R resources or delegate mono ownership."""
        route = self._owned_lr_routes.get(handle.value)
        if route is None:
            return super().stop_route(handle)
        if route.stopped:
            return
        self._stop_lr(route.sink_name, route.destinations, route.resources)
        route.stopped = True

    def export_route_state(self, handle: RouteHandle) -> RouteRuntimeState:
        """Export all currently owned L/R module identities for recovery."""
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
        """Observe stored L/R ownership without adopting or mutating it."""
        if state.mode != "lr":
            return super().inspect_route_state(state)
        self._validate_runtime_state(state)
        self._canonical_resources(state.sink_name, state.destinations, state.resources)
        return self._inspect_lr(state.sink_name, state.destinations, state.resources)

    def restore_route_state(self, state: RouteRuntimeState) -> RouteHandle:
        """Adopt exact remaining L/R resources for safe cleanup recovery."""
        if state.mode != "lr":
            return super().restore_route_state(state)
        self._validate_runtime_state(state)
        canonical = self._canonical_resources(
            state.sink_name, state.destinations, state.resources
        )
        exact = self._resolve_rows(self._all_module_rows(), canonical)
        if not exact:
            raise AudioAdapterError("Could not restore route: no exact L/R module remains.")
        handle = RouteHandle(state.handle)
        owned = tuple(RouteRuntimeResource(row[0], row[1], row[2]) for row in exact)
        self._owned_lr_routes[handle.value] = _OwnedLRRoute(
            handle, state.sink_name, state.destinations, owned
        )
        return handle

    def _start_lr_route(self, request: RouteRequest, requested_name: str | None) -> RouteHandle:
        """Load, verify, and own the three-module L/R graph."""
        self._validate_destination_contract(request.destinations)
        current = {output.identity: output for output in self.discover_outputs()}
        for destination in request.destinations:
            if destination.identity not in current:
                raise AudioAdapterError("Could not start L/R route: destination is unavailable.")
            self._validate_destination(current[destination.identity])
        sink_name = self._new_lr_sink_name(requested_name)
        destinations = (request.destinations[0].identity, request.destinations[1].identity)
        default_before = self._get_default_sink()
        loaded: list[RouteRuntimeResource] = []
        try:
            for module_name, argv in self._lr_specs(sink_name, destinations):
                result = self._run_command(
                    ["pactl", "load-module", module_name, *argv],
                    "Could not load L/R route module",
                )
                loaded.append(
                    RouteRuntimeResource(
                        self._parse_module_id(result.stdout), module_name, " ".join(argv)
                    )
                )
            self._wait_for_lr_materialized(
                sink_name, destinations, tuple(loaded), default_before
            )
        except Exception as error:
            cleanup_error = self._reconcile_lr(sink_name, destinations, tuple(loaded))
            if cleanup_error is not None:
                raise cleanup_error from error
            if isinstance(error, AudioAdapterError):
                raise
            raise AudioAdapterError("Could not start L/R route safely.") from error
        handle = RouteHandle(f"dual_jbl_sound_route_{secrets.token_hex(8)}")
        self._owned_lr_routes[handle.value] = _OwnedLRRoute(
            handle, sink_name, destinations, tuple(loaded)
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
    def _lr_specs(
        sink_name: str, destinations: tuple[str, str]
    ) -> tuple[tuple[str, tuple[str, ...]], ...]:
        """Build the null sink and two fixed-target loopback argv tuples."""
        def loopback(position: str, destination: str) -> tuple[str, ...]:
            """Build one loopback's single-valued property arguments."""
            return (
                f"source={sink_name}.monitor", f"sink={destination}", "channels=1",
                "channel_map=mono", "source_dont_move=true", "sink_dont_move=true",
                "remix=yes",
                f'source_output_properties="audio.position=[{position}] '
                'stream.dont-remix=true node.dont-fallback=true"',
                'sink_input_properties="audio.position=[MONO] node.dont-fallback=true"',
            )
        return (
            (
                "module-null-sink",
                (f"sink_name={sink_name}", "channels=2", "channel_map=front-left,front-right"),
            ),
            ("module-loopback", loopback("FL", destinations[0])),
            ("module-loopback", loopback("FR", destinations[1])),
        )

    def _wait_for_lr_materialized(
        self,
        sink_name: str,
        destinations: tuple[str, str],
        resources: tuple[RouteRuntimeResource, ...],
        default_before: str,
    ) -> None:
        """Poll until all modules, targets, streams, and default state are correct."""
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
        resources: tuple[RouteRuntimeResource, ...] = (),
    ) -> RouteStatus:
        """Observe the complete graph and both loopback stream endpoints."""
        canonical = self._canonical_resources(sink_name, destinations, resources)
        module_rows = self._all_module_rows()
        exact = self._resolve_rows(module_rows, canonical)
        token_rows = [row for row in module_rows if sink_name in row[2]]
        output_ids = {output.identity for output in self.discover_outputs()}
        streams_ok = self._loopback_streams_match(exact, destinations)
        if (
            len(exact) == self._LR_MODULE_COUNT
            and len(token_rows) == self._LR_MODULE_COUNT
            and sink_name in output_ids
            and set(destinations).issubset(output_ids)
            and streams_ok
        ):
            return RouteStatus.ACTIVE
        if (
            not exact
            and not token_rows
            and sink_name not in output_ids
            and not self._streams_owned_by_name(sink_name)
            and not self._streams_owned_by_resources(resources)
        ):
            return RouteStatus.STOPPED
        return RouteStatus.FAILED

    def _stop_lr(
        self,
        sink_name: str,
        destinations: tuple[str, str],
        resources: tuple[RouteRuntimeResource, ...] = (),
    ) -> None:
        """Preflight and unload only exact remaining graph modules in reverse order."""
        canonical = self._canonical_resources(sink_name, destinations, resources)
        rows = self._all_module_rows()
        exact = self._resolve_rows(rows, canonical)
        token_rows = [row for row in rows if sink_name in row[2]]
        if token_rows and len(exact) != len(token_rows):
            raise AudioAdapterError("Could not stop L/R route: ownership is ambiguous.")
        if not exact and not token_rows and not self._sink_exists(sink_name):
            return
        if not exact:
            raise AudioAdapterError("Could not stop L/R route: owned resources are missing.")
        for row in reversed(exact):
            checked = self._resolve_rows(
                self._all_module_rows(),
                (RouteRuntimeResource(row[0], row[1], row[2]),),
            )
            if len(checked) != 1:
                raise AudioAdapterError("Could not stop L/R route: module changed during teardown.")
            self._run_command(["pactl", "unload-module", str(row[0])], "Could not unload L/R route")
        self._wait_for_lr_cleanup(sink_name)

    def _reconcile_lr(
        self,
        sink_name: str,
        destinations: tuple[str, str],
        known: tuple[RouteRuntimeResource, ...],
    ) -> AudioAdapterError | None:
        """Reconcile by canonical arguments even when load output was unusable."""
        canonical = self._canonical_resources(sink_name, destinations, ())
        known_ids = {
            (resource.module_name, resource.arguments): resource.module_id
            for resource in known
        }
        plan = tuple(
            RouteRuntimeResource(
                known_ids.get((resource.module_name, resource.arguments)),
                resource.module_name,
                resource.arguments,
            )
            for resource in canonical
        )
        try:
            self._stop_lr(sink_name, destinations, plan)
        except AudioAdapterError as error:
            return error
        return None

    def _wait_for_lr_cleanup(self, sink_name: str) -> None:
        """Bound cleanup observation, including loopback stream disappearance."""
        for attempt in range(self._poll_attempts):
            modules_gone = not any(sink_name in row[2] for row in self._all_module_rows())
            streams_gone = not self._streams_owned_by_name(sink_name)
            if modules_gone and not self._sink_exists(sink_name) and streams_gone:
                return
            if attempt + 1 < self._poll_attempts:
                self._sleeper(self._poll_interval_seconds)
        raise AudioAdapterError(f"Could not confirm cleanup for generated sink {sink_name}.")

    @staticmethod
    def _resolve_rows(
        rows: list[tuple[int, str, str]], resources: tuple[RouteRuntimeResource, ...]
    ) -> list[tuple[int, str, str]]:
        """Resolve each canonical role once and reject duplicate or changed IDs."""
        resolved: list[tuple[int, str, str]] = []
        for resource in resources:
            matches = [
                row
                for row in rows
                if row[1] == resource.module_name
                and row[2] == resource.arguments
                and (resource.module_id is None or row[0] == resource.module_id)
            ]
            if len(matches) > 1:
                raise AudioAdapterError(
                    "Could not inspect L/R route: module ownership is ambiguous."
                )
            if matches:
                if matches[0][0] in {row[0] for row in resolved}:
                    raise AudioAdapterError("Could not inspect L/R route: module IDs collide.")
                resolved.append(matches[0])
        return resolved

    def _loopback_streams_match(
        self, rows: list[tuple[int, str, str]], destinations: tuple[str, str]
    ) -> bool:
        """Require each loopback's source-output and sink-input targets to match."""
        if len(rows) != self._LR_MODULE_COUNT:
            return False
        loopbacks = [row for row in rows if row[1] == "module-loopback"]
        if len(loopbacks) != 2:
            return False
        for row, destination in zip(loopbacks, destinations, strict=False):
            args = dict(token.split("=", 1) for token in row[2].split() if "=" in token)
            if args.get("sink") != destination:
                return False
            if not self._stream_endpoint_matches("sink-inputs", row[0], destination):
                return False
            if not self._stream_endpoint_matches("source-outputs", row[0], args.get("source", "")):
                return False
        return True

    def _stream_endpoint_matches(self, kind: str, module_id: int, target: str) -> bool:
        """Check one endpoint's owner module and resolved target identity."""
        matches = [
            row
            for row in self._json_list(["pactl", "-f", "json", "list", kind])
            if self._owner_module(row) == module_id and self._stream_target(row, kind) == target
        ]
        return len(matches) == 1 and self._stream_properties_safe(matches[0])

    @staticmethod
    def _stream_properties_safe(row: dict[str, Any]) -> bool:
        """Reject an observed stream that disables no-fallback safeguards."""
        properties = row.get("properties")
        if not isinstance(properties, dict):
            return True
        for key in ("node.dont-reconnect", "node.dont-fallback"):
            if key in properties and str(properties[key]).lower() not in {"true", "1"}:
                return False
        return str(properties.get("channel_map", "mono")) == "mono"

    def _streams_owned_by_resources(
        self, resources: tuple[RouteRuntimeResource, ...]
    ) -> bool:
        """Detect endpoint streams owned by any known module ID."""
        module_ids = {
            resource.module_id for resource in resources if resource.module_id is not None
        }
        if not module_ids:
            return False
        return any(
            self._owner_module(row) in module_ids
            for kind in ("sink-inputs", "source-outputs")
            for row in self._json_list(["pactl", "-f", "json", "list", kind])
        )

    def _streams_owned_by_name(self, sink_name: str) -> bool:
        """Detect endpoint records that still mention the generated monitor."""
        return any(
            sink_name in json.dumps(row, sort_keys=True)
            for kind in ("sink-inputs", "source-outputs")
            for row in self._json_list(["pactl", "-f", "json", "list", kind])
        )

    def _json_list(self, command: list[str]) -> list[dict[str, Any]]:
        """Read a bounded Pulse JSON list and reject malformed observations."""
        result = self._run_command(command, "Could not inspect L/R streams")
        try:
            payload = json.loads(result.stdout)
        except json.JSONDecodeError as error:
            raise AudioAdapterError("Could not inspect L/R streams: invalid JSON.") from error
        if not isinstance(payload, list) or any(not isinstance(row, dict) for row in payload):
            raise AudioAdapterError("Could not inspect L/R streams: invalid JSON shape.")
        return payload

    @staticmethod
    def _owner_module(row: dict[str, Any]) -> int | None:
        """Read an owner module ID from the pulse property map."""
        properties = row.get("properties")
        if isinstance(properties, dict):
            value = properties.get("pulse.module.id")
            if type(value) is int and value >= 0:
                return value
            if isinstance(value, str) and value.isdigit():
                return int(value)
        value = row.get("owner_module", row.get("module"))
        return value if type(value) is int and value >= 0 else None

    def _stream_target(self, row: dict[str, Any], kind: str) -> str | None:
        """Read a resolved source/sink name from supported Pulse JSON shapes."""
        key = "sink" if kind == "sink-inputs" else "source"
        value = row.get(key)
        resolved = value if isinstance(value, str) else None
        if type(value) is int:
            list_name = "sinks" if key == "sink" else "sources"
            for endpoint in self._json_list(["pactl", "-f", "json", "list", list_name]):
                if endpoint.get("index") == value and isinstance(endpoint.get("name"), str):
                    resolved = endpoint["name"]
                    break
        if resolved is not None:
            return resolved
        properties = row.get("properties")
        if isinstance(properties, dict):
            for candidate in ("node.target", "target.object", key):
                value = properties.get(candidate)
                if isinstance(value, str):
                    return value
        return None

    def _canonical_resources(
        self,
        sink_name: str,
        destinations: tuple[str, str],
        resources: tuple[RouteRuntimeResource, ...],
    ) -> tuple[RouteRuntimeResource, ...]:
        """Derive and validate the only accepted three-role plan."""
        canonical = tuple(
            RouteRuntimeResource(None, module_name, " ".join(argv))
            for module_name, argv in self._lr_specs(sink_name, destinations)
        )
        supplied = [(item.module_name, item.arguments) for item in resources]
        expected = [(item.module_name, item.arguments) for item in canonical]
        unknown = any(pair not in expected for pair in supplied)
        positions = [expected.index(pair) for pair in supplied] if not unknown else []
        if supplied and (
            unknown
            or len(set(supplied)) != len(supplied)
            or positions != sorted(positions)
        ):
            raise AudioAdapterError("Could not inspect L/R route: resource plan is invalid.")
        return resources or canonical
