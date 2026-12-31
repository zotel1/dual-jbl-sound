from dual_jbl_sound.domain import DelayMilliseconds, RouteMode
from dual_jbl_sound.route_session import SessionStatus
from dual_jbl_sound.session_store import SessionStore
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
