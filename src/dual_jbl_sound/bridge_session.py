"""Session-owned route checks used by the foreground PCM bridge."""

from __future__ import annotations

from dual_jbl_sound.domain import RouteStatus
from dual_jbl_sound.pcm_bridge import BridgeTarget


class BridgeSessionError(RuntimeError):
    """Represent a safe failure to resolve an active route for bridging."""


class BridgeSessionMixin:
    """Provide short locked checks without holding the route lock during audio."""

    def bridge_target(self) -> BridgeTarget:
        """Return the active route identity for a foreground PCM bridge."""
        with self._store.locked():
            record = self._store.load()
            if record is None or record.phase != "active":
                raise BridgeSessionError("PCM bridge requires an active route.")
            runtime = self._runtime_from_record(record)
            if self._adapter.inspect_route_state(runtime) is not RouteStatus.ACTIVE:
                raise BridgeSessionError("PCM bridge route is not active.")
            return BridgeTarget(record.handle, record.sink_name, record.mode)

    def validate_bridge_target(self, target: BridgeTarget) -> bool:
        """Recheck exact private session ownership under a brief lifecycle lock."""
        with self._store.locked():
            record = self._store.load()
            if (
                record is None
                or record.phase != "active"
                or record.handle != target.route_handle
                or record.sink_name != target.sink_name
                or record.mode != target.mode
            ):
                return False
            return self._adapter.inspect_route_state(
                self._runtime_from_record(record)
            ) is RouteStatus.ACTIVE
