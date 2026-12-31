"""CLI entrypoint tests for the foreground PCM bridge."""

from dual_jbl_sound import cli


def test_airplay_bridge_entrypoint_dispatches_without_receiver_setup(monkeypatch):
    """Dispatch the bridge command while keeping process creation injectable."""
    called = []

    def fake_bridge() -> None:
        """Record dispatch without touching PipeWire or stdin."""
        called.append(True)

    monkeypatch.setattr(cli, "_cmd_airplay_bridge", fake_bridge)

    assert cli.main(["airplay", "bridge"]) == 0
    assert called == [True]
