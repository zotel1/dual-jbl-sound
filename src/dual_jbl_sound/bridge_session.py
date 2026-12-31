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
            return (
                self._adapter.inspect_route_state(self._runtime_from_record(record))
                is RouteStatus.ACTIVE
            )

    def _stop_owned_route(self, expected: BridgeTarget) -> None:
        """Stop and clear the exact active route captured by a foreground owner."""
        with self._store.locked():
            record = self._store.load()
            if record is None:
                return
            if (
                record.phase != "active"
                or record.handle != expected.route_handle
                or record.sink_name != expected.sink_name
                or record.mode != expected.mode
            ):
                raise BridgeSessionError("Route session ownership changed; refusing owned cleanup.")
            runtime = self._runtime_from_record(record)
            if self._adapter.inspect_route_state(runtime) is RouteStatus.STOPPED:
                self._store.clear()
                return
            handle = self._adapter.restore_route_state(runtime)
            self._adapter.stop_route(handle)
            self._store.clear()
