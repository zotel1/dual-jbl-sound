"""Pure domain models for dual-output audio routing."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from types import MappingProxyType


class RouteMode(StrEnum):
    """Describe how one source is assigned to two audio outputs."""

    MONO = "mono"
    LR = "lr"


class RouteOutputRole(StrEnum):
    """Identify the first or second destination of an ordered route."""

    A = "a"
    B = "b"


@dataclass(frozen=True)
class VolumePercent:
    """Represent one bounded playback-stream volume percentage."""

    value: int

    def __post_init__(self) -> None:
        """Reject booleans, non-integers, and values outside 0–100 percent."""
        if type(self.value) is not int or not 0 <= self.value <= 100:
            raise ValueError("Volume percentage must be an integer from 0 to 100.")


class RouteStatus(StrEnum):
    """Represent the minimum observable lifecycle state of a route."""

    STOPPED = "stopped"
    ACTIVE = "active"
    FAILED = "failed"


class InvalidRouteError(ValueError):
    """Indicate that a route request violates domain constraints."""


@dataclass(frozen=True)
class AudioOutput:
    """Represent a discovered output with an opaque runtime identity."""

    identity: str
    name: str
    metadata: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        """Validate and freeze the identity and display metadata."""
        if not self.identity:
            raise ValueError("Audio output identity must not be empty.")
        if not self.name:
            raise ValueError("Audio output name must not be empty.")
        object.__setattr__(self, "metadata", MappingProxyType(dict(self.metadata)))


@dataclass(frozen=True)
class RouteRequest:
    """Describe a validated route to exactly two distinct outputs."""

    destinations: tuple[AudioOutput, AudioOutput]
    mode: RouteMode

    def __post_init__(self) -> None:
        """Normalize valid modes and freeze destinations before validation."""
        object.__setattr__(self, "destinations", tuple(self.destinations))
        if len(self.destinations) != 2:
            raise InvalidRouteError("A route requires exactly two destinations.")
        try:
            mode = RouteMode(self.mode)
        except (TypeError, ValueError) as error:
            raise InvalidRouteError(
                f"Unsupported route mode: {self.mode!r}. Use 'mono' or 'lr'."
            ) from error
        object.__setattr__(self, "mode", mode)
        identities = [output.identity for output in self.destinations]
        if len(set(identities)) != 2:
            raise InvalidRouteError("Route destinations must have distinct identities.")


@dataclass(frozen=True)
class RouteHandle:
    """Carry an opaque adapter-owned identifier for a started route."""

    value: str

    def __post_init__(self) -> None:
        """Reject an unusable empty route handle."""
        if not self.value:
            raise ValueError("Route handle must not be empty.")
