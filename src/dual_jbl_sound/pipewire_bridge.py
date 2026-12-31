"""Concrete read-only PipeWire graph inspection for the PCM bridge."""

from __future__ import annotations

import json
import os
import subprocess
from collections.abc import Callable, Mapping
from typing import Any, Protocol

from dual_jbl_sound.pcm_bridge import (
    BridgeGraph,
    BridgeGraphSnapshot,
    BridgeProcess,
    BridgeTarget,
    PcmBridgeError,
)


class PipeWireBridgeRunner(Protocol):
    """Run fixed pw-dump and pw-link commands without a shell."""

    def __call__(
        self,
        args: list[str],
        *,
        capture_output: bool,
        check: bool,
        shell: bool,
        text: bool,
        timeout: float,
    ) -> subprocess.CompletedProcess[str]:
        """Return a bounded command result."""


class PopenBridgeProcessFactory:
    """Create the foreground pw-play process with private pipes and no shell."""

    def __init__(self, popen: Callable[..., BridgeProcess] = subprocess.Popen) -> None:
        """Configure the injectable process constructor."""
        self._popen = popen

    def __call__(self, args: tuple[str, ...]) -> BridgeProcess:
        """Start one fixed argv with stdout and stderr discarded."""
        process = self._popen(
            list(args),
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            shell=False,
            bufsize=0,
        )
        if process.stdin is not None:
            os.set_blocking(process.stdin.fileno(), False)
        return process


class PipeWireBridgeGraph(BridgeGraph):
    """Inspect exact nodes/ports and issue numeric pw-link operations safely."""

    _MAX_TIMEOUT = 5.0
    _MAX_DUMP_BYTES = 2 * 1024 * 1024

    def __init__(
        self,
        route_validator: Callable[[BridgeTarget], bool],
        runner: PipeWireBridgeRunner = subprocess.run,
        timeout_seconds: float = 2.0,
    ) -> None:
        """Configure a read-only graph inspector and bounded command timeout."""
        if not 0 < timeout_seconds <= self._MAX_TIMEOUT:
            raise ValueError("timeout_seconds must be greater than 0 and at most 5.")
        self._route_validator = route_validator
        self._runner = runner
        self._timeout = timeout_seconds
        self._process_pid: int | None = None

    def set_process_pid(self, pid: int) -> None:
        """Bind stream ownership checks to the process created by this bridge."""
        if type(pid) is not int or pid <= 0:
            raise PcmBridgeError("PCM process identity is invalid.")
        self._process_pid = pid

    def inspect(self, target: BridgeTarget, stream_name: str) -> BridgeGraphSnapshot:
        """Validate the session and parse one bounded pw-dump graph snapshot."""
        if not self._route_validator(target):
            return BridgeGraphSnapshot(False, target.sink_name)
        objects = self._dump()
        nodes = self._nodes(objects)
        sink = self._find_sink(nodes, target.sink_name)
        if sink is None:
            return BridgeGraphSnapshot(False, target.sink_name)
        clients = self._clients(objects)
        stream = self._find_stream(nodes, clients, stream_name)
        ports = self._ports(objects)
        sink_ports = self._channel_ports(ports, sink["id"], "in")
        if stream is None:
            return BridgeGraphSnapshot(True, target.sink_name, sink_ports=sink_ports)
        stream_ports = self._channel_ports(ports, stream["id"], "out")
        links = self._links(objects, set(stream_ports or ()) | set(sink_ports or ()))
        serial = self._props(stream).get("object.serial")
        if type(serial) is not int or serial < 0:
            raise PcmBridgeError("PipeWire stream serial is invalid.")
        return BridgeGraphSnapshot(
            True,
            target.sink_name,
            stream_name,
            stream_ports,
            sink_ports,
            links,
            serial,
        )

    def link(self, source_port: int, sink_port: int) -> None:
        """Link two freshly observed numeric ports with the default pw-link mode."""
        self._run_link(["pw-link", str(self._port(source_port)), str(self._port(sink_port))])

    def _dump(self) -> list[Mapping[str, Any]]:
        """Run pw-dump and parse only a bounded JSON list of objects."""
        try:
            result = self._runner(
                ["pw-dump"],
                capture_output=True,
                check=False,
                shell=False,
                text=True,
                timeout=self._timeout,
            )
        except (
            FileNotFoundError,
            PermissionError,
            OSError,
            subprocess.TimeoutExpired,
            UnicodeError,
        ) as error:
            raise PcmBridgeError("Could not inspect PipeWire graph safely.") from error
        if result.returncode != 0 or not isinstance(result.stdout, str):
            raise PcmBridgeError("Could not inspect PipeWire graph safely.")
        if len(result.stdout.encode()) > self._MAX_DUMP_BYTES:
            raise PcmBridgeError("PipeWire graph snapshot is too large.")
        try:
            payload = json.loads(result.stdout)
        except json.JSONDecodeError as error:
            raise PcmBridgeError("PipeWire graph snapshot is invalid JSON.") from error
        if not isinstance(payload, list) or any(not isinstance(item, Mapping) for item in payload):
            raise PcmBridgeError("PipeWire graph snapshot has an invalid shape.")
        return list(payload)

    @staticmethod
    def _nodes(objects: list[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
        """Select node objects while tolerating unrelated PipeWire objects."""
        return [item for item in objects if str(item.get("type", "")).endswith(":Node")]

    @staticmethod
    def _props(item: Mapping[str, Any]) -> Mapping[str, Any]:
        """Return one object's property map or an empty safe map."""
        info = item.get("info")
        if isinstance(info, Mapping) and isinstance(info.get("props"), Mapping):
            return info["props"]
        return {}

    def _find_sink(
        self, nodes: list[Mapping[str, Any]], sink_name: str
    ) -> Mapping[str, Any] | None:
        """Find exactly one owned Audio/Sink by its runtime name."""
        matches = [
            node
            for node in nodes
            if self._props(node).get("node.name") == sink_name
            and self._props(node).get("media.class") == "Audio/Sink"
        ]
        if len(matches) > 1:
            raise PcmBridgeError("PipeWire sink identity is ambiguous.")
        return matches[0] if matches else None

    def _find_stream(
        self,
        nodes: list[Mapping[str, Any]],
        clients: list[Mapping[str, Any]],
        stream_name: str,
    ) -> Mapping[str, Any] | None:
        """Find the stream by name and owned process PID, rejecting collisions."""
        matches = [node for node in nodes if self._props(node).get("node.name") == stream_name]
        if not matches:
            return None
        if self._process_pid is None:
            raise PcmBridgeError("PCM process identity is not bound.")
        owned = []
        for node in matches:
            props = self._props(node)
            serial = props.get("object.serial")
            if type(serial) is not int or serial < 0:
                raise PcmBridgeError("PipeWire stream serial is invalid.")
            client_id = props.get("client.id")
            client_matches = [client for client in clients if client.get("id") == client_id]
            if len(client_matches) != 1:
                continue
            client_props = self._props(client_matches[0])
            if (
                self._process_id(client_props) == self._process_pid
                and self._process_uid(client_props) == os.getuid()
                and props.get("media.class") in {"Audio/Source", "Stream/Output/Audio"}
            ):
                owned.append(node)
        if len(matches) != 1 or len(owned) != 1:
            raise PcmBridgeError("PCM stream name is preexisting or not owned.")
        return owned[0]

    @staticmethod
    def _process_id(props: Mapping[str, Any]) -> int | None:
        """Read the observable process ID from allowlisted node properties."""
        value = props.get("pipewire.sec.pid")
        if type(value) is int:
            return value
        if isinstance(value, str) and value.isdecimal():
            return int(value)
        return None

    @staticmethod
    def _process_uid(props: Mapping[str, Any]) -> int | None:
        """Read the observable client UID used for same-user ownership."""
        value = props.get("pipewire.sec.uid")
        if type(value) is int:
            return value
        if isinstance(value, str) and value.isdecimal():
            return int(value)
        return None

    @staticmethod
    def _clients(objects: list[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
        """Select client objects used to bind a node to its Popen process."""
        return [item for item in objects if str(item.get("type", "")).endswith(":Client")]

    @staticmethod
    def _ports(objects: list[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
        """Select port objects from the bounded graph snapshot."""
        return [item for item in objects if str(item.get("type", "")).endswith(":Port")]

    @staticmethod
    def _channel_ports(
        ports: list[Mapping[str, Any]], node_id: Any, direction: str
    ) -> tuple[int, int] | None:
        """Resolve exactly one FL and FR port for one node and direction."""
        found: dict[str, int] = {}
        for port in ports:
            props = PipeWireBridgeGraph._props(port)
            if props.get("node.id") != node_id or props.get("port.direction") != direction:
                continue
            channel = props.get("audio.channel")
            port_id = port.get("id")
            if channel in {"FL", "FR"} and type(port_id) is int:
                if channel in found or not 0 <= port_id <= 2**32 - 1:
                    raise PcmBridgeError("PipeWire channel ports are ambiguous.")
                found[channel] = port_id
        return (found["FL"], found["FR"]) if len(found) == 2 else None

    @staticmethod
    def _links(objects: list[Mapping[str, Any]], ports: set[int]) -> tuple[tuple[int, int], ...]:
        """Return every observed link touching the bridge's four ports."""
        links: list[tuple[int, int]] = []
        for item in objects:
            if not str(item.get("type", "")).endswith(":Link"):
                continue
            props = PipeWireBridgeGraph._props(item)
            output = props.get("link.output.port")
            input_port = props.get("link.input.port")
            if type(output) is int and type(input_port) is int and {output, input_port} & ports:
                links.append((output, input_port))
        return tuple(sorted(links))

    def _run_link(self, args: list[str]) -> None:
        """Run one fixed numeric pw-link command without exposing command output."""
        try:
            result = self._runner(
                args,
                capture_output=True,
                check=False,
                shell=False,
                text=True,
                timeout=self._timeout,
            )
        except (FileNotFoundError, PermissionError, OSError, subprocess.TimeoutExpired) as error:
            raise PcmBridgeError("PipeWire link operation failed safely.") from error
        if result.returncode != 0:
            raise PcmBridgeError("PipeWire link operation failed safely.")

    @staticmethod
    def _port(value: int) -> int:
        """Validate one ephemeral port ID before putting it in argv."""
        if type(value) is not int or not 0 <= value <= 2**32 - 1:
            raise PcmBridgeError("PipeWire port identity is invalid.")
        return value
