from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass, field
from typing import Any

import pytest

from dual_jbl_sound.domain import (
    AudioOutput,
    InvalidRouteError,
    RouteHandle,
    RouteMode,
    RouteRequest,
    RouteStatus,
)
from dual_jbl_sound.pipewire_adapter import PipeWireAudioAdapter
from dual_jbl_sound.ports import AudioAdapterError


@dataclass
class StatefulRunner:
    """Simulate pactl discovery, module, default, load, and unload state."""
    sinks: list[dict[str, Any]]
    load_returncode: int = 0
    load_stdout: str = "41\n"
    add_virtual_sink: bool = True
    default_before: str = "alsa_output.local"
    default_after_load: str | None = None
    unload_returncode: int = 0
    load_error: Exception | None = None
    load_error_after_effect: bool = False
    suppress_streams: bool = False
    calls: list[list[str]] = field(default_factory=list)
    modules: dict[int, tuple[str, str]] = field(default_factory=dict)
    def __post_init__(self) -> None:
        """Initialize mutable simulated runtime state."""
        self.current_default = self.default_before
    def __call__(self, args: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        """Execute one supported fake command and record its exact arguments."""
        del kwargs
        self.calls.append(args)
        if args == ["pactl", "-f", "json", "list", "sinks"]:
            return self._completed(args, stdout=json.dumps(self.sinks))
        if args == ["pactl", "get-default-sink"]:
            return self._completed(args, stdout=f"{self.current_default}\n")
        if args == ["pactl", "list", "short", "modules"]:
            lines = [
                f"{module_id}\t{name}\t{argument}"
                for module_id, (name, argument) in self.modules.items()
            ]
            lines.append("metadata\tauxiliary line that is not a module record")
            return self._completed(args, stdout="\n".join(lines))
        if args in (
            ["pactl", "-f", "json", "list", "sink-inputs"],
            ["pactl", "-f", "json", "list", "source-outputs"],
        ):
            kind = args[-1]
            if self.suppress_streams:
                return self._completed(args, stdout="[]")
            rows = []
            for module_id, (name, argument) in self.modules.items():
                if name != "module-loopback":
                    continue
                values = dict(token.split("=", 1) for token in argument.split() if "=" in token)
                key = "sink" if kind == "sink-inputs" else "source"
                rows.append({key: values[key], "properties": {"pulse.module.id": module_id}})
            return self._completed(args, stdout=json.dumps(rows))
        if args[:2] == ["pactl", "load-module"]:
            if self.load_error and not self.load_error_after_effect:
                raise self.load_error
            if self.load_returncode != 0:
                return self._completed(
                    args,
                    returncode=self.load_returncode,
                    stdout=self.load_stdout,
                )
            module_id = 41 + len(self.modules)
            arguments = " ".join(args[3:])
            self.modules[module_id] = (args[2], arguments)
            sink_name = next(
                (
                    value.split("=", 1)[1]
                    for value in args[3:]
                    if value.startswith("sink_name=")
                ),
                None,
            )
            if self.add_virtual_sink and sink_name is not None and args[2] in {
                "module-combine-sink", "module-null-sink"
            }:
                self.sinks.append(
                    {
                        "name": sink_name,
                        "description": "Dual route",
                        "driver": "PipeWire",
                        "state": "RUNNING",
                        "sample_specification": "s16le 2ch 48000Hz",
                        "properties": {"device.api": "pipewire"},
                    }
                )
            if self.default_after_load is not None:
                self.current_default = self.default_after_load
            if self.load_error:
                raise self.load_error
            response = (
                self.load_stdout
                if not self.load_stdout.strip().isdigit()
                else f"{module_id}\n"
            )
            return self._completed(args, stdout=response)
        if args[:2] == ["pactl", "unload-module"]:
            if self.unload_returncode != 0:
                return self._completed(args, returncode=self.unload_returncode)
            module_id = int(args[2])
            sink_name = self._sink_name(module_id)
            self.modules.pop(module_id, None)
            self.sinks[:] = [sink for sink in self.sinks if sink["name"] != sink_name]
            return self._completed(args)
        raise AssertionError(f"Unexpected command: {args}")
    def _sink_name(self, module_id: int) -> str | None:
        """Find the owned sink name encoded in a simulated module."""
        argument = self.modules.get(module_id, ("", ""))[1]
        return next(
            (
                token.split("=", 1)[1]
                for token in argument.split()
                if token.startswith("sink_name=")
            ),
            None,
        )
    @staticmethod
    def _completed(
        args: list[str],
        returncode: int = 0,
        stdout: str = "",
    ) -> subprocess.CompletedProcess[str]:
        """Build a text completed-process result without stderr details."""
        return subprocess.CompletedProcess(args, returncode, stdout, "")
def _sinks() -> list[dict[str, Any]]:
    """Build two A2DP and one local sink for route lifecycle tests."""
    return [
        {
            "name": "bluez_output.one.a2dp-sink",
            "description": "Speaker one",
            "properties": {
                "device.api": "bluez5",
                "api.bluez5.profile": "a2dp-sink",
            },
        },
        {
            "name": "bluez_output.two.a2dp-sink",
            "description": "Speaker two",
            "properties": {
                "device.api": "bluez5",
                "api.bluez5.profile": "a2dp-sink",
            },
        },
        {"name": "alsa_output.local", "description": "Local"},
    ]
def _request(mode: RouteMode = RouteMode.MONO) -> RouteRequest:
    """Build a route request for the two fake A2DP outputs."""
    return RouteRequest(
        (
            AudioOutput(
                "bluez_output.one.a2dp-sink",
                "Speaker one",
                {"device.api": "bluez5", "api.bluez5.profile": "a2dp-sink"},
            ),
            AudioOutput(
                "bluez_output.two.a2dp-sink",
                "Speaker two",
                {"device.api": "bluez5", "api.bluez5.profile": "a2dp-sink"},
            ),
        ),
        mode,
    )
def _adapter(runner: StatefulRunner) -> PipeWireAudioAdapter:
    """Create an adapter with deterministic route naming and no real sleep."""
    return PipeWireAudioAdapter(
        runner=runner,
        name_factory=lambda: "test_route",
        sleeper=lambda _: None,
        poll_attempts=2,
    )
def test_mono_route_materializes_statuses_and_stops_idempotently():
    """Create one verified mono route, observe it, and remove only its module."""
    runner = StatefulRunner(_sinks())
    adapter = _adapter(runner)
    handle = adapter.start_route(_request())
    assert adapter.get_route_sink_name(handle) == "dual_jbl_sound_test_route"
    assert adapter.get_route_status(handle) is RouteStatus.ACTIVE
    load_calls = [
        call for call in runner.calls if call[1:3] == ["load-module", "module-combine-sink"]
    ]
    assert load_calls == [
        [
            "pactl",
            "load-module",
            "module-combine-sink",
            "sink_name=dual_jbl_sound_test_route",
            "sinks=bluez_output.one.a2dp-sink,bluez_output.two.a2dp-sink",
            "channels=2",
            "channel_map=front-left,front-right",
        ]
    ]
    forbidden = {"set-default-sink", "move-sink-input", "set-sink-volume"}
    assert not any(len(call) > 1 and call[1] in forbidden for call in runner.calls)
    adapter.stop_route(handle)
    assert adapter.get_route_status(handle) is RouteStatus.STOPPED
    adapter.stop_route(handle)
    unloads = [call for call in runner.calls if call[:2] == ["pactl", "unload-module"]]
    assert unloads == [["pactl", "unload-module", "41"]]
def test_lr_route_materializes_and_stops():
    """Create and remove the channel-isolated L/R module graph."""
    runner = StatefulRunner(_sinks())
    adapter = _adapter(runner)
    handle = adapter.start_route(_request(RouteMode.LR))
    assert adapter.get_route_status(handle) is RouteStatus.ACTIVE
    loaded = [call for call in runner.calls if call[1:2] == ["load-module"]]
    assert [call[2] for call in loaded] == [
        "module-null-sink", "module-loopback", "module-loopback"
    ]
    assert any("source_output_properties=\"audio.position=[FL]" in item for item in loaded[1])
    assert any("source_output_properties=\"audio.position=[FR]" in item for item in loaded[2])
    assert not any(call[1] in {"set-default-sink", "move-sink-input", "set-sink-volume"}
                   for call in runner.calls if len(call) > 1)
    adapter.stop_route(handle)
    assert adapter.get_route_status(handle) is RouteStatus.STOPPED
def test_destination_disappearing_before_start_blocks_load():
    """Revalidate both identities immediately before loading the module."""
    runner = StatefulRunner([_sinks()[0], _sinks()[2]])
    adapter = _adapter(runner)
    with pytest.raises(AudioAdapterError, match="no longer available"):
        adapter.start_route(_request())
    assert not any(call[1] == "load-module" for call in runner.calls)
def test_lr_status_fails_when_a_loopback_stream_target_disappears():
    """Never report ACTIVE when the observed endpoint streams are absent."""
    runner = StatefulRunner(_sinks())
    adapter = _adapter(runner)
    handle = adapter.start_route(_request(RouteMode.LR))
    runner.suppress_streams = True
    assert adapter.get_route_status(handle) is RouteStatus.FAILED
def test_lr_stop_rejects_recycled_module_ids_before_unload():
    """Reject an ID-recycled graph without unloading any module."""
    runner = StatefulRunner(_sinks())
    adapter = _adapter(runner)
    handle = adapter.start_route(_request(RouteMode.LR))
    module_id, module = next(iter(runner.modules.items()))
    del runner.modules[module_id]
    runner.modules[99] = module
    with pytest.raises(AudioAdapterError, match="ambiguous"):
        adapter.stop_route(handle)
    assert not any(call[:2] == ["pactl", "unload-module"] for call in runner.calls)
def test_lr_invalid_load_output_reconciles_by_canonical_arguments():
    """Clean a graph whose load response omitted the module ID."""
    runner = StatefulRunner(_sinks(), load_stdout="")
    adapter = _adapter(runner)
    with pytest.raises(AudioAdapterError, match="invalid module ID"):
        adapter.start_route(_request(RouteMode.LR))
    assert not runner.modules


def test_lr_status_rejects_extra_module_with_same_owned_arguments():
    """Reject duplicate role rows instead of treating the graph as active."""
    runner = StatefulRunner(_sinks())
    adapter = _adapter(runner)
    handle = adapter.start_route(_request(RouteMode.LR))
    runner.modules[99] = runner.modules[41]

    assert adapter.get_route_status(handle) is RouteStatus.FAILED
@pytest.mark.parametrize(
    "identity",
    ["bad name", "bad,name", 'bad"name', "bad\nname", "dual_jbl_sound_foreign"],
)
def test_unsafe_or_owned_identity_is_rejected_before_commands(identity):
    """Reject injection-shaped and adapter-owned identities without side effects."""
    runner = StatefulRunner(_sinks())
    adapter = _adapter(runner)
    request = RouteRequest(
        (AudioOutput(identity, "Bad"), AudioOutput("safe", "Safe")),
        RouteMode.MONO,
    )
    with pytest.raises(AudioAdapterError, match="unsafe"):
        adapter.start_route(request)
    assert runner.calls == []
def test_hfp_destination_is_rejected():
    """Reject a Bluetooth destination whose profile is not A2DP."""
    runner = StatefulRunner(_sinks())
    adapter = _adapter(runner)
    hfp = AudioOutput(
        "bluez_output.hfp",
        "Headset",
        {"device.api": "bluez5", "api.bluez5.profile": "headset-head-unit"},
    )
    request = RouteRequest((hfp, AudioOutput("alsa_output.local", "Local")), RouteMode.MONO)
    with pytest.raises(AudioAdapterError, match="not A2DP"):
        adapter.start_route(request)
    assert runner.calls == []
def test_duplicate_identity_is_rejected_by_domain():
    """Reject equal destination identities before the adapter can mutate state."""
    with pytest.raises(InvalidRouteError, match="distinct"):
        RouteRequest((AudioOutput("same", "One"), AudioOutput("same", "Two")), RouteMode.MONO)
def test_invalid_load_id_reconciles_only_matching_partial_module():
    """Unload a partial module only after its generated name and arguments match."""
    runner = StatefulRunner(_sinks(), load_stdout="not-a-number\n")
    adapter = _adapter(runner)
    with pytest.raises(AudioAdapterError, match="invalid module ID"):
        adapter.start_route(_request())
    assert [call for call in runner.calls if call[:2] == ["pactl", "unload-module"]] == [
        ["pactl", "unload-module", "41"]
    ]
def test_load_timeout_after_effect_reconciles_owned_module():
    """Clean an unequivocal module when load times out after creating it."""
    runner = StatefulRunner(
        _sinks(),
        load_error=subprocess.TimeoutExpired(["pactl"], 5.0),
        load_error_after_effect=True,
    )
    adapter = _adapter(runner)
    with pytest.raises(AudioAdapterError, match="timed out"):
        adapter.start_route(_request())
    assert not runner.modules
def test_route_fails_and_cleans_when_virtual_sink_never_appears():
    """Clean a loaded module when materialization lacks its virtual sink."""
    runner = StatefulRunner(_sinks(), add_virtual_sink=False)
    adapter = _adapter(runner)
    with pytest.raises(AudioAdapterError, match="materialize"):
        adapter.start_route(_request())
    assert not runner.modules
def test_default_change_cleans_owned_module_and_fails():
    """Never accept a route that changes the user's default sink."""
    runner = StatefulRunner(_sinks(), default_after_load="dual_jbl_sound_test_route")
    adapter = _adapter(runner)
    with pytest.raises(AudioAdapterError, match="default sink changed"):
        adapter.start_route(_request())
    assert not runner.modules
def test_status_reports_failed_when_destination_disappears():
    """Report failure when a previously active destination is no longer present."""
    runner = StatefulRunner(_sinks())
    adapter = _adapter(runner)
    handle = adapter.start_route(_request())
    runner.sinks[:] = [
        sink
        for sink in runner.sinks
        if sink["name"] != "bluez_output.two.a2dp-sink"
    ]
    assert adapter.get_route_status(handle) is RouteStatus.FAILED
def test_forged_handle_fails_without_commands():
    """Reject a handle not created by this adapter instance."""
    runner = StatefulRunner(_sinks())
    adapter = _adapter(runner)

    with pytest.raises(AudioAdapterError, match="Unknown or unowned"):
        adapter.get_route_status(RouteHandle("forged"))
    with pytest.raises(AudioAdapterError, match="Unknown or unowned"):
        adapter.stop_route(RouteHandle("forged"))

    assert runner.calls == []


def test_recycled_or_foreign_module_id_is_never_unloaded():
    """Refuse cleanup when the module ID no longer proves ownership."""
    runner = StatefulRunner(_sinks())
    adapter = _adapter(runner)
    handle = adapter.start_route(_request())
    route_name = adapter.get_route_sink_name(handle)
    runner.modules = {
        99: (
            "module-combine-sink",
            " ".join(
                [
                    f"sink_name={route_name}",
                    "sinks=bluez_output.one.a2dp-sink,bluez_output.two.a2dp-sink",
                    "channels=2",
                    "channel_map=front-left,front-right",
                ]
            ),
        )
    }

    with pytest.raises(AudioAdapterError, match="ownership"):
        adapter.stop_route(handle)

    assert [call for call in runner.calls if call[:2] == ["pactl", "unload-module"]] == []


def test_unload_failure_does_not_report_stopped():
    """Keep the owned route retryable when unload fails."""
    runner = StatefulRunner(_sinks(), unload_returncode=1)
    adapter = _adapter(runner)
    handle = adapter.start_route(_request())

    with pytest.raises(AudioAdapterError, match="unload route"):
        adapter.stop_route(handle)

    assert adapter.get_route_status(handle) is RouteStatus.ACTIVE


def test_module_auxiliary_lines_do_not_confuse_ownership_parser():
    """Ignore nonnumeric auxiliary lines while matching the exact module record."""
    runner = StatefulRunner(_sinks())
    adapter = _adapter(runner)

    handle = adapter.start_route(_request())

    assert adapter.get_route_status(handle) is RouteStatus.ACTIVE
    assert any("metadata" not in call for call in runner.calls)
