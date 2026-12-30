"""Safety-focused tests for the owned PipeWire route lifecycle."""

from __future__ import annotations

import json
import subprocess
from typing import Any

import pytest

from dual_jbl_sound.domain import AudioOutput, RouteMode, RouteRequest
from dual_jbl_sound.pipewire_adapter import PipeWireAudioAdapter
from dual_jbl_sound.ports import AudioAdapterError


def _sinks() -> list[dict[str, Any]]:
    """Build two A2DP sinks and one local sink for lifecycle tests."""
    return [
        {
            "name": "one",
            "description": "One",
            "properties": {"device.api": "bluez5", "api.bluez5.profile": "a2dp-sink"},
        },
        {
            "name": "two",
            "description": "Two",
            "properties": {"device.api": "bluez5", "api.bluez5.profile": "a2dp-sink"},
        },
        {"name": "local", "description": "Local"},
    ]


def _request() -> RouteRequest:
    """Build a valid two-destination mono request."""
    return RouteRequest(
        (
            AudioOutput("one", "One", {"device.api": "bluez5", "api.bluez5.profile": "a2dp-sink"}),
            AudioOutput("two", "Two", {"device.api": "bluez5", "api.bluez5.profile": "a2dp-sink"}),
        ),
        RouteMode.MONO,
    )


class SafetyRunner:
    """Simulate pactl with configurable module columns and delayed defaults."""

    def __init__(self, *, four_columns: bool = False, late_default: str | None = None) -> None:
        """Initialize fake pactl state."""
        self.sinks = _sinks()
        self.modules: dict[int, tuple[str, str]] = {}
        self.calls: list[list[str]] = []
        self.four_columns = four_columns
        self.late_default = late_default
        self.current_default = "local"

    def __call__(self, args: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        """Execute a supported fake pactl command."""
        del kwargs
        self.calls.append(args)
        if args == ["pactl", "-f", "json", "list", "sinks"]:
            if self.late_default and any(s["name"] == "dual_jbl_sound_test" for s in self.sinks):
                self.current_default = self.late_default
            return self._result(args, json.dumps(self.sinks))
        if args == ["pactl", "get-default-sink"]:
            return self._result(args, f"{self.current_default}\n")
        if args == ["pactl", "list", "short", "modules"]:
            lines = []
            for module_id, (name, arguments) in self.modules.items():
                column = (
                    f"{module_id}\t{name}\t{arguments}\t"
                    if self.four_columns
                    else f"{module_id}\t{name}\t{arguments}"
                )
                lines.append(column)
            lines.append("metadata\tauxiliary line")
            return self._result(args, "\n".join(lines))
        if args[:3] == ["pactl", "load-module", "module-combine-sink"]:
            arguments = " ".join(args[3:])
            self.modules[41] = ("module-combine-sink", arguments)
            sink_name = next(
                item.split("=", 1)[1] for item in args[3:] if item.startswith("sink_name=")
            )
            self.sinks.append({"name": sink_name, "description": "Dual", "properties": {}})
            return self._result(args, "41\n")
        if args[:2] == ["pactl", "unload-module"]:
            module_id = int(args[2])
            arguments = self.modules.pop(module_id, ("", ""))[1]
            sink_name = next(
                (
                    item.split("=", 1)[1]
                    for item in arguments.split()
                    if item.startswith("sink_name=")
                ),
                None,
            )
            self.sinks[:] = [sink for sink in self.sinks if sink["name"] != sink_name]
            return self._result(args)
        raise AssertionError(f"Unexpected command: {args}")

    @staticmethod
    def _result(args: list[str], stdout: str = "") -> subprocess.CompletedProcess[str]:
        """Build a successful text process result."""
        return subprocess.CompletedProcess(args, 0, stdout, "")


def _adapter(runner: SafetyRunner, **kwargs: Any) -> PipeWireAudioAdapter:
    """Create an adapter with deterministic names and no real sleep."""
    settings = {
        "poll_attempts": 2,
        "poll_interval_seconds": 0.05,
    }
    settings.update(kwargs)
    return PipeWireAudioAdapter(
        runner=runner,
        name_factory=lambda: "test",
        sleeper=lambda _: None,
        **settings,
    )


def test_real_four_column_module_listing_supports_full_lifecycle():
    """Handle the real pactl row with arguments in column three and empty usage."""
    runner = SafetyRunner(four_columns=True)
    adapter = _adapter(runner)

    handle = adapter.start_route(_request())

    assert adapter.get_route_sink_name(handle) == "dual_jbl_sound_test"
    adapter.stop_route(handle)
    assert not runner.modules
    assert not any(sink["name"] == "dual_jbl_sound_test" for sink in runner.sinks)


def test_default_change_after_materialization_rolls_back():
    """Reject and clean a route when materialization changes the default later."""
    runner = SafetyRunner(late_default="other")
    adapter = _adapter(runner)

    with pytest.raises(AudioAdapterError, match="default sink changed"):
        adapter.start_route(_request())

    assert not runner.modules
    assert not any(sink["name"] == "dual_jbl_sound_test" for sink in runner.sinks)


def test_ambiguous_generated_sink_is_not_unloaded():
    """Refuse cleanup when the generated sink lacks exact owned module arguments."""
    runner = SafetyRunner()
    sink_name = "dual_jbl_sound_ambiguous"
    runner.sinks.append({"name": sink_name, "description": "Ambiguous", "properties": {}})
    runner.modules[99] = (
        "module-combine-sink",
        f"sink_name={sink_name} sinks=other,other channels=2",
    )
    adapter = _adapter(runner)

    error = adapter._reconcile_partial_route(sink_name, ("one", "two"))

    assert error is not None
    assert sink_name in str(error)
    assert not any(call[:2] == ["pactl", "unload-module"] for call in runner.calls)


@pytest.mark.parametrize("attempts", [0, -1, 21])
def test_poll_attempts_are_bounded(attempts: int):
    """Reject polling attempt counts outside the finite safety bound."""
    with pytest.raises(ValueError, match="bounded"):
        _adapter(SafetyRunner(), poll_attempts=attempts)


@pytest.mark.parametrize("interval", [float("nan"), float("inf"), -float("inf"), 1.01])
def test_poll_interval_is_finite_and_bounded(interval: float):
    """Reject non-finite or excessive polling intervals."""
    with pytest.raises(ValueError, match="bounded"):
        _adapter(SafetyRunner(), poll_interval_seconds=interval)
