from unittest.mock import patch

from dual_jbl_sound.cli import main
from dual_jbl_sound.domain import VolumePercent
from dual_jbl_sound.volume_profiles import VolumeProfile


@patch("dual_jbl_sound.cli._manager")
def test_volume_get_prints_only_role_and_percent(MockManager, capsys):
    """Expose one stream percentage without leaking runtime identities."""
    MockManager.return_value.get_volume.return_value = VolumePercent(40)

    assert main(["volume", "get", "--output", "a"]) == 0

    MockManager.return_value.get_volume.assert_called_once()
    assert capsys.readouterr().out.strip() == "a: 40%"


@patch("dual_jbl_sound.cli._manager")
def test_volume_set_delegates_bounded_value(MockManager, capsys):
    """Delegate one explicit percentage and print the readback."""
    MockManager.return_value.set_volume.return_value = VolumePercent(55)

    assert main(["volume", "set", "--output", "b", "--percent", "55"]) == 0

    MockManager.return_value.set_volume.assert_called_once()
    assert capsys.readouterr().out.strip() == "b: 55%"


@patch("dual_jbl_sound.cli._manager")
def test_volume_set_rejects_out_of_range_before_manager(MockManager, capsys):
    """Reject invalid CLI values without touching the route manager."""
    assert main(["volume", "set", "--output", "a", "--percent", "101"]) == 1
    MockManager.return_value.set_volume.assert_not_called()
    assert "0 to 100" in capsys.readouterr().err


@patch("dual_jbl_sound.cli._profile_store")
@patch("dual_jbl_sound.cli._manager")
def test_profile_save_and_apply_delegate_pair(MockManager, MockStore, capsys):
    """Capture and explicitly apply both roles through the session manager."""
    MockManager.return_value.get_volumes.return_value = (VolumePercent(20), VolumePercent(80))
    MockManager.return_value.set_volumes.return_value = (VolumePercent(30), VolumePercent(70))
    MockStore.return_value.load.return_value = VolumeProfile(
        "party", VolumePercent(30), VolumePercent(70)
    )

    assert main(["volume", "profile", "save", "--name", "party"]) == 0
    MockStore.return_value.save.assert_called_once()
    assert main(["volume", "profile", "apply", "--name", "party"]) == 0
    MockManager.return_value.set_volumes.assert_called_once_with(
        VolumePercent(30), VolumePercent(70)
    )
    assert "Profile applied" in capsys.readouterr().out


@patch("dual_jbl_sound.cli._profile_store")
def test_profile_show_does_not_touch_audio(MockStore, capsys):
    """Show a stored profile without constructing or querying the route manager."""
    MockStore.return_value.load.return_value = VolumeProfile(
        "party", VolumePercent(20), VolumePercent(80)
    )

    assert main(["volume", "profile", "show", "--name", "party"]) == 0
    assert capsys.readouterr().out.strip() == "party: a=20% b=80%"


@patch("dual_jbl_sound.cli._manager")
def test_profile_save_validates_name_before_audio(MockManager, capsys):
    """Reject an unsafe name before discovering or mutating a route."""
    assert main(["volume", "profile", "save", "--name", "../bad"]) == 1
    MockManager.return_value.get_volumes.assert_not_called()
    assert "profile name" in capsys.readouterr().err
