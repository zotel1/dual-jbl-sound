"""Adapter contracts for audio discovery and route lifecycle operations."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

from dual_jbl_sound.domain import (
    AudioOutput,
    DelayMilliseconds,
    RouteHandle,
    RouteOutputRole,
    RouteRequest,
    RouteStatus,
    VolumePercent,
)


@dataclass(frozen=True)
class RouteRuntimeState:
    """Carry private runtime ownership data between route processes."""

    handle: str
    sink_name: str
    destinations: tuple[str, str]
    module_id: int | None
    mode: str = "mono"
    resources: tuple[RouteRuntimeResource, ...] = ()
    delays: tuple[DelayMilliseconds, DelayMilliseconds] = (
        DelayMilliseconds(0),
        DelayMilliseconds(0),
    )


@dataclass(frozen=True)
class RouteRuntimeResource:
    """Describe one exact owned module for cross-process restoration."""

    module_id: int | None
    module_name: str
    arguments: str


class AudioAdapterError(RuntimeError):
    """Represent an infrastructure failure reported by an audio adapter."""


class AudioAdapter(Protocol):
    """Define the OS-independent boundary used by the application service."""

    def discover_outputs(self) -> Sequence[AudioOutput]:
        """Return currently available audio outputs."""

    def start_route(self, request: RouteRequest, sink_name: str | None = None) -> RouteHandle:
        """Start a validated route and return its opaque handle."""

    def get_route_status(self, handle: RouteHandle) -> RouteStatus:
        """Return the adapter-observed status for a route handle."""

    def stop_route(self, handle: RouteHandle) -> None:
        """Stop a route identified by its opaque handle."""

    def get_route_output_volume(
        self, handle: RouteHandle, role: RouteOutputRole
    ) -> VolumePercent:
        """Read one owned L/R playback-stream volume."""

    def set_route_output_volume(
        self, handle: RouteHandle, role: RouteOutputRole, volume: VolumePercent
    ) -> VolumePercent:
        """Set and read back one owned L/R playback-stream volume."""
