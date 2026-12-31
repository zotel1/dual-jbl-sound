from unittest.mock import patch

from dual_jbl_sound.cli import main
from dual_jbl_sound.route_session import SessionStatus


@patch("dual_jbl_sound.cli._manager")
def test_start_mono_delegates_to_real_session_manager(MockManager):
    """Pass validated mono queries to the lifecycle manager, not ConfigStore."""
    manager = MockManager.return_value

    assert main(["start", "--mode", "mono", "--a", "AAA", "--b", "BBB"]) == 0

    manager.start.assert_called_once()
    assert manager.start.call_args.args[1:] == ("AAA", "BBB")


@patch("dual_jbl_sound.cli._manager")
def test_start_lr_delegates_to_real_session_manager(MockManager, capsys):
    """Pass L/R queries to the lifecycle manager and report the selected mode."""
    MockManager.return_value.start.return_value.sink_name = "dual_jbl_sound_lr_test"

    assert main(["start", "--mode", "lr", "--a", "L", "--b", "R"]) == 0

    MockManager.return_value.start.assert_called_once()
    assert MockManager.return_value.start.call_args.args[1:] == ("L", "R")
    assert "Route active: lr" in capsys.readouterr().out


@patch("dual_jbl_sound.cli._manager")
def test_stop_is_idempotent_and_uses_session_manager(MockManager):
    """Delegate stop even when the manager reports no existing route."""
    MockManager.return_value.stop.return_value = SessionStatus.STOPPED

    assert main(["stop"]) == 0

    MockManager.return_value.stop.assert_called_once_with()


@patch("dual_jbl_sound.cli._manager")
def test_status_returns_nonzero_for_failed_route(MockManager, capsys):
    """Make FAILED observable to shell callers through the exit status."""
    MockManager.return_value.status.return_value = SessionStatus.FAILED

    assert main(["status"]) == 1
    assert capsys.readouterr().out.strip() == "FAILED"


@patch("dual_jbl_sound.cli._manager")
def test_start_lr_passes_nonzero_delays(MockManager):
    """Pass explicit delay values only when the user requests them."""
    assert main([
        "start", "--mode", "lr", "--a", "L", "--b", "R", "--delay-a-ms", "200"
    ]) == 0
    assert MockManager.return_value.start.call_args.args[3][0].value == 200


@patch("dual_jbl_sound.cli._manager")
def test_mono_delay_is_rejected_before_manager(MockManager, capsys):
    """Reject non-zero mono delay without touching the session manager."""
    assert main([
        "start", "--mode", "mono", "--a", "A", "--b", "B", "--delay-a-ms", "1"
    ]) == 1
    MockManager.assert_not_called()
    assert "only for L/R" in capsys.readouterr().err


@patch("dual_jbl_sound.cli._manager")
def test_delay_get_prints_requested_values(MockManager, capsys):
    """Expose requested delay values without presenting them as measurements."""
    from dual_jbl_sound.domain import DelayMilliseconds

    MockManager.return_value.get_delays.return_value = (
        DelayMilliseconds(200),
        DelayMilliseconds(0),
    )
    assert main(["delay", "get"]) == 0
    assert capsys.readouterr().out.splitlines() == ["a: 200 ms", "b: 0 ms"]
