"""Owned temporary mono route lifecycle for the PipeWire adapter."""

from __future__ import annotations

import re
import secrets
from collections.abc import Callable, Mapping
from dataclasses import dataclass

from dual_jbl_sound.domain import AudioOutput, RouteHandle, RouteMode, RouteRequest, RouteStatus
from dual_jbl_sound.ports import AudioAdapterError


@dataclass
class _OwnedRoute:
    """Track one route's module, virtual sink, and destination ownership."""

    handle: RouteHandle
    sink_name: str
    module_id: int
    destination_ids: tuple[str, str]
    stopped: bool = False


class PipeWireRouteLifecycleMixin:
    """Provide owned mono route lifecycle over an adapter command boundary."""

    _MODULE_COMMAND = ("pactl", "list", "short", "modules")
    _IDENTITY_PATTERN = re.compile(r"^[A-Za-z0-9._-]+$")
    _ROUTE_PREFIX = "dual_jbl_sound_"

    def _initialize_route_lifecycle(
        self,
        sleeper: Callable[[float], None],
        name_factory: Callable[[], str] | None,
        poll_attempts: int,
        poll_interval_seconds: float,
    ) -> None:
        """Initialize in-memory ownership and bounded materialization polling."""
        if poll_attempts < 1 or poll_interval_seconds < 0:
            raise ValueError("polling configuration must be positive and non-negative.")
        self._sleeper = sleeper
        self._name_factory = name_factory or (lambda: secrets.token_hex(8))
        self._poll_attempts = poll_attempts
        self._poll_interval_seconds = poll_interval_seconds
        self._owned_routes: dict[str, _OwnedRoute] = {}

    def start_route(self, request: RouteRequest) -> RouteHandle:
        """Create and verify one owned mono duplicate route."""
        if request.mode is not RouteMode.MONO:
            raise AudioAdapterError("PipeWire dual route mode 'lr' is not implemented yet.")
        self._validate_destination_contract(request.destinations)
        current_outputs = self.discover_outputs()
        current_by_id = {output.identity: output for output in current_outputs}
        for destination in request.destinations:
            if destination.identity not in current_by_id:
                raise AudioAdapterError(
                    "Could not start route: destination is no longer available."
                )
            self._validate_destination(current_by_id[destination.identity])

        sink_name = self._new_sink_name(current_by_id)
        destination_ids = (request.destinations[0].identity, request.destinations[1].identity)
        default_before = self._get_default_sink()
        load_args = self._load_args(sink_name, destination_ids)
        try:
            result = self._run_command(load_args, "Could not load combine sink")
            module_id = self._parse_module_id(result.stdout)
            default_after = self._get_default_sink()
            if default_after != default_before:
                raise AudioAdapterError("Could not start route: default sink changed unexpectedly.")
            self._wait_for_materialized_route(sink_name, module_id, destination_ids)
        except Exception as error:
            cleanup_error = self._reconcile_partial_route(sink_name, destination_ids)
            if cleanup_error is not None:
                raise cleanup_error from error
            if isinstance(error, AudioAdapterError):
                raise
            raise AudioAdapterError("Could not start route safely.") from error

        handle = RouteHandle(f"{self._ROUTE_PREFIX}route_{secrets.token_hex(8)}")
        self._owned_routes[handle.value] = _OwnedRoute(
            handle=handle,
            sink_name=sink_name,
            module_id=module_id,
            destination_ids=destination_ids,
        )
        return handle

    def get_route_status(self, handle: RouteHandle) -> RouteStatus:
        """Observe module, virtual sink, and destinations for an owned route."""
        route = self._owned_route(handle)
        if route.stopped:
            return RouteStatus.STOPPED
        modules = self._owned_module_rows(route.sink_name, route.destination_ids)
        outputs = self.discover_outputs()
        output_ids = {output.identity for output in outputs}
        has_sink = route.sink_name in output_ids
        has_destinations = set(route.destination_ids).issubset(output_ids)
        if len(modules) == 1 and modules[0][0] == route.module_id and has_sink and has_destinations:
            return RouteStatus.ACTIVE
        if not modules and not has_sink:
            return RouteStatus.STOPPED
        return RouteStatus.FAILED

    def stop_route(self, handle: RouteHandle) -> None:
        """Unload only the unequivocally owned module and verify cleanup."""
        route = self._owned_route(handle)
        if route.stopped:
            return
        modules = self._owned_module_rows(route.sink_name, route.destination_ids)
        if not modules:
            outputs = self.discover_outputs()
            if route.sink_name not in {output.identity for output in outputs}:
                route.stopped = True
                return
            raise AudioAdapterError("Could not stop route: owned module is missing.")
        if len(modules) != 1 or modules[0][0] != route.module_id:
            raise AudioAdapterError("Could not stop route: ownership could not be proven safely.")

        self._run_command(
            ["pactl", "unload-module", str(route.module_id)],
            "Could not unload route",
        )
        if self._owned_module_rows(route.sink_name, route.destination_ids):
            raise AudioAdapterError("Could not stop route: owned module is still present.")
        if route.sink_name in {output.identity for output in self.discover_outputs()}:
            raise AudioAdapterError("Could not stop route: virtual sink is still present.")
        route.stopped = True

    def get_route_sink_name(self, handle: RouteHandle) -> str:
        """Return the generated virtual sink name for an owned route handle."""
        return self._owned_route(handle).sink_name

    def _validate_destination_contract(self, destinations: tuple[AudioOutput, AudioOutput]) -> None:
        """Reject duplicate, virtual, or unsafe destination identities."""
        if len(destinations) != 2 or destinations[0].identity == destinations[1].identity:
            raise AudioAdapterError("Could not start route: destinations must be distinct.")
        for destination in destinations:
            self._validate_destination(destination)

    def _validate_destination(self, destination: AudioOutput) -> None:
        """Reject unsafe identities and non-A2DP Bluetooth profiles."""
        identity = destination.identity
        if not self._IDENTITY_PATTERN.fullmatch(identity) or identity.startswith(
            self._ROUTE_PREFIX
        ):
            raise AudioAdapterError("Could not start route: destination identity is unsafe.")
        profile = destination.metadata.get("api.bluez5.profile")
        device_api = destination.metadata.get("device.api")
        if device_api == "bluez5" and profile != "a2dp-sink":
            raise AudioAdapterError("Could not start route: Bluetooth destination is not A2DP.")
        if profile is not None and profile != "a2dp-sink":
            raise AudioAdapterError("Could not start route: Bluetooth destination is not A2DP.")

    def _new_sink_name(self, current_outputs: Mapping[str, AudioOutput]) -> str:
        """Create one safe unique name in the adapter-owned namespace."""
        suffix = self._name_factory()
        sink_name = f"{self._ROUTE_PREFIX}{suffix}"
        if not self._IDENTITY_PATTERN.fullmatch(sink_name) or sink_name in current_outputs:
            raise AudioAdapterError(
                "Could not start route: generated sink name is unsafe or occupied."
            )
        return sink_name

    @staticmethod
    def _load_args(sink_name: str, destination_ids: tuple[str, str]) -> list[str]:
        """Build the exact mono duplicate module arguments."""
        return [
            "pactl",
            "load-module",
            "module-combine-sink",
            f"sink_name={sink_name}",
            f"sinks={destination_ids[0]},{destination_ids[1]}",
            "channels=2",
            "channel_map=front-left,front-right",
        ]

    def _get_default_sink(self) -> str:
        """Read the user's default sink without changing it."""
        result = self._run_command(["pactl", "get-default-sink"], "Could not read default sink")
        return result.stdout.strip()

    @staticmethod
    def _parse_module_id(stdout: str) -> int:
        """Parse a numeric load-module response without accepting ambiguity."""
        value = stdout.strip()
        if not re.fullmatch(r"\d+", value):
            raise AudioAdapterError("Could not start route: pactl returned an invalid module ID.")
        return int(value)

    def _wait_for_materialized_route(
        self,
        sink_name: str,
        module_id: int,
        destination_ids: tuple[str, str],
    ) -> None:
        """Poll briefly until the owned module and virtual sink are observable."""
        last_error: AudioAdapterError | None = None
        for attempt in range(self._poll_attempts):
            modules = self._owned_module_rows(sink_name, destination_ids)
            outputs = self.discover_outputs()
            output_ids = {output.identity for output in outputs}
            if (
                len(modules) == 1
                and modules[0][0] == module_id
                and sink_name in output_ids
                and set(destination_ids).issubset(output_ids)
            ):
                return
            last_error = AudioAdapterError("Could not start route: route did not materialize.")
            if attempt + 1 < self._poll_attempts:
                self._sleeper(self._poll_interval_seconds)
        raise last_error or AudioAdapterError("Could not start route: route did not materialize.")

    def _owned_module_rows(
        self,
        sink_name: str,
        destination_ids: tuple[str, str],
    ) -> list[tuple[int, str]]:
        """Return only exact module-combine-sink records owned by this route shape."""
        result = self._run_command(list(self._MODULE_COMMAND), "Could not inspect route modules")
        expected = (
            f"sink_name={sink_name}",
            f"sinks={destination_ids[0]},{destination_ids[1]}",
            "channels=2",
            "channel_map=front-left,front-right",
        )
        matches: list[tuple[int, str]] = []
        for raw_line in result.stdout.splitlines():
            fields = raw_line.split("\t", 2)
            if len(fields) != 3 or not fields[0].isdigit() or fields[1] != "module-combine-sink":
                continue
            if tuple(fields[2].split()) == expected:
                matches.append((int(fields[0]), fields[2]))
        return matches

    def _reconcile_partial_route(
        self,
        sink_name: str,
        destination_ids: tuple[str, str],
    ) -> AudioAdapterError | None:
        """Unload one unequivocal partial route and report uncertain ownership."""
        try:
            matches = self._owned_module_rows(sink_name, destination_ids)
            if not matches:
                return None
            if len(matches) != 1:
                return AudioAdapterError(
                    "Could not clean partial route: ownership is ambiguous for the generated route."
                )
            self._run_command(
                ["pactl", "unload-module", str(matches[0][0])],
                "Could not clean partial route",
            )
            if self._owned_module_rows(sink_name, destination_ids):
                return AudioAdapterError("Could not clean partial route: module remains present.")
            return None
        except AudioAdapterError as error:
            return error

    def _owned_route(self, handle: RouteHandle) -> _OwnedRoute:
        """Resolve an in-memory handle or reject a forged/unknown handle."""
        route = self._owned_routes.get(handle.value)
        if route is None:
            raise AudioAdapterError("Unknown or unowned route handle.")
        return route
