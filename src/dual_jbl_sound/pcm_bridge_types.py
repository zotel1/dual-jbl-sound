"""Public types and protocols for the owned PCM bridge."""

from __future__ import annotations

from dataclasses import dataclass
from typing import BinaryIO, Protocol


@dataclass(frozen=True)
class BridgeTarget:
    """Identify the already-owned route sink without persisting numeric IDs."""

    route_handle: str
    sink_name: str
    mode: str


@dataclass(frozen=True)
class BridgeGraphSnapshot:
    """Describe only observed bridge ports and owned links."""

    route_active: bool
    sink_name: str
    stream_name: str | None = None
    stream_ports: tuple[int, int] | None = None
    sink_ports: tuple[int, int] | None = None
    links: tuple[tuple[int, int], ...] = ()
    stream_serial: int | None = None


class BridgeGraph(Protocol):
    """Inspect only the exact route and stream resources owned by the bridge."""

    def inspect(self, target: BridgeTarget, stream_name: str) -> BridgeGraphSnapshot:
        """Return a fresh route and graph snapshot without changing resources."""

    def set_process_pid(self, pid: int) -> None:
        """Bind subsequent graph observations to the owned consumer process."""


class BridgeProcess(Protocol):
    """Describe the limited process surface used by the bridge."""

    stdin: BinaryIO
    pid: int

    def poll(self) -> int | None:
        """Return the process exit code when it has terminated."""

    def wait(self, timeout: float | None = None) -> int:
        """Wait for process termination with a finite timeout."""

    def terminate(self) -> None:
        """Request process termination."""

    def kill(self) -> None:
        """Force process termination after a bounded grace period."""


class BridgeProcessFactory(Protocol):
    """Create a stdout PCM consumer with a fixed argv and no shell."""

    def __call__(self, args: tuple[str, ...]) -> BridgeProcess:
        """Start one process whose stdin accepts raw PCM."""
