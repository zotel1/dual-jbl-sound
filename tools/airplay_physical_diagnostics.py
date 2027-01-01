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
from dual_jbl_sound.airplay_supervisor_types import AirPlaySupervisorCancelled
from dual_jbl_sound.domain import AudioOutput, RouteMode
from dual_jbl_sound.pcm_bridge import BridgeTarget
from dual_jbl_sound.pcm_diagnostics import PcmDiagnosticsSnapshot, PcmStreamDiagnostics
from dual_jbl_sound.route_session import StartedRoute
from dual_jbl_sound.targets import TargetSelectionError, select_targets


class RouteManager(Protocol):
    """Expose only the session lifecycle used by the diagnostic harness."""

    def start(self, mode: RouteMode, first_query: str, second_query: str) -> StartedRoute:
        """Start one owned route using display-name queries."""

    def bridge_target(self) -> BridgeTarget:
        """Return the currently active route target under the session lock."""

    def stop_owned(self, expected: BridgeTarget) -> object:
        """Stop only the exact route target captured by this harness."""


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
        containment_gate: AirPlayContainmentGate,
    ) -> Supervisor:
        """Return a supervisor whose dependencies were injected by the caller."""


@dataclass(frozen=True)
class DiagnosticReport:
    """Contain only numeric samples and safe lifecycle facts."""

    samples: tuple[DiagnosticSample, ...]
    status: str
    receiver_error: str | None
    audio_observed: bool
    default_preserved: bool
    cleanup_succeeded: bool


@dataclass(frozen=True)
class DiagnosticSample:
    """Contain one timestamped aggregate sample and input/output deltas."""

    elapsed_seconds: float
    snapshot: PcmDiagnosticsSnapshot
    input_delta: int
    output_delta: int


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
        verify_session_scope: Callable[[], None],
        display_password: Callable[[str], None] = print,
        password_factory: Callable[[], str] = lambda: secrets.token_urlsafe(18),
        clock: Callable[[], float] = time.monotonic,
        monitor_interval: float = 2.0,
        startup_timeout_seconds: float = 30.0,
    ) -> None:
        """Inject all operating-system boundaries and bounded monitor timing."""
        if not 2 <= monitor_interval <= 5 or not 1 <= startup_timeout_seconds <= 60:
            raise ValueError("monitor_interval must be between 2 and 5 seconds.")
        self._discover_outputs = discover_outputs
        self._route_manager = route_manager
        self._gate = containment_gate
        self._supervisor_factory = supervisor_factory
        self._read_default_sink = read_default_sink
        self._verify_session_scope = verify_session_scope
        self._display_password = display_password
        self._password_factory = password_factory
        self._clock = clock
        self._monitor_interval = monitor_interval
        self._startup_timeout_seconds = startup_timeout_seconds

    def run(
        self,
        left_name: str,
        right_name: str,
        mode: RouteMode = RouteMode.MONO,
        latency_ms: int = 300,
        duration_seconds: float = 60.0,
        cancelled: Callable[[], bool] = lambda: False,
    ) -> DiagnosticReport:
        """Run one exact-name L/R trial and clean only its owned route."""
        self._validate_parameters(left_name, right_name, mode, latency_ms, duration_seconds)
        if cancelled():
            return DiagnosticReport((), "cancelled", None, False, False, True)
        self._verify_session_scope()
        if not self._gate.verified():
            raise PhysicalDiagnosticError("Fresh network containment is not verified.")
        self._validate_a2dp_targets(left_name, right_name)
        default_before = self._read_default_sink()
        if cancelled():
            return DiagnosticReport((), "cancelled", None, False, True, True)
        started = self._route_manager.start(mode, left_name, right_name)
        expected_started = BridgeTarget(started.handle.value, started.sink_name, mode.value)
        diagnostics = PcmStreamDiagnostics(clock=self._clock)
        target = expected_started
        stop_event = threading.Event()
        worker: threading.Thread | None = None
        try:
            target = self._route_manager.bridge_target()
            if target != expected_started:
                raise PhysicalDiagnosticError(
                    "Started route ownership did not match the session target."
                )
            password = self._password_factory()
            if not isinstance(password, str) or not 12 <= len(password) <= 128:
                raise PhysicalDiagnosticError("Generated diagnostic password is invalid.")
            self._display_password(password)
            samples: list[DiagnosticSample] = []
            receiver_error: str | None = None
            supervisor_cancelled = False
            worker_started = time.monotonic()
            last_snapshot: PcmDiagnosticsSnapshot | None = None

            def target_provider() -> BridgeTarget:
                """Revalidate the exact session target before each supervisor check."""
                current = self._route_manager.bridge_target()
                if current != target:
                    raise PhysicalDiagnosticError(
                        "Route session target changed during diagnostics."
                    )
                return current

            def add_sample() -> PcmDiagnosticsSnapshot:
                """Append one bounded numeric sample and return its aggregate snapshot."""
                nonlocal last_snapshot
                snapshot = diagnostics.snapshot()
                previous_input = last_snapshot.input_bytes if last_snapshot else 0
                previous_output = last_snapshot.output_bytes if last_snapshot else 0
                samples.append(
                    DiagnosticSample(
                        time.monotonic() - worker_started,
                        snapshot,
                        snapshot.input_bytes - previous_input,
                        snapshot.output_bytes - previous_output,
                    )
                )
                last_snapshot = snapshot
                return snapshot

            supervisor = self._supervisor_factory(
                target_provider, diagnostics, latency_ms, password, self._gate
            )

            def run_supervisor() -> None:
                """Run the foreground supervisor while the monitor samples metrics."""
                nonlocal receiver_error, supervisor_cancelled
                try:
                    supervisor.run(lambda: stop_event.is_set() or cancelled())
                except AirPlaySupervisorCancelled:
                    if stop_event.is_set() or cancelled():
                        supervisor_cancelled = True
                    else:
                        receiver_error = "AirPlaySupervisorCancelled"
                except Exception as error:
                    receiver_error = type(error).__name__

            worker = threading.Thread(target=run_supervisor, name="airplay-diagnostic")
            worker.start()
            capture_deadline: float | None = None
            startup_deadline = worker_started + self._startup_timeout_seconds
            hard_deadline = startup_deadline + duration_seconds
            capture_window_completed = False
            while worker.is_alive() and not cancelled():
                now = time.monotonic()
                deadline = min(
                    hard_deadline,
                    capture_deadline if capture_deadline is not None else startup_deadline,
                )
                remaining = deadline - now
                if remaining <= 0:
                    capture_window_completed = capture_deadline is not None
                    break
                stop_event.wait(min(self._monitor_interval, remaining))
                snapshot = add_sample()
                if snapshot.input_bytes > 0 and capture_deadline is None:
                    capture_deadline = time.monotonic() + duration_seconds
            cancelled_by_user = cancelled()
            stop_event.set()
            worker.join(timeout=5.0)
            if worker.is_alive():
                raise PhysicalDiagnosticError("Diagnostic supervisor did not stop safely.")
            add_sample()
        finally:
            stop_event.set()
            if worker is not None and worker.is_alive():
                worker.join(timeout=5.0)
            if worker is None or not worker.is_alive():
                self._route_manager.stop_owned(expected_started)
            else:
                raise PhysicalDiagnosticError(
                    "Supervisor did not stop; external process cleanup is required "
                    "before guard removal."
                )
        default_after = self._read_default_sink()
        if default_before != default_after:
            raise PhysicalDiagnosticError("Default sink changed during the owned diagnostic.")
        final_snapshot = last_snapshot or diagnostics.snapshot()
        status = (
            "failed"
            if receiver_error
            else "cancelled"
            if cancelled_by_user
            else "no_audio"
            if final_snapshot.input_bytes == 0
            else "failed"
            if final_snapshot.output_bytes == 0
            else "completed"
            if capture_window_completed
            else "ended_early"
        )
        return DiagnosticReport(
            tuple(samples),
            status,
            receiver_error,
            final_snapshot.input_bytes > 0,
            True,
            receiver_error is None,
        )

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
        left_name: str,
        right_name: str,
        mode: RouteMode,
        latency_ms: int,
        duration_seconds: float,
    ) -> None:
        """Reject unsafe duration, latency, and empty display-name parameters."""
        if not left_name or not right_name or left_name == right_name:
            raise PhysicalDiagnosticError("Two distinct display names are required.")
        try:
            mode = RouteMode(mode)
        except (TypeError, ValueError) as error:
            raise PhysicalDiagnosticError("Diagnostic mode must be mono or lr.") from error
        if type(latency_ms) is not int or latency_ms not in {300, 500, 750, 1000}:
            raise PhysicalDiagnosticError("Diagnostic latency must be 300, 500, 750, or 1000 ms.")
        if type(duration_seconds) not in {int, float} or not 1 <= duration_seconds <= 600:
            raise PhysicalDiagnosticError("Diagnostic duration must be between 1 and 600 seconds.")


def main(argv: Sequence[str] | None = None) -> int:
    """Expose only a dry-run protocol entry point; live dependencies must be injected."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--left", required=True, help="Exact left A2DP display name")
    parser.add_argument("--right", required=True, help="Exact right A2DP display name")
    parser.add_argument("--mode", choices=("mono", "lr"), default="mono")
    parser.add_argument("--latency-ms", type=int, choices=(300, 500, 750, 1000), default=300)
    parser.add_argument("--duration-seconds", type=float, default=60.0)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    if not args.dry_run:
        parser.error(
            "Live execution requires injected gate, route, supervisor, and "
            "default-reader dependencies."
        )
    try:
        mode = RouteMode(args.mode)
        PhysicalDiagnosticRunner._validate_parameters(
            args.left, args.right, mode, args.latency_ms, args.duration_seconds
        )
    except PhysicalDiagnosticError as error:
        parser.error(str(error))
    print(
        f"dry-run: parameters validated; devices not inspected; latency={args.latency_ms}ms; "
        f"mode={args.mode}; nominal-duration={args.duration_seconds:g}s; "
        "no receiver or audio started"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
