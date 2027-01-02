"""Run the bounded Bluetooth-input surrogate on a private PipeWire core.

This tool never connects to BlueZ or the host PipeWire server. It augments an
observed private synthetic source node with explicit Device1/MediaTransport1
fixture metadata, then exercises the real raw parser and session coordinator.
"""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

from bluetooth_private_probe_support import (
    _augment,
    _CliSession,
    _GraphReader,
    _link,
    _link_rows,
    _nodes,
    _port_names,
    _ports,
    _write_configs,
)

from dual_jbl_sound.bluetooth_input import (
    A2DP_SINK_UUID,
    BluetoothInputSession,
    BluetoothInputState,
)
from dual_jbl_sound.bluetooth_input_adapter import BluetoothInputCoordinator
from dual_jbl_sound.bluetooth_input_snapshot import RawBluetoothInputAdapter, TrustedRouteSnapshot
from dual_jbl_sound.pcm_bridge_types import BridgeTarget


class _Owner:
    """Record only the owned route token requested for cleanup."""

    def __init__(self) -> None:
        self.tokens: list[str] = []

    def stop_owned_input(self, route_token: str) -> None:
        """Record one exact token without mutating the private graph."""
        self.tokens.append(route_token)


class _BlueZFixture:
    """Provide the explicit synthetic Device1/MediaTransport1 fixture."""

    def read(self) -> dict[str, dict[str, dict[str, Any]]]:
        """Return one connected source fixture."""
        return {
            "/fixture/device": {"org.bluez.Device1": {"Connected": True}},
            "/fixture/transport": {
                "org.bluez.MediaTransport1": {
                    "Device": "/fixture/device",
                    "UUID": A2DP_SINK_UUID,
                    "State": "active",
                }
            },
        }


def run() -> dict[str, Any]:
    """Execute the isolated private graph lifecycle and return aggregate facts."""
    with tempfile.TemporaryDirectory(prefix="djs-bt-private-") as temp:
        root = Path(temp)
        runtime = root / "runtime"
        runtime.mkdir(mode=0o700)
        config, wp_config = _write_configs(root)
        env = os.environ.copy()
        env.update(
            {
                "XDG_RUNTIME_DIR": str(runtime),
                "PIPEWIRE_RUNTIME_DIR": str(runtime),
                "PIPEWIRE_REMOTE": "pipewire-0",
                "PIPEWIRE_CONFIG_DIR": str(root),
                "WIREPLUMBER_CONFIG_DIR": str(wp_config),
                "WIREPLUMBER_DATA_DIR": "/usr/share/wireplumber",
                "WIREPLUMBER_STATE_DIR": str(root / "wp-state"),
                "XDG_STATE_HOME": str(root / "state"),
                "XDG_CONFIG_HOME": str(root / "config"),
                "XDG_DATA_HOME": str(root / "data"),
                "XDG_CACHE_HOME": str(root / "cache"),
                "HOME": str(root / "home"),
                "DBUS_SYSTEM_BUS_ADDRESS": "unix:path=/nonexistent/djs-private",
                "DBUS_SESSION_BUS_ADDRESS": "unix:path=/nonexistent/djs-private",
                "PULSE_SERVER": "unix:/nonexistent/djs-private-pulse",
            }
        )
        pipewire = subprocess.Popen(
            ["/usr/bin/pipewire", "-c", str(config)],
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        wireplumber: subprocess.Popen[bytes] | None = None
        player: subprocess.Popen[bytes] | None = None
        cli: _CliSession | None = None
        try:
            for _ in range(50):
                if (runtime / "pipewire-0").exists():
                    break
                time.sleep(0.1)
            if not (runtime / "pipewire-0").exists():
                raise RuntimeError("private PipeWire socket was not created")
            wireplumber = subprocess.Popen(
                ["/usr/bin/wireplumber", "-p", "djs-test"],
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            cli = _CliSession(env)
            cli.command(
                "create-node adapter { factory.name = support.null-audio-sink "
                "node.name = djs-owned media.class = Audio/Sink "
                "audio.position = [ FL FR ] }"
            )
            graph_reader = _GraphReader(env)
            graph = []
            owned = []
            alternate = []
            for _ in range(30):
                graph = graph_reader.read()
                owned = _nodes(graph, "djs-owned")
                alternate = _nodes(graph, "djs-alternate")
                if len(owned) == 1 and len(alternate) == 1:
                    break
                time.sleep(0.1)
            if len(owned) != 1 or len(alternate) != 1:
                raise RuntimeError("private null sinks were not created")
            owned_id = owned[0]["id"]
            owned_props = owned[0]["info"]["props"]
            owned_serial = owned_props["object.serial"]
            player = subprocess.Popen(
                [
                    "/usr/bin/pw-play",
                    "-R",
                    "pipewire-0",
                    "--raw",
                    "--rate",
                    "48000",
                    "--channels",
                    "2",
                    "--format",
                    "s16",
                    "--channel-map",
                    "FL,FR",
                    "--target",
                    "0",
                    "-P",
                    "node.name=djs-source node.autoconnect=false "
                    "node.dont-reconnect=true node.dont-fallback=true",
                    "/dev/zero",
                ],
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            source = None
            for _ in range(50):
                graph = graph_reader.read()
                found = _nodes(graph, "djs-source")
                if len(found) == 1:
                    try:
                        _ports(graph, found[0]["id"], "out")
                        source = found[0]
                        break
                    except RuntimeError:
                        pass
                time.sleep(0.1)
            if source is None:
                raise RuntimeError("private source ports did not negotiate")
            source_id = source["id"]
            _ports(graph, source_id, "out")
            _ports(graph, owned_id, "in")
            source_names = _port_names(graph, source_id, "out")
            sink_names = _port_names(graph, owned_id, "in")
            _link(env, f"djs-source:{source_names['FL']}", f"djs-owned:{sink_names['FL']}")
            link_listing = _link(
                env, f"djs-source:{source_names['FR']}", f"djs-owned:{sink_names['FR']}"
            )
            time.sleep(0.2)
            graph = [*graph, *_link_rows(graph, env, link_listing)]
            augmented = _augment(graph, source_id)
            route = TrustedRouteSnapshot("djs-owned", owned_id, owned_serial, "route-1")
            target = BridgeTarget("route-1", "djs-owned", "mono")
            adapter = RawBluetoothInputAdapter(
                _BlueZFixture(),
                _StaticReader(augmented),
                target,
                route,
                "djs-source",
                lambda current: (
                    current == target
                    and any(
                        item.get("id") == owned_id
                        and item.get("info", {}).get("props", {}).get("object.serial")
                        == owned_serial
                        for item in _nodes(graph_reader.read(), "djs-owned")
                    )
                ),
            )
            owner = _Owner()
            session = BluetoothInputSession(owner)
            selection = session.begin(
                "Fixture phone", "/fixture/device", "djs-owned", "route-1", "nonce-1", True
            )
            coordinator = BluetoothInputCoordinator(adapter, session)
            active = coordinator.refresh(selection)
            if active.state is not BluetoothInputState.ACTIVE:
                raise RuntimeError("private exact links were not accepted")
            cli.command(f"destroy {owned_id}")
            time.sleep(0.2)
            lost = None
            for _ in range(30):
                lost = coordinator.refresh(selection)
                if lost.state is BluetoothInputState.LOST:
                    break
                time.sleep(0.1)
            if lost is None or lost.state is not BluetoothInputState.LOST:
                raise RuntimeError("private target loss was not detected")
            alternate_alive = bool(_nodes(graph_reader.read(), "djs-alternate"))
            next_selection = session.begin(
                "Fixture phone", "/fixture/device", "djs-owned", "route-2", "nonce-2", True
            )
            return {
                "active": True,
                "lost": True,
                "cleanup_tokens": len(owner.tokens),
                "alternate_survived": alternate_alive,
                "new_generation": next_selection.generation,
            }
        finally:
            if cli is not None:
                cli.close()
            if player is not None and player.poll() is None:
                player.terminate()
                player.wait(timeout=3)
            if wireplumber is not None and wireplumber.poll() is None:
                wireplumber.terminate()
                wireplumber.wait(timeout=3)
            if pipewire.poll() is None:
                pipewire.terminate()
                pipewire.wait(timeout=3)


class _StaticReader:
    """Return one captured private graph snapshot to the raw adapter."""

    def __init__(self, graph: list[dict[str, Any]]) -> None:
        """Store the graph captured before destruction."""
        self._graph = graph

    def read(self) -> list[dict[str, Any]]:
        """Return the captured graph."""
        return self._graph


if __name__ == "__main__":
    print(json.dumps(run(), sort_keys=True))
