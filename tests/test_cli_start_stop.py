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
