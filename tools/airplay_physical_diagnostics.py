"""Unprivileged, injected harness for a future AirPlay physical trial."""

from __future__ import annotations

import argparse
import secrets
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Protocol

from dual_jbl_sound.airplay_supervisor import AirPlayContainmentGate
from dual_jbl_sound.domain import AudioOutput, RouteMode
from dual_jbl_sound.pcm_bridge import BridgeTarget
from dual_jbl_sound.pcm_diagnostics import PcmDiagnosticsSnapshot, PcmStreamDiagnostics
from dual_jbl_sound.route_session import StartedRoute
from dual_jbl_sound.targets import TargetSelectionError, select_targets


class RouteManager(Protocol):
    """Expose only the session lifecycle used by the diagnostic harness."""

    def start(self, mode: RouteMode, first_query: str, second_query: str) -> StartedRoute:
        """Start one owned route using display-name queries."""

    def stop(self) -> object:
        """Stop only the currently owned route."""


class Supervisor(Protocol):
    """Run one foreground receiver session with cancellation support."""

    def run(self, cancelled: Callable[[], bool] = lambda: False) -> None:
        """Run the receiver and owned PCM bridge until cancellation or EOF."""


class SupervisorFactory(Protocol):
    """Build a supervisor with an exact route target and diagnostics collector."""

    def __call__(
        self,
        target_provider: Callable[[], BridgeTarget],
        diagnostics: PcmStreamDiagnostics,
        latency_ms: int,
        password: str,
    ) -> Supervisor:
        """Return a supervisor whose dependencies were injected by the caller."""


@dataclass(frozen=True)
class DiagnosticReport:
    """Contain only numeric snapshots and safe lifecycle facts."""

    snapshots: tuple[PcmDiagnosticsSnapshot, ...]
    receiver_error: str | None
    default_preserved: bool


class PhysicalDiagnosticError(RuntimeError):
    """Indicate that the physical diagnostic preconditions failed safely."""


class PhysicalDiagnosticRunner:
    """Coordinate one bounded, gate-required physical diagnostic session."""

    def __init__(
        self,
        discover_outputs: Callable[[], Sequence[AudioOutput]],
        route_manager: RouteManager,
        containment_gate: AirPlayContainmentGate,
        supervisor_factory: SupervisorFactory,
        read_default_sink: Callable[[], str],
        display_password: Callable[[str], None] = print,
        password_factory: Callable[[], str] = lambda: secrets.token_urlsafe(18),
        clock: Callable[[], float] = time.monotonic,
        monitor_interval: float = 2.0,
    ) -> None:
        """Inject all operating-system boundaries and bounded monitor timing."""
        if not 2 <= monitor_interval <= 5:
            raise ValueError("monitor_interval must be between 2 and 5 seconds.")
        self._discover_outputs = discover_outputs
        self._route_manager = route_manager
        self._gate = containment_gate
        self._supervisor_factory = supervisor_factory
        self._read_default_sink = read_default_sink
        self._display_password = display_password
        self._password_factory = password_factory
        self._clock = clock
        self._monitor_interval = monitor_interval

    def run(
        self,
        left_name: str,
        right_name: str,
        latency_ms: int = 300,
        duration_seconds: float = 60.0,
        cancelled: Callable[[], bool] = lambda: False,
    ) -> DiagnosticReport:
        """Run one exact-name L/R trial and clean only its owned route."""
        self._validate_parameters(left_name, right_name, latency_ms, duration_seconds)
        if not self._gate.verified():
            raise PhysicalDiagnosticError("Fresh network containment is not verified.")
        self._validate_a2dp_targets(left_name, right_name)
        default_before = self._read_default_sink()
        started = self._route_manager.start(RouteMode.LR, left_name, right_name)
        target = BridgeTarget(str(started.handle), started.sink_name, RouteMode.LR.value)
        diagnostics = PcmStreamDiagnostics(clock=self._clock)
        try:
            password = self._password_factory()
            if not isinstance(password, str) or not 12 <= len(password) <= 128:
                raise PhysicalDiagnosticError("Generated diagnostic password is invalid.")
            self._display_password(password)
        except Exception:
            self._route_manager.stop()
            raise
        stop_event = threading.Event()
        snapshots: list[PcmDiagnosticsSnapshot] = []
        receiver_error: str | None = None
        worker: threading.Thread | None = None

        try:
            supervisor = self._supervisor_factory(lambda: target, diagnostics, latency_ms, password)

            def run_supervisor() -> None:
                """Run the foreground supervisor while the monitor samples metrics."""
                nonlocal receiver_error
                try:
                    supervisor.run(lambda: stop_event.is_set() or cancelled())
                except Exception as error:
                    receiver_error = type(error).__name__

            worker = threading.Thread(target=run_supervisor, name="airplay-diagnostic", daemon=True)
            deadline = self._clock() + duration_seconds
            worker.start()
            while worker.is_alive() and not cancelled() and self._clock() < deadline:
                stop_event.wait(self._monitor_interval)
                snapshots.append(diagnostics.snapshot())
            stop_event.set()
            worker.join(timeout=5.0)
            if worker.is_alive():
                raise PhysicalDiagnosticError("Diagnostic supervisor did not stop safely.")
            snapshots.append(diagnostics.snapshot())
        finally:
            stop_event.set()
            if worker is not None and worker.is_alive():
                worker.join(timeout=5.0)
            self._route_manager.stop()
        default_after = self._read_default_sink()
        if default_before != default_after:
            raise PhysicalDiagnosticError("Default sink changed during the owned diagnostic.")
        if receiver_error is not None:
            raise PhysicalDiagnosticError("AirPlay diagnostic supervisor failed safely.")
        return DiagnosticReport(tuple(snapshots), None, True)

    def _validate_a2dp_targets(self, left_name: str, right_name: str) -> None:
        """Require two distinct exact display names with confirmed A2DP metadata."""
        outputs = tuple(self._discover_outputs())
        try:
            left, right = select_targets(outputs, left_name, right_name)
        except TargetSelectionError as error:
            raise PhysicalDiagnosticError("Exact output-name selection failed safely.") from error
        if left.name != left_name or right.name != right_name:
            raise PhysicalDiagnosticError("Physical diagnostics require exact display names.")
        if not all(self._is_a2dp(output) for output in (left, right)):
            raise PhysicalDiagnosticError("Both diagnostic outputs must be confirmed A2DP sinks.")

    @staticmethod
    def _is_a2dp(output: AudioOutput) -> bool:
        """Accept only BlueZ outputs explicitly reporting the A2DP sink profile."""
        return (
            output.metadata.get("device.api") == "bluez5"
            and output.metadata.get("api.bluez5.profile") == "a2dp-sink"
        )

    @staticmethod
    def _validate_parameters(
        left_name: str, right_name: str, latency_ms: int, duration_seconds: float
    ) -> None:
        """Reject unsafe duration, latency, and empty display-name parameters."""
        if not left_name or not right_name or left_name == right_name:
            raise PhysicalDiagnosticError("Two distinct display names are required.")
        if type(latency_ms) is not int or latency_ms not in {300, 500}:
            raise PhysicalDiagnosticError("Diagnostic latency must be 300 or 500 ms.")
        if type(duration_seconds) not in {int, float} or not 1 <= duration_seconds <= 600:
            raise PhysicalDiagnosticError("Diagnostic duration must be between 1 and 600 seconds.")


def main(argv: Sequence[str] | None = None) -> int:
    """Expose only a dry-run protocol entry point; live dependencies must be injected."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--left", required=True, help="Exact left A2DP display name")
    parser.add_argument("--right", required=True, help="Exact right A2DP display name")
    parser.add_argument("--latency-ms", type=int, choices=(300, 500), default=300)
    parser.add_argument("--duration-seconds", type=float, default=60.0)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    if not args.dry_run:
        parser.error(
            "Live execution requires injected gate, route, supervisor, and "
            "default-reader dependencies."
        )
    print(
        f"dry-run: exact A2DP names selected; latency={args.latency_ms}ms; "
        f"nominal-duration={args.duration_seconds:g}s; no receiver or audio started"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
