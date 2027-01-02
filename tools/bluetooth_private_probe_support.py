"""Private PipeWire process helpers for the Bluetooth integration probe."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any


class _GraphReader:
    """Read only the verified private pw-dump remote."""

    def __init__(self, env: dict[str, str]) -> None:
        """Store the private process environment."""
        self._env = env

    def read(self) -> list[dict[str, Any]]:
        """Return one bounded private graph snapshot."""
        result = subprocess.run(
            ["/usr/bin/pw-dump"],
            env=self._env,
            capture_output=True,
            check=False,
            shell=False,
            text=True,
            timeout=2,
        )
        if result.returncode != 0:
            raise RuntimeError("private pw-dump failed")
        payload = json.loads(result.stdout)
        if not isinstance(payload, list):
            raise RuntimeError("private pw-dump shape failed")
        payload.extend(_link_rows(payload, self._env))
        return payload


def _link_rows(
    graph: list[dict[str, Any]], env: dict[str, str], listing: str | None = None
) -> list[dict[str, Any]]:
    """Convert the private link manager's live listing into parser rows."""
    ports: dict[str, int] = {}
    nodes: dict[int, int] = {}
    for item in graph:
        if not str(item.get("type", "")).endswith(":Node"):
            continue
        name = item.get("info", {}).get("props", {}).get("node.name")
        if isinstance(name, str):
            nodes[item["id"]] = item["id"]
    for item in graph:
        if not str(item.get("type", "")).endswith(":Port"):
            continue
        props = item.get("info", {}).get("props", {})
        node_id = props.get("node.id")
        port_name = props.get("port.name")
        if node_id in nodes and isinstance(port_name, str):
            node_name = next(
                graph_item["info"]["props"].get("node.name")
                for graph_item in graph
                if graph_item.get("id") == node_id
            )
            ports[f"{node_name}:{port_name}"] = item["id"]
    if listing is None:
        result = subprocess.run(
            ["/usr/bin/pw-link", "-r", "pipewire-0", "-l"],
            env=env,
            capture_output=True,
            check=False,
            shell=False,
            text=True,
            timeout=2,
        )
        if result.returncode != 0:
            return []
        listing = result.stdout
    pairs: set[tuple[str, str]] = set()
    previous: str | None = None
    for line in listing.splitlines():
        current = line.strip()
        if current.startswith("|->") and previous:
            pairs.add((previous, current[3:].strip()))
        elif current.startswith("|<-") and previous:
            pairs.add((current[3:].strip(), previous))
        elif current and not current.startswith("|"):
            previous = current
    rows: list[dict[str, Any]] = []
    for index, (output_name, input_name) in enumerate(sorted(pairs), start=1):
        if output_name not in ports or input_name not in ports:
            continue
        output_port = ports[output_name]
        input_port = ports[input_name]
        output_node = next(
            item["info"]["props"]["node.id"] for item in graph if item.get("id") == output_port
        )
        input_node = next(
            item["info"]["props"]["node.id"] for item in graph if item.get("id") == input_port
        )
        rows.append(
            {
                "id": 100000 + index,
                "type": "PipeWire:Interface:Link",
                "info": {
                    "state": "active",
                    "output-port-id": output_port,
                    "input-port-id": input_port,
                    "output-node-id": output_node,
                    "input-node-id": input_node,
                },
            }
        )
    return rows


def _write_configs(root: Path) -> tuple[Path, Path]:
    """Write minimal private PipeWire and WirePlumber configuration files."""
    (root / "client.conf").write_text(Path("/usr/share/pipewire/client.conf").read_text())
    pipewire = root / "pipewire.conf"
    pipewire.write_text(
        """context.properties = { core.daemon = true core.name = pipewire-0 support.dbus = false }
context.spa-libs = { audio.convert.* = audioconvert/libspa-audioconvert """
        """support.* = support/libspa-support }
context.modules = [
 { name = libpipewire-module-protocol-native }
 { name = libpipewire-module-metadata }
 { name = libpipewire-module-spa-node-factory }
 { name = libpipewire-module-client-node }
 { name = libpipewire-module-adapter }
 { name = libpipewire-module-link-factory }
 { name = libpipewire-module-session-manager }
 { name = libpipewire-module-access }
]
context.objects = [
 { factory = spa-node-factory args = {
     factory.name = support.node.driver
     node.name = djs-dummy
     priority.driver = 200000
   } }
 { factory = adapter args = {
     factory.name = support.null-audio-sink
     node.name = djs-alternate
     media.class = Audio/Sink
     audio.position = [ FL FR ]
   } }
]
"""
    )
    config_dir = root / "wireplumber"
    config_dir.mkdir()
    (config_dir / "wireplumber.conf").write_text(
        Path("/usr/share/wireplumber/wireplumber.conf").read_text()
    )
    fragment_dir = config_dir / "wireplumber.conf.d"
    fragment_dir.mkdir()
    (fragment_dir / "djs-test.conf").write_text(
        """wireplumber.profiles = {
  djs-test = {
    inherits = [ policy, mixin.systemwide-session, mixin.stateless ]
    hardware.audio = disabled
    hardware.bluetooth = disabled
    hardware.video-capture = disabled
    support.dbus = disabled
  }
}
"""
    )
    return pipewire, config_dir


def _run_cli(env: dict[str, str], args: list[str], input_text: str) -> None:
    """Run one private pw-cli command and fail without exposing output."""
    result = subprocess.run(
        ["/usr/bin/pw-cli", "-r", "pipewire-0"],
        input=input_text + "\nquit\n",
        env=env,
        capture_output=True,
        check=False,
        shell=False,
        text=True,
        timeout=3,
    )
    if result.returncode != 0:
        raise RuntimeError("private pw-cli failed")


class _CliSession:
    """Keep private graph links owned by one bounded pw-cli client."""

    def __init__(self, env: dict[str, str]) -> None:
        """Start one private pw-cli session without exposing its output."""
        self._process = subprocess.Popen(
            ["/usr/bin/pw-cli", "-r", "pipewire-0"],
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            shell=False,
            text=True,
        )

    def command(self, command: str) -> None:
        """Send one graph mutation to the retained private client."""
        if self._process.stdin is None or self._process.poll() is not None:
            raise RuntimeError("private pw-cli session ended")
        self._process.stdin.write(command + "\n")
        self._process.stdin.flush()

    def close(self) -> None:
        """Close the session and wait for its owned links to disappear."""
        if self._process.poll() is None and self._process.stdin is not None:
            self._process.stdin.write("quit\n")
            self._process.stdin.flush()
        try:
            self._process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            self._process.kill()
            self._process.wait(timeout=3)


def _link(env: dict[str, str], output_port: str, input_port: str) -> str:
    """Create one lingering link in the private graph with fixed argv."""
    try:
        result = subprocess.run(
            ["/usr/bin/pw-link", "-L", "-r", "pipewire-0", output_port, input_port],
            env=env,
            capture_output=True,
            check=False,
            shell=False,
            timeout=3,
        )
    except subprocess.TimeoutExpired as error:
        raise RuntimeError("private pw-link timed out") from error
    if result.returncode != 0:
        raise RuntimeError("private pw-link failed")
    check = subprocess.run(
        ["/usr/bin/pw-link", "-r", "pipewire-0", "-l"],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    return check.stdout


def _nodes(graph: list[dict[str, Any]], name: str) -> list[dict[str, Any]]:
    """Return nodes with one exact private name."""
    return [
        item
        for item in graph
        if str(item.get("type", "")).endswith(":Node")
        and item.get("info", {}).get("props", {}).get("node.name") == name
    ]


def _ports(graph: list[dict[str, Any]], node_id: int, direction: str) -> dict[str, int]:
    """Resolve observed FL/FR ports for one private node."""
    result: dict[str, int] = {}
    for item in graph:
        if not str(item.get("type", "")).endswith(":Port"):
            continue
        info = item.get("info", {})
        props = info.get("props", {})
        if props.get("node.id") != node_id:
            continue
        actual = {"input": "in", "output": "out"}.get(info.get("direction"), info.get("direction"))
        if actual != direction:
            continue
        channel = props.get("audio.channel")
        if channel in {"FL", "FR"}:
            result[channel] = item["id"]
    if set(result) != {"FL", "FR"}:
        raise RuntimeError("private ports did not negotiate")
    return result


def _port_names(graph: list[dict[str, Any]], node_id: int, direction: str) -> dict[str, str]:
    """Resolve stable private pw-link names for negotiated FL/FR ports."""
    result: dict[str, str] = {}
    for item in graph:
        if not str(item.get("type", "")).endswith(":Port"):
            continue
        info = item.get("info", {})
        props = info.get("props", {})
        if props.get("node.id") != node_id:
            continue
        actual = {"input": "in", "output": "out"}.get(info.get("direction"), info.get("direction"))
        if actual != direction:
            continue
        channel = props.get("audio.channel")
        name = props.get("port.name")
        if channel in {"FL", "FR"} and isinstance(name, str) and name:
            result[channel] = name
    if set(result) != {"FL", "FR"}:
        raise RuntimeError("private port names did not negotiate")
    return result


def _augment(graph: list[dict[str, Any]], source_id: int) -> list[dict[str, Any]]:
    """Add only explicit fixture Device identity to the real private graph."""
    augmented = json.loads(json.dumps(graph))
    for item in augmented:
        props = item.get("info", {}).get("props", {})
        if item.get("id") == source_id:
            props.update(
                {
                    "api.bluez5.profile": "a2dp-source",
                    "device.id": 500,
                }
            )
    augmented.append(
        {
            "id": 500,
            "type": "PipeWire:Interface:Device",
            "info": {
                "props": {
                    "device.api": "bluez5",
                    "api.bluez5.path": "/fixture/device",
                    "object.serial": 501,
                }
            },
        }
    )
    return augmented
