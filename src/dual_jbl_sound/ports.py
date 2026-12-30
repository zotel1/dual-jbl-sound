"""Adapter contracts for audio discovery and route lifecycle operations."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

from dual_jbl_sound.domain import AudioOutput, RouteHandle, RouteRequest, RouteStatus


class AudioAdapterError(RuntimeError):
    """Represent an infrastructure failure reported by an audio adapter."""


class AudioAdapter(Protocol):
    """Define the OS-independent boundary used by the application service."""

    def discover_outputs(self) -> Sequence[AudioOutput]:
        """Return currently available audio outputs."""

    def start_route(self, request: RouteRequest) -> RouteHandle:
        """Start a validated route and return its opaque handle."""

    def get_route_status(self, handle: RouteHandle) -> RouteStatus:
        """Return the adapter-observed status for a route handle."""

    def stop_route(self, handle: RouteHandle) -> None:
        """Stop a route identified by its opaque handle."""
