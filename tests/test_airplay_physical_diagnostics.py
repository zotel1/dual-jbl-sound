"""Hermetic tests for the unprivileged physical diagnostic harness."""

from __future__ import annotations

from dataclasses import dataclass

import pytest

from dual_jbl_sound.domain import AudioOutput, RouteHandle, RouteMode
from dual_jbl_sound.pcm_diagnostics import PcmDiagnosticsSnapshot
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
    stops: int = 0

    def start(self, mode: RouteMode, first_query: str, second_query: str):
        """Return one deterministic owned route."""
        self.starts.append((mode, first_query, second_query))
        return type("Started", (), {"handle": RouteHandle("owned"), "sink_name": "owned_sink"})()

    def stop(self) -> object:
        """Record route cleanup."""
        self.stops += 1
        return None


class FakeSupervisor:
    """Stop promptly when the runner cancels the foreground trial."""

    def run(self, cancelled=lambda: False) -> None:
        """Wait for cancellation without spawning a receiver or writing audio."""
        while not cancelled():
            continue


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
        display_password=lambda _: None,
        monitor_interval=2,
    )


def test_dry_run_is_the_only_cli_entrypoint_without_injected_dependencies(capsys):
    """Refuse live CLI execution rather than offering a containment bypass."""
    assert main(["--left", "Left headset", "--right", "Right headset", "--dry-run"]) == 0
    assert "no receiver or audio started" in capsys.readouterr().out


def test_gate_failure_prevents_discovery_and_route_start():
    """Fail closed before discovery or route mutation when containment is stale."""
    gate = FakeGate(False)
    manager = FakeRouteManager([])
    runner = _runner(gate, manager, lambda *_: FakeSupervisor())

    with pytest.raises(PhysicalDiagnosticError, match="containment"):
        runner.run("Left headset", "Right headset", duration_seconds=1)

    assert gate.calls == 1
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
    )
    with pytest.raises(PhysicalDiagnosticError, match="A2DP"):
        runner.run("Left headset", "Right headset", duration_seconds=1)


def test_owned_route_is_stopped_and_only_numeric_snapshots_are_returned():
    """Use the injected supervisor and clean the owned route after cancellation."""
    gate = FakeGate()
    manager = FakeRouteManager([])
    seen: list[tuple[object, int]] = []

    def factory(target_provider, diagnostics, latency_ms, password):
        """Record the exact owned target and requested stream latency."""
        del diagnostics, password
        seen.append((target_provider(), latency_ms))
        return FakeSupervisor()

    report = _runner(gate, manager, factory).run(
        "Left headset", "Right headset", latency_ms=500, duration_seconds=1
    )

    assert manager.starts == [(RouteMode.LR, "Left headset", "Right headset")]
    assert manager.stops == 1
    assert seen[0][1] == 500
    assert isinstance(report, DiagnosticReport)
    assert report.default_preserved is True
    assert all(isinstance(item, PcmDiagnosticsSnapshot) for item in report.snapshots)
