"""Owned L/R playback-stream volume operations for PipeWire."""

from __future__ import annotations

import math
from typing import Any

from dual_jbl_sound.domain import RouteHandle, RouteOutputRole, RouteStatus, VolumePercent
from dual_jbl_sound.ports import AudioAdapterError


class PipeWireVolumeMixin:
    """Change only the sink-input stream owned by an active L/R loopback."""

    def get_route_output_volume(
        self, handle: RouteHandle, role: RouteOutputRole
    ) -> VolumePercent:
        """Read one fresh, uniquely owned L/R sink-input volume."""
        route, role = self._volume_route(handle, role)
        index, row = self._volume_stream(route, role)
        del index
        return self._read_volume(row)

    def set_route_output_volume(
        self, handle: RouteHandle, role: RouteOutputRole, volume: VolumePercent
    ) -> VolumePercent:
        """Set an absolute percentage and confirm it on a fresh readback."""
        if not isinstance(volume, VolumePercent):
            raise AudioAdapterError("Route volume must be a VolumePercent value.")
        route, role = self._volume_route(handle, role)
        index, current = self._volume_stream(route, role)
        self._read_volume(current)
        self._run_command(
            ["pactl", "set-sink-input-volume", str(index), f"{volume.value}%"],
            "Could not set route playback volume",
        )
        readback_index, observed = self._volume_stream(route, role)
        if readback_index != index:
            raise AudioAdapterError("Route playback stream changed during volume update.")
        readback = self._read_volume(observed)
        self._volume_route(handle, role)
        if readback != volume:
            raise AudioAdapterError("Route playback volume readback did not match the target.")
        return readback

    def _volume_route(self, handle: RouteHandle, role: RouteOutputRole):
        """Validate an active L/R route and normalize its role before discovery."""
        try:
            role = RouteOutputRole(role)
        except (TypeError, ValueError) as error:
            raise AudioAdapterError("Route volume role must be 'a' or 'b'.") from error
        route = self._owned_lr_routes.get(handle.value)
        if route is None or route.stopped:
            raise AudioAdapterError("Route volume requires an active L/R route.")
        if (
            self._inspect_lr(
                route.sink_name, route.destinations, route.resources, route.delays
            )
            is not RouteStatus.ACTIVE
        ):
            raise AudioAdapterError("Route volume requires an ACTIVE L/R route.")
        return route, role

    def _volume_stream(self, route, role: RouteOutputRole) -> tuple[int, dict[str, Any]]:
        """Resolve one unique sink-input by loopback owner and observed destination."""
        resources = self._canonical_resources(
            route.sink_name, route.destinations, route.resources, route.delays
        )
        loopback = resources[1 if role is RouteOutputRole.A else 2]
        if loopback.module_id is None:
            raise AudioAdapterError("Route volume ownership has no module ID.")
        target = route.destinations[0 if role is RouteOutputRole.A else 1]
        owner_matches = [
            row
            for row in self._json_list(["pactl", "-f", "json", "list", "sink-inputs"])
            if self._owner_module(row) == loopback.module_id
        ]
        if len(owner_matches) != 1:
            raise AudioAdapterError("Route volume requires exactly one owned playback stream.")
        matches = [
            row for row in owner_matches if self._stream_target(row, "sink-inputs") == target
        ]
        if len(matches) != 1:
            raise AudioAdapterError("Route volume playback stream destination changed.")
        index = matches[0].get("index")
        if type(index) is not int or index < 0:
            raise AudioAdapterError("Route volume playback stream has no safe index.")
        return index, matches[0]

    @staticmethod
    def _read_volume(row: dict[str, Any]) -> VolumePercent:
        """Normalize consistent Pulse channel volumes to a bounded percentage."""
        if row.get("has_volume") is False or row.get("volume_writable") is False:
            raise AudioAdapterError("Route playback volume is unavailable or not writable.")
        properties = row.get("properties")
        if isinstance(properties, dict) and (
            properties.get("has_volume") is False
            or properties.get("volume_writable") is False
        ):
            raise AudioAdapterError("Route playback volume is unavailable or not writable.")
        raw = row.get("volume")
        values: list[int] = []
        if isinstance(raw, dict):
            entries = raw.values()
        elif isinstance(raw, list):
            entries = raw
        else:
            entries = (raw,)
        for entry in entries:
            if isinstance(entry, dict):
                if "value_percent" in entry:
                    percent = PipeWireVolumeMixin._percent(entry["value_percent"])
                    if "value" in entry:
                        raw_percent = PipeWireVolumeMixin._pulse_value(entry["value"])
                        if raw_percent != percent:
                            raise AudioAdapterError(
                                "Route playback volume representations disagree."
                            )
                    values.append(percent)
                elif "value" in entry:
                    values.append(PipeWireVolumeMixin._pulse_value(entry["value"]))
                else:
                    raise AudioAdapterError("Route playback volume channel is malformed.")
            elif isinstance(entry, (int, float)) and not isinstance(entry, bool):
                values.append(PipeWireVolumeMixin._pulse_value(entry))
            else:
                raise AudioAdapterError("Route playback volume channel is malformed.")
        if not values or len(set(values)) != 1:
            raise AudioAdapterError("Route playback volume channels are missing or inconsistent.")
        try:
            return VolumePercent(values[0])
        except ValueError as error:
            raise AudioAdapterError(
                "Route playback volume is outside the supported range."
            ) from error

    @staticmethod
    def _percent(value: Any) -> int:
        """Parse a JSON percentage representation with ordinary rounding."""
        if isinstance(value, str):
            value = value.strip().removesuffix("%")
            try:
                value = float(value)
            except ValueError as error:
                raise AudioAdapterError("Route playback volume percentage is invalid.") from error
        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(value)
            or not 0 <= value <= 100
        ):
            raise AudioAdapterError("Route playback volume percentage is invalid.")
        return round(value)

    @staticmethod
    def _pulse_value(value: Any) -> int:
        """Convert a bounded raw Pulse value to a percentage."""
        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(value)
        ):
            raise AudioAdapterError("Route playback volume value is invalid.")
        if 0 <= value <= 65536:
            return round(value * 100 / 65536)
        raise AudioAdapterError("Route playback volume value is outside Pulse range.")
