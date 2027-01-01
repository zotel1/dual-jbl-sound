"""Hermetic tests for the unprivileged physical diagnostic harness."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass

import pytest

from dual_jbl_sound.airplay_supervisor_types import AirPlaySupervisorCancelled
from dual_jbl_sound.domain import AudioOutput, RouteHandle, RouteMode
from dual_jbl_sound.pcm_bridge import BridgeTarget
from dual_jbl_sound.pcm_diagnostics import PcmDiagnosticsSnapshot
from dual_jbl_sound.route_session import RouteSessionError, StartedRoute
from tools.airplay_physical_diagnostics import (
    DiagnosticReport,
    PhysicalDiagnosticError,
    PhysicalDiagnosticRunner,
    main,
)


@dataclass
class FakeGate:
    """Return one injected containment result without touching the host."""

    allowed: bool = True
    calls: int = 0

    def verified(self) -> bool:
        """Record and return the configured gate result."""
        self.calls += 1
        return self.allowed


@dataclass
class FakeRouteManager:
    """Record the one route lifecycle owned by the harness."""

    starts: list[tuple[RouteMode, str, str]]
    target: BridgeTarget = BridgeTarget("owned", "owned_sink", "mono")
    stops: int = 0

    def start(self, mode: RouteMode, first_query: str, second_query: str):
        """Return one deterministic owned route."""
        self.starts.append((mode, first_query, second_query))
        self.target = BridgeTarget("owned", "owned_sink", mode.value)
        return StartedRoute(RouteHandle("owned"), "owned_sink")

    def bridge_target(self) -> BridgeTarget:
        """Return the currently owned exact target."""
        return self.target

    def stop_owned(self, expected: BridgeTarget) -> object:
        """Record cleanup only when the expected target still owns the session."""
        if expected != self.target:
            raise RouteSessionError("Route session ownership changed; refusing owned cleanup.")
        self.stops += 1
        return None


class FakeSupervisor:
    """Stop promptly when the runner cancels the foreground trial."""

    def run(self, cancelled=lambda: False) -> None:
        """Wait for cancellation without spawning a receiver or writing audio."""
        while not cancelled():
            time.sleep(0.001)
        raise AirPlaySupervisorCancelled("cancelled")


class InstantSupervisor:
    """Exit without PCM to exercise the no-audio report path."""

    def run(self, cancelled=lambda: False) -> None:
        """Return immediately without producing or consuming audio."""
        del cancelled


class FailingSupervisor:
    """Raise an unexpected failure to verify it is not classified as cancellation."""

    def run(self, cancelled=lambda: False) -> None:
        """Raise one generic failure without spawning a receiver."""
        del cancelled
        raise RuntimeError("unexpected supervisor failure")


class PostStartCancellationSupervisor:
    """Request cancellation only after the route and receiver worker exist."""

    def __init__(self, cancelled_event: threading.Event) -> None:
        """Store the event that represents the user's post-start cancellation."""
        self._cancelled_event = cancelled_event

    def run(self, cancelled=lambda: False) -> None:
        """Wait for the monitor to observe the explicit cancellation request."""
        self._cancelled_event.set()
        while not cancelled():
            time.sleep(0.001)
        raise AirPlaySupervisorCancelled("cancelled")


class UnexpectedCancellationSupervisor:
    """Raise a cancellation exception without a user or monitor request."""

    def run(self, cancelled=lambda: False) -> None:
        """Raise an unplanned cancellation immediately."""
        del cancelled
        raise AirPlaySupervisorCancelled("unexpected cancellation")


class EarlyOutputSupervisor:
    """Produce a short output burst and exit before the capture deadline."""

    def __init__(self, diagnostics) -> None:
        """Store the injected aggregate collector."""
        self._diagnostics = diagnostics

    def run(self, cancelled=lambda: False) -> None:
        """Record a complete short burst without waiting for cancellation."""
        del cancelled
        self._diagnostics.record_input(4, 0.0)
        self._diagnostics.record_output(4, 0.0)


class TargetCheckingSupervisor(FakeSupervisor):
    """Recheck the target once to simulate a supervisor health callback."""

    def __init__(self, target_provider) -> None:
        """Store the injected exact-target provider."""
        self._target_provider = target_provider

    def run(self, cancelled=lambda: False) -> None:
        """Fail safely when the session target has been replaced."""
        self._target_provider()
        super().run(cancelled)


def _outputs() -> tuple[AudioOutput, ...]:
    """Build two sanitized confirmed-A2DP outputs."""
    metadata = {"device.api": "bluez5", "api.bluez5.profile": "a2dp-sink"}
    return (
        AudioOutput("opaque-a", "Left headset", metadata),
        AudioOutput("opaque-b", "Right headset", metadata),
    )


def _runner(gate: FakeGate, manager: FakeRouteManager, supervisor_factory):
    """Build a runner with deterministic virtual dependencies."""
    return PhysicalDiagnosticRunner(
        discover_outputs=_outputs,
        route_manager=manager,
        containment_gate=gate,
        supervisor_factory=supervisor_factory,
        read_default_sink=lambda: "default",
        verify_session_scope=lambda: None,
        display_password=lambda _: None,
        monitor_interval=2,
    )


def test_dry_run_is_the_only_cli_entrypoint_without_injected_dependencies(capsys):
    """Refuse live CLI execution rather than offering a containment bypass."""
    assert main(["--left", "Left headset", "--right", "Right headset", "--dry-run"]) == 0
    assert "no receiver or audio started" in capsys.readouterr().out


def test_dry_run_validates_parameters_without_inspecting_devices(capsys):
    """Validate the protocol while keeping dry-run independent of hardware."""
    assert main(["--left", "A", "--right", "B", "--dry-run"]) == 0
    output = capsys.readouterr().out
    assert "parameters validated; devices not inspected" in output


def test_dry_run_accepts_750_ms_latency(capsys):
    """Accept 750 ms only as an explicit diagnostic stream setting."""
    assert main(["--left", "A", "--right", "B", "--latency-ms", "750", "--dry-run"]) == 0
    assert "latency=750ms" in capsys.readouterr().out


def test_dry_run_accepts_1000_ms_latency(capsys):
    """Accept the explicitly requested 1000 ms diagnostic setting."""
    assert main(["--left", "A", "--right", "B", "--latency-ms", "1000", "--dry-run"]) == 0
    assert "latency=1000ms" in capsys.readouterr().out


def test_dry_run_rejects_invalid_duration_before_any_device_access():
    """Reject invalid dry-run parameters through the CLI parser."""
    with pytest.raises(SystemExit) as error:
        main(["--left", "A", "--right", "B", "--duration-seconds", "0", "--dry-run"])
    assert error.value.code == 2


def test_gate_failure_prevents_discovery_and_route_start():
    """Fail closed before discovery or route mutation when containment is stale."""
    gate = FakeGate(False)
    manager = FakeRouteManager([])
    runner = _runner(gate, manager, lambda *_: FakeSupervisor())

    with pytest.raises(PhysicalDiagnosticError, match="containment"):
        runner.run("Left headset", "Right headset", duration_seconds=1)

    assert gate.calls == 1
    assert manager.starts == []


def test_pre_start_cancellation_has_no_mutation_and_no_default_claim():
    """Cancel before containment or discovery without creating a route."""
    gate = FakeGate()
    manager = FakeRouteManager([])
    report = _runner(gate, manager, lambda *_: FakeSupervisor()).run(
        "Left headset", "Right headset", cancelled=lambda: True
    )
    assert report.status == "cancelled"
    assert report.default_preserved is False
    assert report.cleanup_succeeded is True
    assert gate.calls == 0
    assert manager.starts == []


def test_exact_names_and_a2dp_are_required():
    """Reject identity queries or non-A2DP metadata before starting a route."""
    gate = FakeGate()
    manager = FakeRouteManager([])
    runner = _runner(gate, manager, lambda *_: FakeSupervisor())

    with pytest.raises(PhysicalDiagnosticError, match="selection"):
        runner.run("opaque-a", "Right headset", duration_seconds=1)

    def non_a2dp_outputs():
        """Return a selected output with a non-A2DP profile."""
        outputs = list(_outputs())
        outputs[1] = AudioOutput("opaque-b", "Right headset", {"device.api": "bluez5"})
        return tuple(outputs)

    runner = PhysicalDiagnosticRunner(
        non_a2dp_outputs,
        manager,
        gate,
        lambda *_: FakeSupervisor(),
        lambda: "default",
        lambda: None,
    )
    with pytest.raises(PhysicalDiagnosticError, match="A2DP"):
        runner.run("Left headset", "Right headset", duration_seconds=1)


def test_owned_route_is_stopped_and_only_numeric_snapshots_are_returned():
    """Use the injected supervisor and clean the owned route after cancellation."""
    gate = FakeGate()
    manager = FakeRouteManager([])
    cancelled_event = threading.Event()
    seen: list[tuple[object, int]] = []

    def factory(target_provider, diagnostics, latency_ms, password, gate):
        """Record the exact owned target and requested stream latency."""
        del diagnostics, password, gate
        seen.append((target_provider(), latency_ms))
        return PostStartCancellationSupervisor(cancelled_event)

    report = _runner(gate, manager, factory).run(
        "Left headset",
        "Right headset",
        latency_ms=500,
        duration_seconds=1,
        cancelled=cancelled_event.is_set,
    )

    assert manager.starts == [(RouteMode.MONO, "Left headset", "Right headset")]
    assert manager.stops == 1
    assert seen[0][1] == 500
    assert isinstance(report, DiagnosticReport)
    assert report.default_preserved is True
    assert report.status == "cancelled"
    assert all(isinstance(item.snapshot, PcmDiagnosticsSnapshot) for item in report.samples)


def test_explicit_750_ms_latency_reaches_supervisor_factory():
    """Pass the supported 750 ms stream latency without changing the default."""
    gate = FakeGate()
    manager = FakeRouteManager([])
    cancelled_event = threading.Event()
    seen: list[int] = []

    def factory(target_provider, diagnostics, latency_ms, password, containment_gate):
        """Record the requested latency and cancel the fake session."""
        del target_provider, diagnostics, password, containment_gate
        seen.append(latency_ms)
        return PostStartCancellationSupervisor(cancelled_event)

    report = _runner(gate, manager, factory).run(
        "Left headset",
        "Right headset",
        latency_ms=750,
        duration_seconds=1,
        cancelled=cancelled_event.is_set,
    )

    assert report.status == "cancelled"
    assert seen == [750]


def test_replaced_route_is_not_stopped_by_the_old_harness_owner():
    """Refuse cleanup when the session target changes during a supervisor check."""
    gate = FakeGate()
    manager = FakeRouteManager([])

    def factory(target_provider, diagnostics, latency_ms, password, containment_gate):
        """Replace the fake session after the initial target capture."""
        del diagnostics, latency_ms, password, containment_gate
        original = target_provider()
        manager.target = BridgeTarget("replacement", "replacement_sink", original.mode)
        return TargetCheckingSupervisor(target_provider)

    with pytest.raises(RouteSessionError, match="ownership changed"):
        _runner(gate, manager, factory).run("Left headset", "Right headset")

    assert manager.stops == 0


def test_startup_timeout_reports_no_audio_and_cleans_owned_route():
    """Bound the initial wait separately from the requested capture duration."""
    gate = FakeGate()
    manager = FakeRouteManager([])
    runner = PhysicalDiagnosticRunner(
        _outputs,
        manager,
        gate,
        lambda *_: FakeSupervisor(),
        lambda: "default",
        lambda: None,
        display_password=lambda _: None,
        monitor_interval=2,
        startup_timeout_seconds=1,
    )
    report = runner.run("Left headset", "Right headset", duration_seconds=60)
    assert report.status == "no_audio"
    assert manager.stops == 1


def test_unexpected_supervisor_error_is_failed_not_cancelled():
    """Do not hide a generic supervisor failure as a planned cancellation."""
    gate = FakeGate()
    manager = FakeRouteManager([])
    report = _runner(gate, manager, lambda *_: FailingSupervisor()).run(
        "Left headset", "Right headset", duration_seconds=1
    )
    assert report.status == "failed"
    assert report.receiver_error == "RuntimeError"
    assert report.cleanup_succeeded is False
    assert manager.stops == 1


def test_unexpected_cancellation_exception_is_failed():
    """Treat an unrequested cancellation exception as a supervisor failure."""
    gate = FakeGate()
    manager = FakeRouteManager([])
    report = _runner(gate, manager, lambda *_: UnexpectedCancellationSupervisor()).run(
        "Left headset", "Right headset", duration_seconds=1
    )
    assert report.status == "failed"
    assert report.receiver_error == "AirPlaySupervisorCancelled"
    assert report.cleanup_succeeded is False


def test_audio_ending_before_capture_deadline_is_not_reported_completed():
    """Distinguish an early receiver EOF from a full-duration completion."""
    gate = FakeGate()
    manager = FakeRouteManager([])

    def factory(target_provider, diagnostics, latency_ms, password, containment_gate):
        """Build a short-lived output producer for the early-EOF case."""
        del target_provider, latency_ms, password, containment_gate
        return EarlyOutputSupervisor(diagnostics)

    report = _runner(gate, manager, factory).run(
        "Left headset", "Right headset", duration_seconds=60
    )
    assert report.status == "ended_early"
    assert report.audio_observed is True
    assert report.cleanup_succeeded is True


def test_bridge_target_failure_still_cleans_the_started_route():
    """Clean the exact started route even when target inspection fails immediately."""

    class BrokenTargetManager(FakeRouteManager):
        """Raise during the first target inspection after route creation."""

        def bridge_target(self) -> BridgeTarget:
            """Simulate a failed session target read."""
            raise RuntimeError("target inspection failed")

    manager = BrokenTargetManager([])
    with pytest.raises(RuntimeError, match="target inspection"):
        _runner(FakeGate(), manager, lambda *_: FakeSupervisor()).run(
            "Left headset", "Right headset"
        )
    assert manager.stops == 1
