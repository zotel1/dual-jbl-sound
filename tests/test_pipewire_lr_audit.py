"""Focused L/R lifecycle regression tests."""

import pytest

from dual_jbl_sound.domain import DelayMilliseconds, RouteMode, RouteStatus
from dual_jbl_sound.ports import AudioAdapterError
from tests.test_pipewire_dual_route import StatefulRunner, _adapter, _request, _sinks


def test_lr_route_materializes_and_stops():
    """Create and remove the channel-isolated L/R module graph."""
    runner = StatefulRunner(_sinks())
    adapter = _adapter(runner)
    handle = adapter.start_route(_request(RouteMode.LR))
    assert adapter.get_route_status(handle) is RouteStatus.ACTIVE
    loaded = [call for call in runner.calls if call[1:2] == ["load-module"]]
    assert [call[2] for call in loaded] == [
        "module-null-sink", "module-loopback", "module-loopback"
    ]
    assert any("source_output_properties=\"audio.position=[FL]" in item for item in loaded[1])
    assert any("source_output_properties=\"audio.position=[FR]" in item for item in loaded[2])
    assert not any(call[1] in {"set-default-sink", "move-sink-input", "set-sink-volume"}
                   for call in runner.calls if len(call) > 1)
    adapter.stop_route(handle)
    assert adapter.get_route_status(handle) is RouteStatus.STOPPED
def test_destination_disappearing_before_start_blocks_load():
    """Revalidate both identities immediately before loading the module."""
    runner = StatefulRunner([_sinks()[0], _sinks()[2]])
    adapter = _adapter(runner)
    with pytest.raises(AudioAdapterError, match="no longer available"):
        adapter.start_route(_request())
    assert not any(call[1] == "load-module" for call in runner.calls)
def test_lr_status_fails_when_a_loopback_stream_target_disappears():
    """Never report ACTIVE when the observed endpoint streams are absent."""
    runner = StatefulRunner(_sinks())
    adapter = _adapter(runner)
    handle = adapter.start_route(_request(RouteMode.LR))
    runner.suppress_streams = True
    assert adapter.get_route_status(handle) is RouteStatus.FAILED
def test_lr_stop_rejects_recycled_module_ids_before_unload():
    """Reject an ID-recycled graph without unloading any module."""
    runner = StatefulRunner(_sinks())
    adapter = _adapter(runner)
    handle = adapter.start_route(_request(RouteMode.LR))
    module_id, module = next(iter(runner.modules.items()))
    del runner.modules[module_id]
    runner.modules[99] = module
    with pytest.raises(AudioAdapterError, match="ambiguous"):
        adapter.stop_route(handle)
    assert not any(call[:2] == ["pactl", "unload-module"] for call in runner.calls)
def test_lr_invalid_load_output_reconciles_by_canonical_arguments():
    """Clean a graph whose load response omitted the module ID."""
    runner = StatefulRunner(_sinks(), load_stdout="")
    adapter = _adapter(runner)
    with pytest.raises(AudioAdapterError, match="invalid module ID"):
        adapter.start_route(_request(RouteMode.LR))
    assert not runner.modules


def test_lr_status_rejects_extra_module_with_same_owned_arguments():
    """Reject duplicate role rows instead of treating the graph as active."""
    runner = StatefulRunner(_sinks())
    adapter = _adapter(runner)
    handle = adapter.start_route(_request(RouteMode.LR))
    runner.modules[99] = runner.modules[41]

    assert adapter.get_route_status(handle) is RouteStatus.FAILED


def test_lr_delay_is_added_only_to_requested_loopback():
    """Keep the null sink and zero-delay loopback argv unchanged."""
    runner = StatefulRunner(_sinks())
    adapter = _adapter(runner)
    request = _request(RouteMode.LR)
    request = request.__class__(
        request.destinations,
        request.mode,
        (DelayMilliseconds(200), DelayMilliseconds(0)),
    )
    handle = adapter.start_route(request)
    loads = [call for call in runner.calls if call[1:2] == ["load-module"]]
    assert not any(item == "latency_msec=200" for item in loads[0])
    assert "latency_msec=200" in loads[1]
    assert not any(item.startswith("latency_msec=") for item in loads[2])
    adapter.stop_route(handle)


class ThirdLoadFailure(StatefulRunner):
    """Fail after the third module has taken effect to exercise delayed cleanup."""

    def __init__(self, sinks):
        """Initialize the runner and count load effects."""
        super().__init__(sinks)
        self.load_count = 0

    def __call__(self, args, **kwargs):
        """Raise after the third successful load has mutated fake state."""
        result = super().__call__(args, **kwargs)
        if args[:2] == ["pactl", "load-module"]:
            self.load_count += 1
            if self.load_count == 3:
                raise RuntimeError("simulated load response failure")
        return result


def test_delayed_third_load_failure_reconciles_exact_plan():
    """Clean every delayed module after a post-load response failure."""
    runner = ThirdLoadFailure(_sinks())
    adapter = _adapter(runner)
    request = _request(RouteMode.LR)
    request = request.__class__(
        request.destinations,
        request.mode,
        (DelayMilliseconds(200), DelayMilliseconds(100)),
    )
    with pytest.raises(AudioAdapterError):
        adapter.start_route(request)
    assert not runner.modules
