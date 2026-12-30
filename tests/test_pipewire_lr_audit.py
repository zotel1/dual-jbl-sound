"""Focused L/R lifecycle regression tests."""

import pytest

from dual_jbl_sound.domain import RouteMode, RouteStatus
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
