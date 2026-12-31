"""Application coordination for one private cross-process route session."""

from __future__ import annotations

import secrets
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

from dual_jbl_sound.application import AudioEngineService, RouteLifecycleError
from dual_jbl_sound.bridge_session import BridgeSessionError, BridgeSessionMixin
from dual_jbl_sound.domain import (
    DelayMilliseconds,
    RouteHandle,
    RouteMode,
    RouteOutputRole,
    RouteRequest,
    RouteStatus,
    VolumePercent,
)
from dual_jbl_sound.pcm_bridge_types import BridgeTarget
from dual_jbl_sound.ports import RouteRuntimeResource, RouteRuntimeState
from dual_jbl_sound.session_store import RouteSessionRecord, SessionResource, SessionStore


class SessionRouteAdapter(Protocol):
    """Describe the adapter capabilities needed by the session coordinator."""

    def start_route(self, request: RouteRequest, sink_name: str | None = None) -> RouteHandle:
        """Start one validated route with an optional reserved name."""

    def stop_route(self, handle: RouteHandle) -> None:
        """Stop one adapter-owned route."""

    def export_route_state(self, handle: RouteHandle) -> RouteRuntimeState:
        """Export exact in-memory ownership state."""

    def inspect_route_state(self, state: RouteRuntimeState) -> RouteStatus:
        """Observe stored ownership without mutating resources."""

    def restore_route_state(self, state: RouteRuntimeState) -> RouteHandle:
        """Restore exact ownership in a fresh adapter process."""

    def get_route_output_volume(self, handle: RouteHandle, role: RouteOutputRole) -> VolumePercent:
        """Read one active route output volume."""

    def set_route_output_volume(
        self, handle: RouteHandle, role: RouteOutputRole, volume: VolumePercent
    ) -> VolumePercent:
        """Set and read back one active route output volume."""


class SessionStatus(StrEnum):
    """Represent user-visible session states, including recoverable pending."""

    STOPPED = "stopped"
    ACTIVE = "active"
    PENDING = "pending"
    FAILED = "failed"


class RouteSessionError(RuntimeError):
    """Indicate a safe session lifecycle failure."""


@dataclass(frozen=True)
class StartedRoute:
    """Return the verified handle and safe generated sink name from start."""

    handle: RouteHandle
    sink_name: str


class RouteSessionManager(BridgeSessionMixin):
    """Coordinate one route, its private record, and adapter ownership."""

    def __init__(self, adapter: SessionRouteAdapter, store: SessionStore) -> None:
        """Store the injected adapter and private state backend."""
        self._adapter = adapter
        self._service = AudioEngineService(adapter)
        self._store = store

    def start(
        self,
        mode: RouteMode,
        first_query: str,
        second_query: str,
        delays: tuple[DelayMilliseconds, DelayMilliseconds] = (
            DelayMilliseconds(0),
            DelayMilliseconds(0),
        ),
    ) -> StartedRoute:
        """Resolve, reserve, start, and persist one verified route atomically."""
        with self._store.locked():
            existing = self._store.load()
            if existing is not None:
                if self._inspect(existing) is not SessionStatus.STOPPED:
                    raise RouteSessionError(
                        "A route session already exists; inspect or stop it before starting."
                    )
                self._store.clear()

            try:
                request = self._service.prepare_route(mode, first_query, second_query, delays)
            except Exception as error:
                raise RouteSessionError(
                    self._safe_message(error, "Could not resolve route destinations.")
                ) from error
            prefix = "dual_jbl_sound_lr_" if mode is RouteMode.LR else "dual_jbl_sound_"
            sink_name = f"{prefix}{secrets.token_hex(8)}"
            pending = RouteSessionRecord(
                phase="pending",
                sink_name=sink_name,
                handle=f"pending_{secrets.token_hex(8)}",
                destinations=(request.destinations[0].identity, request.destinations[1].identity),
                mode=mode.value,
                delays=request.delays,
            )
            self._store.save(pending)
            try:
                handle = self._service.start_prepared_route(request, sink_name)
                try:
                    runtime = self._adapter.export_route_state(handle)
                    active = self._record_from_runtime(runtime)
                    self._store.save(active)
                except Exception as error:
                    self._stop_after_persist_failure(handle, error)
                return StartedRoute(handle=handle, sink_name=sink_name)
            except Exception as error:
                self._reconcile_pending_after_failure(pending)
                raise RouteSessionError(
                    self._safe_message(error, "Could not start route.")
                ) from error

    def status(self) -> SessionStatus:
        """Observe the stored route from this process without inventing success."""
        with self._store.locked():
            record = self._store.load()
            return SessionStatus.STOPPED if record is None else self._inspect(record)

    def stop(self) -> SessionStatus:
        """Restore and stop only the exact recorded route, then clear state."""
        with self._store.locked():
            record = self._store.load()
            if record is None:
                return SessionStatus.STOPPED
            runtime = self._runtime_from_record(record)
            try:
                status = self._adapter.inspect_route_state(runtime)
                if status is RouteStatus.STOPPED:
                    self._store.clear()
                    return SessionStatus.STOPPED
                handle = self._adapter.restore_route_state(runtime)
                self._adapter.stop_route(handle)
            except Exception as error:
                raise RouteSessionError(
                    self._safe_message(error, "Could not stop route.")
                ) from error
            self._store.clear()
            return SessionStatus.STOPPED

    def stop_owned(self, expected: BridgeTarget) -> SessionStatus:
        """Stop only the exact route target captured by a foreground owner."""
        try:
            self._stop_owned_route(expected)
        except BridgeSessionError as error:
            raise RouteSessionError(str(error)) from error
        except Exception as error:
            raise RouteSessionError(
                self._safe_message(error, "Could not stop owned route safely.")
            ) from error
        return SessionStatus.STOPPED

    def get_volume(self, role: RouteOutputRole) -> VolumePercent:
        """Read one active L/R playback volume while holding the session lock."""
        with self._store.locked():
            record, runtime, handle = self._prepare_volume_operation()
            del record, runtime
            return self._service.get_route_output_volume(handle, role)

    def set_volume(self, role: RouteOutputRole, volume: VolumePercent) -> VolumePercent:
        """Set one active L/R playback volume while holding the session lock."""
        with self._store.locked():
            record, runtime, handle = self._prepare_volume_operation()
            del record, runtime
            return self._service.set_route_output_volume(handle, role, volume)

    def get_volumes(self) -> tuple[VolumePercent, VolumePercent]:
        """Read both active L/R playback volumes under one session lock."""
        with self._store.locked():
            record, runtime, handle = self._prepare_volume_operation()
            del record, runtime
            return (
                self._service.get_route_output_volume(handle, RouteOutputRole.A),
                self._service.get_route_output_volume(handle, RouteOutputRole.B),
            )

    def set_volumes(
        self, output_a: VolumePercent, output_b: VolumePercent
    ) -> tuple[VolumePercent, VolumePercent]:
        """Apply both volumes under one lock and restore A if B fails."""
        if not isinstance(output_a, VolumePercent) or not isinstance(output_b, VolumePercent):
            raise RouteSessionError("Route volume values are invalid.")
        with self._store.locked():
            record, runtime, handle = self._prepare_volume_operation()
            try:
                previous_a = self._service.get_route_output_volume(handle, RouteOutputRole.A)
                previous_b = self._service.get_route_output_volume(handle, RouteOutputRole.B)
            except Exception as error:
                raise RouteSessionError(
                    "Volume apply preflight failed; no output changed."
                ) from error
            attempted_a = False
            attempted_b = False
            try:
                attempted_a = True
                applied_a = self._service.set_route_output_volume(
                    handle, RouteOutputRole.A, output_a
                )
                attempted_b = True
                applied_b = self._service.set_route_output_volume(
                    handle, RouteOutputRole.B, output_b
                )
                observed_a = self._service.get_route_output_volume(handle, RouteOutputRole.A)
                observed_b = self._service.get_route_output_volume(handle, RouteOutputRole.B)
                if (observed_a, observed_b) != (output_a, output_b):
                    raise RouteSessionError("Volume pair readback did not match the target.")
            except Exception as error:
                try:
                    self._rollback_volumes(
                        record,
                        runtime,
                        previous_a,
                        previous_b,
                        attempted_a,
                        attempted_b,
                    )
                except Exception as rollback_error:
                    raise RouteSessionError(
                        "Volume apply partially failed; rollback could not be verified."
                    ) from rollback_error
                raise RouteSessionError(
                    "Volume apply failed; attempted outputs were restored."
                ) from error
            return applied_a, applied_b

    def get_delays(self) -> tuple[DelayMilliseconds, DelayMilliseconds]:
        """Read the requested active L/R delays without claiming measurement."""
        with self._store.locked():
            record = self._store.load()
            if record is None or record.phase != "active" or record.mode != "lr":
                raise RouteSessionError("Delay inspection requires an active L/R session.")
            runtime = self._runtime_from_record(record)
            if self._adapter.inspect_route_state(runtime) is not RouteStatus.ACTIVE:
                raise RouteSessionError("Delay inspection requires an ACTIVE L/R session.")
            return record.delays

    def _rollback_volumes(
        self,
        record: RouteSessionRecord,
        runtime: RouteRuntimeState,
        previous_a: VolumePercent,
        previous_b: VolumePercent,
        attempted_a: bool,
        attempted_b: bool,
    ) -> None:
        """Restore attempted values only when the exact original route remains owned."""
        current_record = self._store.load()
        if current_record != record:
            raise RouteSessionError("Route session changed; refusing cross-session rollback.")
        current_runtime = self._runtime_from_record(current_record)
        if current_runtime != runtime:
            raise RouteSessionError("Route ownership changed; refusing rollback.")
        if self._adapter.inspect_route_state(current_runtime) is not RouteStatus.ACTIVE:
            raise RouteSessionError("Original route is no longer ACTIVE; rollback is uncertain.")
        rollback_handle = self._adapter.restore_route_state(current_runtime)
        if attempted_a:
            self._service.set_route_output_volume(rollback_handle, RouteOutputRole.A, previous_a)
        if attempted_b:
            self._service.set_route_output_volume(rollback_handle, RouteOutputRole.B, previous_b)
        verified_a = self._service.get_route_output_volume(rollback_handle, RouteOutputRole.A)
        verified_b = self._service.get_route_output_volume(rollback_handle, RouteOutputRole.B)
        if verified_a != previous_a or verified_b != previous_b:
            raise RouteSessionError("Volume rollback readback did not match.")

    def _prepare_volume_operation(self):
        """Validate active LR session ownership before a volume operation."""
        record = self._store.load()
        if record is None or record.phase != "active" or record.mode != "lr":
            raise RouteSessionError("Route volume requires an active L/R session.")
        runtime = self._runtime_from_record(record)
        try:
            status = self._adapter.inspect_route_state(runtime)
            if status is not RouteStatus.ACTIVE:
                raise RouteSessionError("Route volume requires an ACTIVE L/R session.")
            handle = self._adapter.restore_route_state(runtime)
        except RouteSessionError:
            raise
        except Exception as error:
            raise RouteSessionError(
                self._safe_message(error, "Could not validate route volume ownership.")
            ) from error
        return record, runtime, handle

    def _inspect(self, record: RouteSessionRecord) -> SessionStatus:
        """Map adapter observation to a session state without changing the record."""
        try:
            status = self._adapter.inspect_route_state(self._runtime_from_record(record))
        except Exception as error:
            raise RouteSessionError(
                self._safe_message(error, "Could not inspect route session safely.")
            ) from error
        if status is RouteStatus.ACTIVE:
            return SessionStatus.PENDING if record.phase == "pending" else SessionStatus.ACTIVE
        if status is RouteStatus.STOPPED:
            return SessionStatus.STOPPED
        return SessionStatus.FAILED

    def _stop_after_persist_failure(
        self,
        handle: RouteHandle,
        error: Exception,
    ) -> None:
        """Attempt cleanup after active-state persistence fails, preserving uncertainty."""
        try:
            self._adapter.stop_route(handle)
        except Exception as cleanup_error:
            raise RouteSessionError(
                self._safe_message(
                    cleanup_error,
                    "Route started but state could not be saved or cleaned safely.",
                )
            ) from error
        self._store.clear()
        raise RouteSessionError(
            "Route state could not be saved; route was cleaned safely."
        ) from error

    def _reconcile_pending_after_failure(self, pending: RouteSessionRecord) -> None:
        """Clear pending intent only when the adapter proves no route remains."""
        try:
            if self._inspect(pending) is SessionStatus.STOPPED:
                self._store.clear()
        except Exception:
            return

    @staticmethod
    def _record_from_runtime(runtime: RouteRuntimeState) -> RouteSessionRecord:
        """Convert adapter-owned runtime state into the private record format."""
        return RouteSessionRecord(
            phase="active",
            sink_name=runtime.sink_name,
            handle=runtime.handle,
            destinations=runtime.destinations,
            module_id=runtime.module_id,
            mode=runtime.mode,
            resources=tuple(
                SessionResource(resource.module_id, resource.module_name, resource.arguments)
                for resource in runtime.resources
            ),
            delays=runtime.delays,
        )

    @staticmethod
    def _runtime_from_record(record: RouteSessionRecord) -> RouteRuntimeState:
        """Convert validated private state into adapter ownership state."""
        return RouteRuntimeState(
            handle=record.handle,
            sink_name=record.sink_name,
            destinations=record.destinations,
            module_id=record.module_id,
            mode=record.mode,
            resources=tuple(
                RouteRuntimeResource(resource.module_id, resource.module_name, resource.arguments)
                for resource in record.resources
            ),
            delays=record.delays,
        )

    @staticmethod
    def _safe_message(error: Exception, fallback: str) -> str:
        """Return a concise typed error without raw command output."""
        if isinstance(error, RouteLifecycleError):
            return str(error)
        return fallback
