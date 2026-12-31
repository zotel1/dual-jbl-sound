import pytest

from dual_jbl_sound.domain import RouteHandle, RouteOutputRole, RouteStatus, VolumePercent
from dual_jbl_sound.ports import AudioAdapterError, RouteRuntimeState
from dual_jbl_sound.route_session import RouteSessionError, RouteSessionManager
from dual_jbl_sound.session_store import RouteSessionRecord, SessionResource, SessionStore


class PairAdapter:
    """Deterministic session adapter for paired volume lifecycle tests."""

    def __init__(self) -> None:
        """Initialize two output values and controlled failure hooks."""
        self.values = {RouteOutputRole.A: VolumePercent(60), RouteOutputRole.B: VolumePercent(70)}
        self.calls: list[tuple[str, RouteOutputRole]] = []
        self.fail_get_b = False
        self.fail_b_after_mutation = False
        self.b_failure_count = 0
        self.fail_rollback = False
        self.change_record = None
        self.store: SessionStore | None = None

    def inspect_route_state(self, state: RouteRuntimeState) -> RouteStatus:
        """Report the fake route as active while preserving exact state input."""
        del state
        return RouteStatus.ACTIVE

    def restore_route_state(self, state: RouteRuntimeState) -> RouteHandle:
        """Restore the opaque handle from the exact persisted runtime state."""
        return RouteHandle(state.handle)

    def get_route_output_volume(
        self, handle: RouteHandle, role: RouteOutputRole
    ) -> VolumePercent:
        """Return one value or inject a B preflight failure."""
        del handle
        self.calls.append(("get", role))
        if role is RouteOutputRole.B and self.fail_get_b:
            raise AudioAdapterError("B read failed")
        return self.values[role]

    def set_route_output_volume(
        self, handle: RouteHandle, role: RouteOutputRole, volume: VolumePercent
    ) -> VolumePercent:
        """Mutate one value and optionally fail after a simulated command."""
        del handle
        self.calls.append(("set", role))
        if (
            role is RouteOutputRole.A
            and self.fail_rollback
            and sum(call[0] == "set" for call in self.calls) > 1
        ):
            raise AudioAdapterError("rollback failed")
        self.values[role] = volume
        if role is RouteOutputRole.B and self.change_record is not None and self.store is not None:
            self.store.save(self.change_record)
        if role is RouteOutputRole.B and self.fail_b_after_mutation and self.b_failure_count == 0:
            self.b_failure_count += 1
            raise AudioAdapterError("B set failed after mutation")
        return volume


def _record(mode: str = "lr", phase: str = "active") -> RouteSessionRecord:
    """Create a valid private record for the requested lifecycle phase."""
    resources = ()
    module_id = None
    if mode == "lr" and phase == "active":
        resources = tuple(
            SessionResource(index, name, f"sink_name=dual_jbl_sound_lr_test_{index}")
            for index, name in (
                (1, "module-null-sink"),
                (2, "module-loopback"),
                (3, "module-loopback"),
            )
        )
    if mode == "mono" and phase == "active":
        module_id = 1
    return RouteSessionRecord(
        phase=phase,
        sink_name="dual_jbl_sound_lr_test_1",
        handle="dual_jbl_sound_route_1234567890abcdef"
        if phase == "active"
        else "pending_1234567890abcdef",
        destinations=("one", "two"),
        module_id=module_id,
        mode=mode,
        resources=resources,
    )


def _manager(tmp_path, adapter: PairAdapter, record: RouteSessionRecord) -> RouteSessionManager:
    """Seed a session store and return its manager with the fake adapter."""
    store = SessionStore(tmp_path)
    store.save(record)
    adapter.store = store
    return RouteSessionManager(adapter, store)


def test_pair_success_reads_both_then_sets_both(tmp_path):
    """Apply both values through one manager operation."""
    adapter = PairAdapter()
    manager = _manager(tmp_path, adapter, _record())

    assert manager.set_volumes(VolumePercent(20), VolumePercent(30)) == (
        VolumePercent(20),
        VolumePercent(30),
    )
    assert adapter.values == {
        RouteOutputRole.A: VolumePercent(20),
        RouteOutputRole.B: VolumePercent(30),
    }


def test_pair_b_preflight_failure_does_not_set(tmp_path):
    """Do not compensate or mutate when B cannot be read before the pair starts."""
    adapter = PairAdapter()
    adapter.fail_get_b = True
    manager = _manager(tmp_path, adapter, _record())

    with pytest.raises(RouteSessionError, match="preflight"):
        manager.set_volumes(VolumePercent(20), VolumePercent(30))
    assert not any(kind == "set" for kind, _ in adapter.calls)


def test_pair_b_failure_restores_both_on_same_record(tmp_path):
    """Restore both originals after B mutates and then reports failure."""
    adapter = PairAdapter()
    adapter.fail_b_after_mutation = True
    manager = _manager(tmp_path, adapter, _record())

    with pytest.raises(RouteSessionError, match="restored"):
        manager.set_volumes(VolumePercent(20), VolumePercent(30))
    assert adapter.values == {
        RouteOutputRole.A: VolumePercent(60),
        RouteOutputRole.B: VolumePercent(70),
    }


def test_pair_does_not_rollback_a_different_record(tmp_path):
    """Refuse compensation when the persisted session changes during the failure."""
    adapter = PairAdapter()
    adapter.fail_b_after_mutation = True
    other = _record()
    other = RouteSessionRecord(
        phase=other.phase,
        sink_name="dual_jbl_sound_lr_other_1",
        handle=other.handle,
        destinations=other.destinations,
        mode=other.mode,
        resources=other.resources,
    )
    adapter.change_record = other
    manager = _manager(tmp_path, adapter, _record())

    with pytest.raises(RouteSessionError, match="rollback"):
        manager.set_volumes(VolumePercent(20), VolumePercent(30))
    assert [call for call in adapter.calls if call[0] == "set"] == [
        ("set", RouteOutputRole.A),
        ("set", RouteOutputRole.B),
    ]


def test_pair_rollback_failure_is_explicit(tmp_path):
    """Report uncertain state when compensation itself cannot be verified."""
    adapter = PairAdapter()
    adapter.fail_b_after_mutation = True
    adapter.fail_rollback = True
    manager = _manager(tmp_path, adapter, _record())

    with pytest.raises(RouteSessionError, match="could not be verified"):
        manager.set_volumes(VolumePercent(20), VolumePercent(30))


@pytest.mark.parametrize("record", [_record("mono"), _record("lr", "pending")])
def test_pair_rejects_mono_or_pending_without_adapter_calls(tmp_path, record):
    """Reject unsupported session states before any adapter operation."""
    adapter = PairAdapter()
    manager = _manager(tmp_path, adapter, record)

    with pytest.raises(RouteSessionError):
        manager.set_volumes(VolumePercent(20), VolumePercent(30))
    assert adapter.calls == []
