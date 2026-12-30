from unittest.mock import patch

from dual_jbl_sound.cli import main
from dual_jbl_sound.domain import AudioOutput


@patch("dual_jbl_sound.cli.PipeWireAudioAdapter")
def test_list_sinks_prints_safe_discovery_table(MockAdapter, capsys):
    """Render readable discovery fields without exposing runtime identities."""
    MockAdapter.return_value.discover_outputs.return_value = (
        AudioOutput(
            "private.identity",
            "Living Room",
            {"state": "RUNNING", "api.bluez5.profile": "a2dp-sink"},
        ),
    )

    assert main(["list-sinks"]) == 0

    captured = capsys.readouterr()
    assert "NAME" in captured.out
    assert "Living Room" in captured.out
    assert "RUNNING" in captured.out
    assert "a2dp-sink" in captured.out
    assert "private.identity" not in captured.out
