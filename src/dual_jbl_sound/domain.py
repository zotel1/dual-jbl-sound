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


@dataclass(frozen=True)
class DelayMilliseconds:
    """Represent one bounded non-negative fixed route delay request."""

    value: int

    def __post_init__(self) -> None:
        """Reject booleans, non-integers, negatives, and excessive delays."""
        if type(self.value) is not int or not 0 <= self.value <= 1000:
            raise ValueError("Route delay must be an integer from 0 to 1000 ms.")


def normalize_route_delays(
    values: object, mode: RouteMode
) -> tuple[DelayMilliseconds, DelayMilliseconds]:
    """Normalize and validate the ordered delays for one route mode."""
    raw_values = tuple(values)  # type: ignore[arg-type]
    if len(raw_values) != 2:
        raise ValueError("Route requires exactly two delay values.")
    delays = tuple(
        value if isinstance(value, DelayMilliseconds) else DelayMilliseconds(value)
        for value in raw_values
    )
    if mode is RouteMode.MONO and any(delay.value for delay in delays):
        raise ValueError("Mono routes do not support a non-zero delay.")
    return delays


def deserialize_route_delays(value: object) -> tuple[int, int]:
    """Validate the JSON list form of two persisted delay integers."""
    if (
        not isinstance(value, list)
        or len(value) != 2
        or any(type(item) is not int or not 0 <= item <= 1000 for item in value)
    ):
        raise ValueError("Persisted route delays must be a list of two bounded integers.")
    return value[0], value[1]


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
    delays: tuple[DelayMilliseconds, DelayMilliseconds] = field(
        default_factory=lambda: (DelayMilliseconds(0), DelayMilliseconds(0))
    )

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
        try:
            delays = normalize_route_delays(self.delays, mode)
        except (TypeError, ValueError) as error:
            raise InvalidRouteError("Route delays must be integers from 0 to 1000 ms.") from error
        object.__setattr__(self, "delays", delays)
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
