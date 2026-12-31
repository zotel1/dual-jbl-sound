"""Hermetic volume operations for active L/R playback streams."""

from __future__ import annotations

import json

import pytest

from dual_jbl_sound.domain import DelayMilliseconds, RouteMode, RouteOutputRole, VolumePercent
from dual_jbl_sound.pipewire_adapter import PipeWireAudioAdapter
from dual_jbl_sound.ports import AudioAdapterError
from dual_jbl_sound.route_session import RouteSessionError, RouteSessionManager
from dual_jbl_sound.session_store import SessionStore
from tests.test_pipewire_dual_route import StatefulRunner, _request, _sinks


class VolumeRunner(StatefulRunner):
    """Add deterministic sink-input volumes to the shared route fake."""

    def __init__(self) -> None:
        """Initialize the route fake and per-loopback nominal volumes."""
        super().__init__(_sinks())
        self.volumes: dict[int, int] = {}
        self.readback_mismatch = False
        self.duplicate_streams = False
        self.set_error = False
        self.fail_on_second_set = False
        self.set_count = 0
        self.invalid_volume = False
        self.volume_payload: dict[str, object] | None = None
        self.after_set = None

    def __call__(self, args: list[str], **kwargs):
        """Implement only the playback volume command in addition to pactl reads."""
        if args[:2] == ["pactl", "set-sink-input-volume"]:
            self.calls.append(args)
            self.set_count += 1
            if self.set_error:
                return self._completed(args, returncode=1)
            if self.fail_on_second_set and self.set_count == 2:
                return self._completed(args, returncode=1)
            if not self.readback_mismatch:
                self.volumes[int(args[2])] = int(args[3].removesuffix("%"))
            if self.after_set is not None:
                self.after_set()
            return self._completed(args)
        result = super().__call__(args, **kwargs)
        if args == ["pactl", "-f", "json", "list", "sink-inputs"]:
            rows = json.loads(result.stdout)
            for row in rows:
                module_id = row["properties"]["pulse.module.id"]
                index = 1000 + module_id
                row["index"] = index
                percent = self.volumes.get(index, 100)
                value = round(percent * 65536 / 100)
                row["volume"] = {
                    "front-left": {"value": value},
                    "front-right": {"value": value},
                }
                if self.invalid_volume:
                    row["has_volume"] = False
                if self.volume_payload is not None:
                    row["volume"] = self.volume_payload
            if self.duplicate_streams:
                rows = rows + rows[:1]
            result = self._completed(args, stdout=json.dumps(rows))
        return result


def _adapter(runner: VolumeRunner) -> PipeWireAudioAdapter:
    """Create an adapter with deterministic names and bounded no-op polling."""
    return PipeWireAudioAdapter(
        runner=runner,
        name_factory=lambda: "test_route",
        sleeper=lambda _: None,
        poll_attempts=2,
    )


@pytest.mark.parametrize("value", [True, False, -1, 101, 1.0, float("nan")])
def test_volume_percent_rejects_invalid_values(value):
    """Keep volume input typed and bounded before infrastructure calls."""
    with pytest.raises(ValueError):
        VolumePercent(value)


def test_lr_volume_changes_only_role_a_stream_and_reads_back():
    """Set A absolutely while leaving B and global commands untouched."""
    runner = VolumeRunner()
    adapter = _adapter(runner)
    handle = adapter.start_route(_request(RouteMode.LR))

    assert adapter.get_route_output_volume(handle, RouteOutputRole.A) == VolumePercent(100)
    assert (
        adapter.set_route_output_volume(handle, RouteOutputRole.A, VolumePercent(50))
        == VolumePercent(50)
    )
    assert adapter.get_route_output_volume(handle, RouteOutputRole.B) == VolumePercent(100)
    volume_calls = [call for call in runner.calls if "volume" in call]
    assert all(call[1] == "set-sink-input-volume" for call in volume_calls)
    assert not any(call[1] in {"set-sink-volume", "set-default-sink"} for call in runner.calls)


def test_volume_rejects_recycled_owner_before_mutation():
    """Reject a changed loopback module ID without issuing a volume command."""
    runner = VolumeRunner()
    adapter = _adapter(runner)
    handle = adapter.start_route(_request(RouteMode.LR))
    module_id, module = next(iter(runner.modules.items()))
    del runner.modules[module_id]
    runner.modules[99] = module

    with pytest.raises(AudioAdapterError, match="ACTIVE"):
        adapter.set_route_output_volume(handle, RouteOutputRole.A, VolumePercent(40))
    assert not any(call[1] == "set-sink-input-volume" for call in runner.calls)


def test_volume_rejects_multiple_owned_streams():
    """Reject ambiguous playback ownership instead of selecting arbitrarily."""
    runner = VolumeRunner()
    adapter = _adapter(runner)
    handle = adapter.start_route(_request(RouteMode.LR))
    runner.duplicate_streams = True
    with pytest.raises(AudioAdapterError, match="ACTIVE"):
        adapter.get_route_output_volume(handle, RouteOutputRole.A)


def test_mono_route_volume_is_rejected_without_mutation():
    """Keep F02-001 scoped to L/R and refuse mono combine-sink routes."""
    runner = VolumeRunner()
    adapter = _adapter(runner)
    handle = adapter.start_route(_request(RouteMode.MONO))

    with pytest.raises(AudioAdapterError, match="L/R"):
        adapter.get_route_output_volume(handle, RouteOutputRole.A)
    assert not any(call[1] == "set-sink-input-volume" for call in runner.calls)


def test_volume_readback_mismatch_is_reported():
    """Report a non-matching readback instead of claiming success."""
    runner = VolumeRunner()
    adapter = _adapter(runner)
    handle = adapter.start_route(_request(RouteMode.LR))
    runner.readback_mismatch = True

    with pytest.raises(AudioAdapterError, match="readback"):
        adapter.set_route_output_volume(handle, RouteOutputRole.A, VolumePercent(40))


def test_volume_command_failure_is_typed_and_scoped():
    """Map a pactl failure without falling back to global sink volume."""
    runner = VolumeRunner()
    adapter = _adapter(runner)
    handle = adapter.start_route(_request(RouteMode.LR))
    runner.set_error = True

    with pytest.raises(AudioAdapterError, match="status 1"):
        adapter.set_route_output_volume(handle, RouteOutputRole.B, VolumePercent(40))
    assert not any(call[1] == "set-sink-volume" for call in runner.calls)


@pytest.mark.parametrize(
    "payload",
    [
        {"front-left": {"value": 65537}},
        {"front-left": {"value_percent": -0.4}},
        {"front-left": {"value_percent": 100.4}},
        {"front-left": {"value": 32768, "value_percent": 100}},
        {"front-left": {"unexpected": 1}},
    ],
)
def test_invalid_current_volume_is_rejected_before_set(payload):
    """Reject invalid or inconsistent observations without mutating a stream."""
    runner = VolumeRunner()
    adapter = _adapter(runner)
    handle = adapter.start_route(_request(RouteMode.LR))
    runner.volume_payload = payload

    with pytest.raises(AudioAdapterError):
        adapter.set_route_output_volume(handle, RouteOutputRole.A, VolumePercent(40))
    assert not any(call[1] == "set-sink-input-volume" for call in runner.calls)


def test_non_writable_current_volume_is_rejected_before_set():
    """Reject a stream that explicitly reports volume as unavailable."""
    runner = VolumeRunner()
    adapter = _adapter(runner)
    handle = adapter.start_route(_request(RouteMode.LR))
    runner.invalid_volume = True

    with pytest.raises(AudioAdapterError, match="not writable"):
        adapter.set_route_output_volume(handle, RouteOutputRole.A, VolumePercent(40))
    assert not any(call[1] == "set-sink-input-volume" for call in runner.calls)


def test_route_must_remain_active_after_volume_readback():
    """Do not report success when the route disappears during readback."""
    runner = VolumeRunner()
    adapter = _adapter(runner)
    handle = adapter.start_route(_request(RouteMode.LR))
    runner.after_set = lambda: setattr(adapter._owned_lr_routes[handle.value], "stopped", True)

    with pytest.raises(AudioAdapterError, match="active"):
        adapter.set_route_output_volume(handle, RouteOutputRole.A, VolumePercent(40))


def test_session_manager_holds_lock_for_cross_process_volume(tmp_path):
    """Resolve active LR ownership from the private session before changing volume."""
    runner = VolumeRunner()
    first = RouteSessionManager(_adapter(runner), SessionStore(tmp_path))
    first.start(RouteMode.LR, "Speaker one", "Speaker two")
    second = RouteSessionManager(_adapter(runner), SessionStore(tmp_path))

    assert second.set_volume(RouteOutputRole.B, VolumePercent(0)) == VolumePercent(0)
    assert second.get_volume(RouteOutputRole.B) == VolumePercent(0)


def test_session_manager_sets_both_and_rolls_back_if_b_fails(tmp_path):
    """Restore both observed values when the second output cannot be applied."""
    runner = VolumeRunner()
    manager = RouteSessionManager(_adapter(runner), SessionStore(tmp_path))
    manager.start(RouteMode.LR, "Speaker one", "Speaker two")
    runner.fail_on_second_set = True

    with pytest.raises(RouteSessionError, match="restored"):
        manager.set_volumes(VolumePercent(20), VolumePercent(80))
    assert manager.get_volumes() == (VolumePercent(100), VolumePercent(100))


def test_volume_operations_work_on_delayed_lr_route(tmp_path):
    """Keep volume ownership and readback working when delays are configured."""
    runner = VolumeRunner()
    manager = RouteSessionManager(_adapter(runner), SessionStore(tmp_path))
    manager.start(
        RouteMode.LR,
        "Speaker one",
        "Speaker two",
        (DelayMilliseconds(200), DelayMilliseconds(100)),
    )

    assert manager.set_volume(RouteOutputRole.A, VolumePercent(30)) == VolumePercent(30)
    assert manager.get_volume(RouteOutputRole.A) == VolumePercent(30)
