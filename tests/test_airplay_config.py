"""Tests for the pure Shairport Sync configuration plan."""

from __future__ import annotations

import pytest

from dual_jbl_sound.airplay_config import (
    AirPlayConfigError,
    AirPlayReceiverConfig,
    build_shairport_argv,
    render_shairport_config,
)


def _config(**changes: object) -> AirPlayReceiverConfig:
    """Build a valid deterministic receiver configuration."""
    values = {
        "name": "Dual JBL AirPlay",
        "interface": "wlan0",
        "password": "SafePassw0rd!",
    }
    values.update(changes)
    return AirPlayReceiverConfig(**values)


def test_renderer_contains_only_allowlisted_stdout_plan():
    """Render explicit settings and never put the password in a process argv."""
    rendered = render_shairport_config(_config())

    assert 'output_backend = "stdout";' in rendered
    assert 'mdns_backend = "avahi";' in rendered
    assert 'playback_mode = "stereo";' in rendered
    assert 'interface = "wlan0";' in rendered
    assert "SafePassw0rd!" in rendered
    assert "run_this_when_volume_is_set" not in rendered
    assert "pa.sink" not in rendered

    argv = build_shairport_argv("/run/user/1000/dual-jbl-sound/airplay.conf")
    assert argv == (
        "shairport-sync",
        "-c",
        "/run/user/1000/dual-jbl-sound/airplay.conf",
        "-o",
        "stdout",
    )
    assert "SafePassw0rd!" not in argv


@pytest.mark.parametrize(
    "field,value",
    [
        ("name", "bad\"name"),
        ("name", "bad\nname"),
        ("interface", "wlan 0"),
        ("password", "short"),
        ("password", "Unsafe\\Password123!"),
        ("password", 123456789012),
        ("name", 123),
        ("interface", 123),
        ("port", 80),
        ("udp_port_range", 9),
    ],
)
def test_config_rejects_unsafe_or_out_of_range_values(field: str, value: object):
    """Reject values that require escaping, privileged ports, or unsafe ranges."""
    with pytest.raises(AirPlayConfigError):
        _config(**{field: value})


def test_config_rejects_udp_overflow_and_bool_ports():
    """Reject overflow and bool-as-int values before rendering."""
    with pytest.raises(AirPlayConfigError, match="port"):
        _config(port=True)
    with pytest.raises(AirPlayConfigError, match="exceeds"):
        _config(udp_port_base=65530, udp_port_range=10)
    with pytest.raises(AirPlayConfigError, match="10 to 32"):
        _config(udp_port_range=33)


@pytest.mark.parametrize("path", ["relative.conf", "", "/tmp/bad\npath", 123])
def test_argv_requires_absolute_safe_config_path(path: str):
    """Keep the future supervisor's config path as one absolute argv element."""
    with pytest.raises(AirPlayConfigError):
        build_shairport_argv(path)
