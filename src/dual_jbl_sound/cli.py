"""Command-line transport for discovery and one local route session."""

from __future__ import annotations

import argparse
import secrets
import sys

from dual_jbl_sound.application import AudioEngineService, RouteLifecycleError
from dual_jbl_sound.bridge_session import BridgeSessionError
from dual_jbl_sound.domain import DelayMilliseconds, RouteMode, RouteOutputRole, VolumePercent
from dual_jbl_sound.pcm_bridge import OwnedPcmBridge, PcmBridgeError
from dual_jbl_sound.pipewire_adapter import PipeWireAudioAdapter
from dual_jbl_sound.pipewire_bridge import PipeWireBridgeGraph, PopenBridgeProcessFactory
from dual_jbl_sound.route_session import RouteSessionError, RouteSessionManager
from dual_jbl_sound.session_store import SessionStore, SessionStoreError
from dual_jbl_sound.volume_profiles import (
    VolumeProfile,
    VolumeProfileError,
    VolumeProfileStore,
    validate_profile_name,
)


def _manager() -> RouteSessionManager:
    """Build the real user-session route manager for one CLI process."""
    return RouteSessionManager(PipeWireAudioAdapter(), SessionStore())


def _profile_store() -> VolumeProfileStore:
    """Build the real private named-profile store for one CLI process."""
    return VolumeProfileStore()


def list_sinks() -> None:
    """Discover and print safe human-readable output information."""
    outputs = AudioEngineService(PipeWireAudioAdapter()).discover_outputs()
    print(f"{'NAME':<32} {'STATE':<12} PROFILE")
    print("-" * 64)
    for output in outputs:
        state = output.metadata.get("state", "unknown")
        profile = output.metadata.get("api.bluez5.profile", "local/other")
        print(f"{output.name:<32} {state:<12} {profile}")


def build_parser() -> argparse.ArgumentParser:
    """Build the CLI parser while keeping route argument validation explicit."""
    parser = argparse.ArgumentParser(prog="dual-jbl-sound")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("list-sinks")

    start = sub.add_parser("start")
    start.add_argument("--mode", choices=[mode.value for mode in RouteMode], required=True)
    start.add_argument("--a")
    start.add_argument("--b")
    start.add_argument("--left")
    start.add_argument("--right")
    start.add_argument("--delay-a-ms", type=int, default=0)
    start.add_argument("--delay-b-ms", type=int, default=0)

    sub.add_parser("status")
    sub.add_parser("stop")

    airplay = sub.add_parser("airplay")
    airplay_sub = airplay.add_subparsers(dest="airplay_command", required=True)
    airplay_sub.add_parser("bridge")

    delay = sub.add_parser("delay")
    delay_sub = delay.add_subparsers(dest="delay_command", required=True)
    delay_sub.add_parser("get")

    volume = sub.add_parser("volume")
    volume_sub = volume.add_subparsers(dest="volume_command", required=True)
    volume_get = volume_sub.add_parser("get")
    volume_get.add_argument(
        "--output", choices=[role.value for role in RouteOutputRole], required=True
    )
    volume_set = volume_sub.add_parser("set")
    volume_set.add_argument(
        "--output", choices=[role.value for role in RouteOutputRole], required=True
    )
    volume_set.add_argument("--percent", type=int, required=True)

    profile = volume_sub.add_parser("profile")
    profile_sub = profile.add_subparsers(dest="profile_command", required=True)
    profile_save = profile_sub.add_parser("save")
    profile_save.add_argument("--name", required=True)
    profile_save.add_argument("--replace", action="store_true")
    profile_show = profile_sub.add_parser("show")
    profile_show.add_argument("--name", required=True)
    profile_apply = profile_sub.add_parser("apply")
    profile_apply.add_argument("--name", required=True)
    return parser


def _validate_start_args(args: argparse.Namespace) -> tuple[str, str]:
    """Validate mode-specific arguments before discovery or state mutation."""
    primary = (args.a, args.b)
    alternate = (args.left, args.right)
    if all(value is not None for value in primary) and all(value is None for value in alternate):
        return args.a, args.b
    if all(value is not None for value in alternate) and all(value is None for value in primary):
        return args.left, args.right
    if any(value is not None for value in primary + alternate):
        raise RouteSessionError("start requires exactly one complete target pair.")
    raise RouteSessionError(f"start --mode {args.mode} requires two targets.")


def _cmd_start(args: argparse.Namespace) -> None:
    """Start one verified mono route through the session manager."""
    first, second = _validate_start_args(args)
    delays = (
        DelayMilliseconds(args.delay_a_ms),
        DelayMilliseconds(args.delay_b_ms),
    )
    if args.mode == RouteMode.MONO.value and any(delay.value for delay in delays):
        raise RouteSessionError("Non-zero delay is supported only for L/R routes.")
    manager = _manager()
    if any(delay.value for delay in delays):
        result = manager.start(RouteMode(args.mode), first, second, delays)
    else:
        result = manager.start(RouteMode(args.mode), first, second)
    print(f"Route active: {args.mode} ({result.sink_name})")


def _cmd_status() -> int:
    """Print the persisted route state and return failure for FAILED."""
    status = _manager().status()
    print(status.value.upper())
    return 1 if status.value == "failed" else 0


def _cmd_stop() -> None:
    """Stop the owned route or report an idempotent no-route result."""
    status = _manager().stop()
    print("Route stopped" if status.value == "stopped" else status.value.upper())


def _cmd_airplay_bridge() -> None:
    """Stream stdin through one owned active route without starting AirPlay."""
    manager = _manager()
    target = manager.bridge_target()
    stream_name = f"dual_jbl_sound_airplay_{secrets.token_hex(8)}"
    bridge = OwnedPcmBridge(
        PipeWireBridgeGraph(manager.validate_bridge_target),
        PopenBridgeProcessFactory(),
    )
    try:
        bridge.start(target, stream_name)
        bridge.write_from(sys.stdin.buffer)
    finally:
        bridge.stop()


def _cmd_delay_get() -> None:
    """Print the requested L/R delay values without claiming measurement."""
    output_a, output_b = _manager().get_delays()
    print(f"a: {output_a.value} ms")
    print(f"b: {output_b.value} ms")


def _cmd_volume_get(args: argparse.Namespace) -> None:
    """Read one active L/R playback-stream percentage."""
    role = RouteOutputRole(args.output)
    value = _manager().get_volume(role)
    print(f"{role.value}: {value.value}%")


def _cmd_volume_set(args: argparse.Namespace) -> None:
    """Set one active L/R playback-stream percentage."""
    role = RouteOutputRole(args.output)
    value = VolumePercent(args.percent)
    result = _manager().set_volume(role, value)
    print(f"{role.value}: {result.value}%")


def _cmd_profile_save(args: argparse.Namespace) -> None:
    """Capture both active L/R percentages into a named private profile."""
    validate_profile_name(args.name)
    output_a, output_b = _manager().get_volumes()
    _profile_store().save(
        VolumeProfile(args.name, output_a, output_b), replace=args.replace
    )
    print(f"Profile saved: {args.name}")


def _cmd_profile_show(args: argparse.Namespace) -> None:
    """Show a named profile without inspecting or changing audio."""
    profile = _profile_store().load(args.name)
    print(f"{profile.name}: a={profile.output_a.value}% b={profile.output_b.value}%")


def _cmd_profile_apply(args: argparse.Namespace) -> None:
    """Apply a named profile explicitly to the active L/R route."""
    profile = _profile_store().load(args.name)
    output_a, output_b = _manager().set_volumes(profile.output_a, profile.output_b)
    print(f"Profile applied: {profile.name} (a={output_a.value}% b={output_b.value}%)")


def _cmd_volume(args: argparse.Namespace) -> None:
    """Dispatch volume and profile commands after parser validation."""
    if args.volume_command == "get":
        _cmd_volume_get(args)
    elif args.volume_command == "set":
        _cmd_volume_set(args)
    elif getattr(args, "profile_command", None) == "save":
        _cmd_profile_save(args)
    elif getattr(args, "profile_command", None) == "show":
        _cmd_profile_show(args)
    elif getattr(args, "profile_command", None) == "apply":
        _cmd_profile_apply(args)


def main(argv: list[str] | None = None) -> int:
    """Parse and execute one CLI command with safe user-facing errors."""
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "list-sinks":
            list_sinks()
            return 0
        if args.command == "start":
            _cmd_start(args)
            return 0
        if args.command == "status":
            return _cmd_status()
        if args.command == "stop":
            _cmd_stop()
            return 0
        if args.command == "airplay" and args.airplay_command == "bridge":
            _cmd_airplay_bridge()
            return 0
        if args.command == "delay":
            _cmd_delay_get()
            return 0
        if args.command == "volume":
            _cmd_volume(args)
            return 0
    except (
        RouteLifecycleError,
        RouteSessionError,
        SessionStoreError,
        VolumeProfileError,
        PcmBridgeError,
        BridgeSessionError,
        ValueError,
    ) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    return 1
