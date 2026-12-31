import json
from dataclasses import replace

import pytest

from dual_jbl_sound.domain import DelayMilliseconds, RouteMode
from dual_jbl_sound.route_session import RouteSessionError, SessionStatus
from dual_jbl_sound.session_store import SessionStore, SessionStoreError
from tests.test_route_session import SharedRunner, _manager


def test_lr_delay_persists_and_restores_across_process_instances(tmp_path):
    """Persist requested delays in the exact L/R plan used by fresh status/stop."""
    runner = SharedRunner()
    _manager(runner, tmp_path).start(
        RouteMode.LR,
        "One",
        "Two",
        (DelayMilliseconds(200), DelayMilliseconds(0)),
    )
    record = SessionStore(tmp_path).load()
    assert record is not None
    assert tuple(delay.value for delay in record.delays) == (200, 0)
    loopbacks = [value[1] for value in runner.modules.values() if value[0] == "module-loopback"]
    assert any("latency_msec=200" in value for value in loopbacks)
    assert all(
        "latency_msec=" not in value
        for value in loopbacks
        if "latency_msec=200" not in value
    )
    assert _manager(runner, tmp_path).status() is SessionStatus.ACTIVE
    assert _manager(runner, tmp_path).stop() is SessionStatus.STOPPED


@pytest.mark.parametrize("value", [None, {}, [1], [1, 2, 3], [True, 0]])
def test_session_store_rejects_malformed_delay_field(tmp_path, value):
    """Reject malformed persisted delays with a typed store error."""
    store = SessionStore(tmp_path)
    payload = {
        "schema_version": 1,
        "phase": "active",
        "sink_name": "dual_jbl_sound_test",
        "handle": "dual_jbl_sound_route_0123456789abcdef",
        "destinations": ["one", "two"],
        "module_id": 41,
        "mode": "mono",
        "resources": [],
        "delays": value,
    }
    store._ensure_directory()
    store.record_path.write_text(json.dumps(payload))
    store.record_path.chmod(0o600)
    with pytest.raises(SessionStoreError, match="delays"):
        store.load()


def test_changed_delay_record_rejects_stop_without_unload(tmp_path):
    """Refuse teardown when persisted delay arguments no longer match ownership."""
    runner = SharedRunner()
    _manager(runner, tmp_path).start(
        RouteMode.LR,
        "One",
        "Two",
        (DelayMilliseconds(200), DelayMilliseconds(0)),
    )
    store = SessionStore(tmp_path)
    record = store.load()
    assert record is not None
    store.save(replace(record, delays=(DelayMilliseconds(0), DelayMilliseconds(0))))
    with pytest.raises(RouteSessionError):
        _manager(runner, tmp_path).stop()
    assert not any(call[1] == "unload-module" for call in runner.calls)
