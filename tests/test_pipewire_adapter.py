from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass
from typing import Any

import pytest

from dual_jbl_sound.domain import AudioOutput, RouteHandle, RouteMode, RouteRequest
from dual_jbl_sound.pipewire_adapter import PipeWireAudioAdapter
from dual_jbl_sound.ports import AudioAdapterError


@dataclass
class FakeRunner:
    """Return a deterministic process result and record command arguments."""

    stdout: Any = "[]"
    stderr: str = ""
    returncode: int = 0
    error: Exception | None = None

    def __post_init__(self) -> None:
        """Initialize the calls recorded by this fake runner."""
        self.calls: list[tuple[list[str], dict[str, Any]]] = []

    def __call__(self, args: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        """Record invocation details or raise the configured runner error."""
        self.calls.append((args, kwargs))
        if self.error:
            raise self.error
        return subprocess.CompletedProcess(args, self.returncode, self.stdout, self.stderr)


def _payload() -> list[dict[str, Any]]:
    """Build representative A2DP, HFP, and local sink objects."""
    return [
        {
            "name": "bluez_output.one.a2dp-sink",
            "description": "Living room speaker",
            "driver": "PipeWire",
            "state": "SUSPENDED",
            "sample_specification": "s16le 2ch 48000Hz",
            "properties": {
                "device.api": "bluez5",
                "api.bluez5.profile": "a2dp-sink",
                "api.bluez5.codec": "sbc",
                "device.string": "private-value",
            },
        },
        {
            "name": "bluez_output.two.headset-head-unit",
            "description": "Hands-free headset",
            "driver": "PipeWire",
            "state": "RUNNING",
            "sample_specification": "s16le 1ch 16000Hz",
            "properties": {
                "device.api": "bluez5",
                "api.bluez5.profile": "headset-head-unit",
            },
        },
        {
            "name": "alsa_output.local",
            "description": " (null) ",
            "driver": "PipeWire",
            "state": "SUSPENDED",
            "sample_specification": "s16le 2ch 48000Hz",
            "properties": {"device.api": "alsa"},
        },
    ]


def _adapter(payload: Any, **runner_kwargs: Any) -> tuple[PipeWireAudioAdapter, FakeRunner]:
    """Build an adapter with JSON payload returned by a fake runner."""
    runner = FakeRunner(stdout=json.dumps(payload), **runner_kwargs)
    return PipeWireAudioAdapter(runner=runner, timeout_seconds=3.0), runner


def test_discovery_maps_a2dp_hfp_and_local_sinks_with_allowlisted_metadata():
    """Map all sink profiles without assuming Bluetooth means A2DP."""
    adapter, runner = _adapter(_payload())

    outputs = adapter.discover_outputs()

    assert [output.identity for output in outputs] == [
        "bluez_output.one.a2dp-sink",
        "bluez_output.two.headset-head-unit",
        "alsa_output.local",
    ]
    assert [output.name for output in outputs] == [
        "Living room speaker",
        "Hands-free headset",
        "Audio output 3",
    ]
    assert outputs[0].metadata == {
        "state": "SUSPENDED",
        "sample_specification": "s16le 2ch 48000Hz",
        "driver": "PipeWire",
        "device.api": "bluez5",
        "api.bluez5.profile": "a2dp-sink",
        "api.bluez5.codec": "sbc",
    }
    assert "device.string" not in outputs[0].metadata
    assert runner.calls[0][0] == ["pactl", "-f", "json", "list", "sinks"]
    assert runner.calls[0][1] == {
        "capture_output": True,
        "check": False,
        "shell": False,
        "text": True,
        "timeout": 3.0,
    }


def test_discovery_accepts_empty_list_and_stderr_warning():
    """Treat an empty successful result and harmless stderr warning as valid."""
    adapter, _ = _adapter([], stderr="warning: non-ASCII description")

    assert adapter.discover_outputs() == ()


def test_discovery_rejects_missing_or_duplicate_identity():
    """Reject identity omissions and duplicates with safe typed errors."""
    missing, _ = _adapter([{"description": "No identity"}])
    duplicate, _ = _adapter(
        [
            {"name": "same", "description": "One"},
            {"name": "same", "description": "Two"},
        ]
    )

    with pytest.raises(AudioAdapterError, match="identity"):
        missing.discover_outputs()
    with pytest.raises(AudioAdapterError, match="duplicate sink identity"):
        duplicate.discover_outputs()


@pytest.mark.parametrize(
    ("payload", "message"),
    [
        ({"name": "not-a-list"}, "root is not a list"),
        (["not-an-object"], "entry is not an object"),
        ([{"name": "bad", "properties": []}], "properties are not an object"),
        ([{"name": "bad", "description": 123}], ""),
    ],
)
def test_discovery_rejects_malformed_json_shape(payload, message):
    """Reject malformed structures without returning a partial fake result."""
    adapter, _ = _adapter(payload)

    if message:
        with pytest.raises(AudioAdapterError, match=message):
            adapter.discover_outputs()
    else:
        outputs = adapter.discover_outputs()
        assert outputs[0].name == "Audio output 1"


def test_discovery_rejects_invalid_json_and_nonzero_exit_without_raw_output():
    """Expose safe actionable errors without leaking command output."""
    invalid_runner = FakeRunner(stdout="not-json", stderr="secret stderr")
    invalid = PipeWireAudioAdapter(runner=invalid_runner)
    failed, _ = _adapter([], returncode=1, stderr="private command details")

    with pytest.raises(AudioAdapterError, match="invalid JSON") as invalid_error:
        invalid.discover_outputs()
    with pytest.raises(AudioAdapterError, match="status 1") as failed_error:
        failed.discover_outputs()
    assert "secret stderr" not in str(invalid_error.value)
    assert "private command details" not in str(failed_error.value)


@pytest.mark.parametrize(
    "error",
    [
        FileNotFoundError(),
        PermissionError(),
        subprocess.TimeoutExpired(["pactl"], 3.0),
        OSError(),
    ],
)
def test_discovery_maps_runner_failures_to_audio_adapter_error(error):
    """Map executable, permission, timeout, and OS failures safely."""
    adapter, _ = _adapter([], error=error)

    with pytest.raises(AudioAdapterError, match="Could not discover audio outputs"):
        adapter.discover_outputs()


def test_unimplemented_route_operations_fail_without_running_commands():
    """Refuse routing lifecycle operations and never invoke the runner."""
    adapter, runner = _adapter([])
    output = adapter.discover_outputs()
    request = RouteRequest(
        (
            # Discovery is empty, so these are explicit contract-only outputs.
            AudioOutput("one", "One"),
            AudioOutput("two", "Two"),
        ),
        RouteMode.MONO,
    )
    handle = RouteHandle("opaque")

    with pytest.raises(AudioAdapterError, match="not implemented"):
        adapter.start_route(request)
    with pytest.raises(AudioAdapterError, match="not implemented"):
        adapter.get_route_status(handle)
    with pytest.raises(AudioAdapterError, match="not implemented"):
        adapter.stop_route(handle)

    assert output == ()
    assert len(runner.calls) == 1
