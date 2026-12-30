from __future__ import annotations

from dataclasses import dataclass, field

import pytest

from dual_jbl_sound.application import (
    AudioEngineService,
    OutputDiscoveryError,
    RouteLifecycleError,
)
from dual_jbl_sound.domain import (
    AudioOutput,
    InvalidRouteError,
    RouteHandle,
    RouteMode,
    RouteRequest,
    RouteStatus,
)
from dual_jbl_sound.ports import AudioAdapterError
from dual_jbl_sound.targets import TargetSelectionError, select_targets


def _output(identity: str, name: str | None = None) -> AudioOutput:
    """Build a deterministic output for contract tests."""
    return AudioOutput(identity=identity, name=name or identity)


@dataclass
class FakeAudioAdapter:
    """Record adapter calls and expose deterministic lifecycle outcomes."""

    outputs: tuple[AudioOutput, ...]
    handle: RouteHandle = field(default_factory=lambda: RouteHandle("fake-route"))
    status: RouteStatus = RouteStatus.ACTIVE
    discover_error: Exception | None = None
    start_error: Exception | None = None
    status_error: Exception | None = None
    stop_error: Exception | None = None
    started_requests: list[RouteRequest] = field(default_factory=list)
    stopped_handles: list[RouteHandle] = field(default_factory=list)

    def discover_outputs(self) -> tuple[AudioOutput, ...]:
        """Return the configured output snapshot or raise its failure."""
        if self.discover_error:
            raise self.discover_error
        return self.outputs

    def start_route(self, request: RouteRequest) -> RouteHandle:
        """Record a start request or raise the configured failure."""
        if self.start_error:
            raise self.start_error
        self.started_requests.append(request)
        return self.handle

    def get_route_status(self, handle: RouteHandle) -> RouteStatus:
        """Return the configured status or raise the configured failure."""
        if self.status_error:
            raise self.status_error
        assert handle == self.handle
        return self.status

    def stop_route(self, handle: RouteHandle) -> None:
        """Record a stop request or raise the configured failure."""
        if self.stop_error:
            raise self.stop_error
        self.stopped_handles.append(handle)


def test_route_request_accepts_mono_and_lr_modes():
    """Allow enum values and valid strings for both planned routing modes."""
    first = _output("one")
    second = _output("two")

    assert RouteRequest((first, second), RouteMode.MONO).mode is RouteMode.MONO
    assert RouteRequest((first, second), "lr").mode is RouteMode.LR


@pytest.mark.parametrize(
    "destinations",
    [
        (),
        (_output("one"),),
        (_output("one"), _output("one")),
    ],
)
def test_route_request_rejects_invalid_destinations(destinations):
    """Reject wrong counts and duplicated output identities."""
    with pytest.raises(InvalidRouteError):
        RouteRequest(destinations, RouteMode.MONO)


def test_route_request_rejects_unknown_mode_before_adapter_use():
    """Reject unsupported mode strings with a typed domain error."""
    with pytest.raises(InvalidRouteError, match="Unsupported route mode"):
        RouteRequest((_output("one"), _output("two")), "bogus")


def test_route_request_freezes_mutable_destinations():
    """Prevent caller mutations from changing an already validated plan."""
    destinations = [_output("one"), _output("two")]
    request = RouteRequest(destinations, RouteMode.MONO)

    destinations.pop()

    assert request.destinations == (destinations[0], _output("two"))


def test_target_selection_supports_domain_outputs():
    """Reuse exact and substring selection for domain output models."""
    outputs = (_output("one", "bluez-one"), _output("two", "bluez-two"))

    first, second = select_targets(outputs, "bluez-one", "two")

    assert (first.identity, second.identity) == ("one", "two")


def test_target_selection_preserves_sinks_keyword():
    """Keep the legacy public keyword name for callers and CLI adapters."""
    outputs = (_output("one"), _output("two"))

    first, second = select_targets(sinks=outputs, left_query="one", right_query="two")

    assert (first.identity, second.identity) == ("one", "two")


def test_target_selection_rejects_empty_query_and_duplicate_exact_name():
    """Reject empty queries and duplicate exact names as ambiguous."""
    outputs = (_output("one", "same"), _output("two", "same"))

    with pytest.raises(TargetSelectionError, match="must not be empty"):
        select_targets(outputs, "", "two")
    with pytest.raises(TargetSelectionError, match="ambiguous"):
        select_targets(outputs, "same", "two")


def test_service_resolves_before_start_and_passes_validated_request():
    """Resolve both queries before delegating a valid route request."""
    adapter = FakeAudioAdapter((_output("one", "first"), _output("two", "second")))
    service = AudioEngineService(adapter)

    handle = service.start_route(RouteMode.MONO, "first", "second")

    assert handle == adapter.handle
    assert adapter.started_requests == [
        RouteRequest((adapter.outputs[0], adapter.outputs[1]), RouteMode.MONO)
    ]


def test_service_does_not_call_adapter_when_selection_fails():
    """Keep adapter state unchanged when target validation fails."""
    adapter = FakeAudioAdapter((_output("one", "first"), _output("two", "second")))
    service = AudioEngineService(adapter)

    with pytest.raises(TargetSelectionError):
        service.start_route(RouteMode.LR, "missing", "second")

    assert adapter.started_requests == []


@pytest.mark.parametrize("method", ["start_route", "route_status", "stop_route"])
def test_service_wraps_lifecycle_failures(method):
    """Expose lifecycle failures without returning simulated success."""
    adapter = FakeAudioAdapter(
        (_output("one"), _output("two")),
        start_error=AudioAdapterError("start failed"),
        status_error=AudioAdapterError("status failed"),
        stop_error=AudioAdapterError("stop failed"),
    )
    service = AudioEngineService(adapter)
    handle = adapter.handle

    with pytest.raises(RouteLifecycleError):
        if method == "start_route":
            service.start_route(RouteMode.MONO, "one", "two")
        elif method == "route_status":
            service.route_status(handle)
        else:
            service.stop_route(handle)

    assert adapter.started_requests == []
    assert adapter.stopped_handles == []


def test_service_reports_adapter_status_and_stopped_transition():
    """Return active or stopped only from the adapter lifecycle contract."""
    adapter = FakeAudioAdapter((_output("one"), _output("two")))
    service = AudioEngineService(adapter)

    assert service.route_status(adapter.handle) is RouteStatus.ACTIVE
    assert service.stop_route(adapter.handle) is RouteStatus.STOPPED
    assert adapter.stopped_handles == [adapter.handle]

def test_service_preserves_failed_status_from_adapter():
    """Expose an adapter-reported failure instead of treating it as active."""
    adapter = FakeAudioAdapter(
        (_output("one"), _output("two")),
        status=RouteStatus.FAILED,
    )
    service = AudioEngineService(adapter)

    assert service.route_status(adapter.handle) is RouteStatus.FAILED


def test_service_wraps_discovery_failure_without_starting():
    """Expose typed discovery failure and never call start after discovery fails."""
    adapter = FakeAudioAdapter(
        (_output("one"), _output("two")),
        discover_error=AudioAdapterError("discovery failed"),
    )
    service = AudioEngineService(adapter)

    with pytest.raises(OutputDiscoveryError, match="Could not discover"):
        service.start_route(RouteMode.MONO, "one", "two")

    assert adapter.started_requests == []
