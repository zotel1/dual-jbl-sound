"""Safe argv builders for the owned PCM bridge process."""

from __future__ import annotations

from dual_jbl_sound.pcm_bridge_errors import PcmBridgeError


def validate_latency_ms(latency_ms: int | None) -> None:
    """Validate optional stream-local latency without changing global policy."""
    if latency_ms is not None and (type(latency_ms) is not int or not 100 <= latency_ms <= 1000):
        raise PcmBridgeError("Bridge stream latency must be an integer from 100 to 1000 ms.")


def build_pw_play_argv(
    sink_name: str, stream_name: str, latency_ms: int | None = None
) -> tuple[str, ...]:
    """Build pw-play argv targeting one exact safe sink and optional latency."""
    safe_characters = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_.-"
    for label, value in (("sink", sink_name), ("stream", stream_name)):
        if not isinstance(value, str) or not value or len(value) > 128:
            raise PcmBridgeError(f"Bridge {label} name is invalid.")
        if any(character not in safe_characters for character in value):
            raise PcmBridgeError(f"Bridge {label} name contains unsafe characters.")
    validate_latency_ms(latency_ms)
    properties = f"node.name={stream_name} node.dont-reconnect=true node.dont-fallback=true"
    latency = () if latency_ms is None else (f"--latency={latency_ms}ms",)
    return (
        "pw-play",
        "--raw",
        f"--target={sink_name}",
        "--rate=44100",
        "--channels=2",
        "--channel-map=FL,FR",
        "--format=s16",
        *latency,
        "-P",
        properties,
        "-",
    )
