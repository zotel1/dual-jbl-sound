"""Hermetic tests for PipeWire bridge graph inspection and link commands."""

from __future__ import annotations

import json
import os
import subprocess
from dataclasses import dataclass, field
from typing import Any

import pytest

from dual_jbl_sound.pcm_bridge import BridgeTarget, PcmBridgeError
from dual_jbl_sound.pipewire_bridge import PipeWireBridgeGraph


def _object(kind: str, object_id: int, props: dict[str, Any]) -> dict[str, Any]:
    """Build one minimal pw-dump object."""
    props = dict(props)
    if kind == "Node":
        props.setdefault("object.serial", object_id + 1000)
    return {
        "id": object_id,
        "type": f"PipeWire:Interface:{kind}",
        "info": {"props": props},
    }


def _dump() -> list[dict[str, Any]]:
    """Build a sink, owned stream, ports, and two exact links."""
    return [
        _object("Node", 100, {"node.name": "dual_sink", "media.class": "Audio/Sink"}),
        _object("Client", 50, {"pipewire.sec.pid": 4242, "pipewire.sec.uid": os.getuid()}),
        _object(
            "Node",
            200,
            {
                "node.name": "airplay_bridge_1",
                "media.class": "Stream/Output/Audio",
                "client.id": 50,
            },
        ),
        _object("Port", 101, {"node.id": 100, "port.direction": "in", "audio.channel": "FL"}),
        _object("Port", 102, {"node.id": 100, "port.direction": "in", "audio.channel": "FR"}),
        _object("Port", 201, {"node.id": 200, "port.direction": "out", "audio.channel": "FL"}),
        _object("Port", 202, {"node.id": 200, "port.direction": "out", "audio.channel": "FR"}),
        _object("Link", 301, {"link.output.port": 201, "link.input.port": 101}),
        _object("Link", 302, {"link.output.port": 202, "link.input.port": 102}),
    ]


@dataclass
class FakeRunner:
    """Return a bounded JSON graph and record link commands."""

    payload: list[dict[str, Any]] = field(default_factory=_dump)
    calls: list[list[str]] = field(default_factory=list)

    def __call__(self, args: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        """Return graph JSON or a successful link result."""
        del kwargs
        self.calls.append(args)
        stdout = json.dumps(self.payload) if args == ["pw-dump"] else ""
        return subprocess.CompletedProcess(args, 0, stdout, "")


def _graph(runner: FakeRunner) -> PipeWireBridgeGraph:
    """Build a graph adapter with deterministic ownership validation."""
    graph = PipeWireBridgeGraph(lambda target: target.sink_name == "dual_sink", runner)
    graph.set_process_pid(4242)
    return graph


def test_graph_parses_owned_stream_and_exact_channel_links():
    """Resolve stream class, PID, FL/FR ports, and exact observed links."""
    runner = FakeRunner()
    snapshot = _graph(runner).inspect(BridgeTarget("route", "dual_sink", "lr"), "airplay_bridge_1")

    assert snapshot.route_active is True
    assert snapshot.stream_ports == (201, 202)
    assert snapshot.sink_ports == (101, 102)
    assert set(snapshot.links) == {(201, 101), (202, 102)}


def test_graph_uses_fixed_numeric_pw_link_argv():
    """Link only the explicitly observed numeric ports in default mode."""
    runner = FakeRunner()
    graph = _graph(runner)

    graph.link(201, 101)

    assert runner.calls[-1] == ["pw-link", "201", "101"]


def test_graph_rejects_wrong_pid_and_wrong_stream_class():
    """Refuse a preexisting or foreign stream even when its name collides."""
    runner = FakeRunner()
    runner.payload[1]["info"]["props"]["media.class"] = "Audio/Source"
    runner.payload[1]["info"]["props"]["pipewire.sec.pid"] = 99

    with pytest.raises(PcmBridgeError, match="preexisting"):
        _graph(runner).inspect(BridgeTarget("route", "dual_sink", "lr"), "airplay_bridge_1")


def test_graph_rejects_missing_stream_serial():
    """Reject a stream whose ownership serial is absent from its properties."""
    runner = FakeRunner()
    runner.payload[2]["info"]["props"].pop("object.serial")

    with pytest.raises(PcmBridgeError, match="serial"):
        _graph(runner).inspect(BridgeTarget("route", "dual_sink", "lr"), "airplay_bridge_1")


def test_graph_rejects_negative_stream_serial():
    """Reject a stream whose ownership serial is outside the valid range."""
    runner = FakeRunner()
    runner.payload[2]["info"]["props"]["object.serial"] = -1

    with pytest.raises(PcmBridgeError, match="serial"):
        _graph(runner).inspect(BridgeTarget("route", "dual_sink", "lr"), "airplay_bridge_1")


def test_graph_returns_inactive_when_session_validator_rejects():
    """Avoid pw-dump when the private route session is no longer active."""
    runner = FakeRunner()
    graph = PipeWireBridgeGraph(lambda _: False, runner)

    snapshot = graph.inspect(BridgeTarget("route", "dual_sink", "lr"), "airplay_bridge_1")

    assert snapshot.route_active is False
    assert runner.calls == []


def test_graph_rejects_invalid_port_ids_without_command():
    """Reject caller-supplied IDs outside the bounded unsigned range."""
    runner = FakeRunner()
    graph = _graph(runner)

    with pytest.raises(PcmBridgeError):
        graph.link(-1, 101)

    assert runner.calls == []
